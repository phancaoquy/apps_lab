"""Top-level orchestrator and CLI entrypoint for Odoo structural checks."""

from __future__ import annotations

import ast
import sys
from collections.abc import Iterable
from pathlib import Path

from harness.checks.check_types import Violation, _rel_posix, discover_addon_dirs
from harness.checks.odoo19_index import load_combined_index, transitive_depends
from harness.checks.structural_pkg.constants import (
    ALL_MODEL_BASES,
    DEFAULT_ALLOWED_LICENSES_BY_EDITION,
    DEFAULT_BAN_SLOP_COMMENTS,
    DEFAULT_BLOCK_UNSOLICITED_MD,
    DEFAULT_ENFORCE_TIER_ISOLATION,
    DEFAULT_ENTERPRISE_ONLY_MODULES,
    DEFAULT_PRIMITIVE_MODULES,
)
from harness.checks.structural_pkg.manifest import (
    _check_inherit_dependencies,
    _check_manifest_and_layout,
    _check_manifest_dependencies,
)
from harness.checks.structural_pkg.python_ast import _check_python_ast
from harness.checks.structural_pkg.python_model import _extract_model_meta
from harness.checks.structural_pkg.security_xml import (
    _check_migrations,
    _check_security_acl,
    _check_xml_file,
)
from harness.config import get_effective_edition, load_harness_config
from harness.standards import get_effective_odoo_version, load_standards_profile


def check_addons(targets: Iterable[Path], repo_root: Path | None = None) -> list[Violation]:
    """Run all version-profiled Odoo / OCA structural checks across discovered addons."""
    root = (repo_root or Path.cwd()).resolve()
    addon_dirs = discover_addon_dirs(targets, repo_root=root)
    violations: list[Violation] = []
    for addon_dir in addon_dirs:
        violations.extend(check_single_addon(addon_dir, repo_root=root))
    return violations


def check_single_addon(addon_dir: Path, repo_root: Path | None = None) -> list[Violation]:
    """Run all deterministic checks on a single Odoo addon directory."""
    base = (repo_root or addon_dir.parent).resolve()
    cfg = load_harness_config(base)
    odoo_version = get_effective_odoo_version(base, cfg)
    profile = load_standards_profile(odoo_version, base)
    edition = get_effective_edition(base, cfg)
    enterprise_only = set(DEFAULT_ENTERPRISE_ONLY_MODULES)
    allowed_licenses = set(
        DEFAULT_ALLOWED_LICENSES_BY_EDITION.get(edition, DEFAULT_ALLOWED_LICENSES_BY_EDITION["community"])
    )
    enforce_tier_isolation = DEFAULT_ENFORCE_TIER_ISOLATION
    primitive_modules = set(DEFAULT_PRIMITIVE_MODULES)
    block_unsolicited_md = DEFAULT_BLOCK_UNSOLICITED_MD
    ban_slop_comments = DEFAULT_BAN_SLOP_COMMENTS

    violations: list[Violation] = []

    manifest, manifest_violations = _check_manifest_and_layout(
        addon_dir,
        base,
        allowed_licenses=allowed_licenses,
        block_unsolicited_md=block_unsolicited_md,
        profile=profile,
    )
    violations.extend(manifest_violations)

    combined_index = load_combined_index(base, extra_addons=(addon_dir,))
    trans_deps: set[str] | None = None
    if combined_index is not None:
        trans_deps = transitive_depends(addon_dir.name, combined_index)
        violations.extend(
            _check_manifest_dependencies(
                addon_dir,
                base,
                manifest,
                combined_index,
                edition=edition,
                enterprise_only=enterprise_only,
            )
        )

    custom_modules: set[str] = set()
    custom_root = base / "02_modules" / "custom"
    if custom_root.is_dir():
        custom_modules = {
            p.parent.name for p in custom_root.glob("*/__manifest__.py")
        }
    if enforce_tier_isolation and addon_dir.parent.name == "apps" and manifest is not None:
        manifest_rel = _rel_posix(addon_dir / "__manifest__.py", base)
        for dep in manifest.get("depends") or []:
            if isinstance(dep, str) and dep in custom_modules:
                violations.append(
                    Violation(
                        rule_id="ODOO19-ARCH-001",
                        severity="ERROR",
                        path=manifest_rel,
                        line=1,
                        message=(
                            f"Reusable module in 02_modules/apps/ must not depend on "
                            f"project customization {dep!r} in 02_modules/custom/; "
                            "move shared contracts to 02_modules/apps/."
                        ),
                    )
                )

    acl_models: list[tuple[str, str, int]] = []
    all_local_new_models: set[str] = set()
    inherit_refs: list[tuple[str, str, int]] = []
    mc_models: list[tuple[str, str, int]] = []

    parsed_py: list[tuple[Path, str, list[str], ast.Module]] = []
    for py_file in sorted(addon_dir.rglob("*.py")):
        if py_file.name == "__manifest__.py":
            continue
        rel_in_addon = py_file.relative_to(addon_dir).as_posix()
        rel_path = _rel_posix(py_file, base)
        source = py_file.read_text(encoding="utf-8")
        lines = source.splitlines()
        try:
            tree = ast.parse(source, filename=str(py_file))
        except SyntaxError as exc:
            violations.append(
                Violation(
                    rule_id="ODOO19-PY-SYNTAX",
                    severity="ERROR",
                    path=rel_path,
                    line=exc.lineno or 1,
                    message=f"Python syntax error: {exc.msg}",
                )
            )
            continue
        parsed_py.append((py_file, rel_in_addon, lines, tree))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                new_model, bases = _extract_model_meta(node)
                if new_model and (bases & ALL_MODEL_BASES):
                    all_local_new_models.add(new_model)

    is_module_primitive = addon_dir.name in primitive_modules
    for py_file, rel_in_addon, lines, tree in parsed_py:
        is_primitive = is_module_primitive or rel_in_addon.startswith("primitives/")
        py_violations, found_acl_models, found_inherits, found_mc = _check_python_ast(
            py_file,
            addon_dir,
            base,
            rel_in_addon=rel_in_addon,
            lines=lines,
            tree=tree,
            is_primitive_module=is_primitive,
            enforce_tier_isolation=enforce_tier_isolation,
            custom_modules=custom_modules,
            ban_slop_comments=ban_slop_comments,
            profile=profile,
        )
        violations.extend(py_violations)
        acl_models.extend(found_acl_models)
        inherit_refs.extend(found_inherits)
        mc_models.extend(found_mc)

    if combined_index is not None and trans_deps is not None:
        violations.extend(
            _check_inherit_dependencies(
                inherit_refs,
                all_local_new_models=all_local_new_models,
                trans_deps=trans_deps,
                combined_index=combined_index,
            )
        )

    violations.extend(
        _check_security_acl(
            addon_dir,
            base,
            manifest,
            acl_models,
            combined_index=combined_index,
            trans_deps=trans_deps,
        )
    )

    xml_files = sorted(addon_dir.rglob("*.xml"))
    mc_rule_refs: set[str] = set()
    manifest_data_set = set(manifest.get("data") or []) if isinstance(manifest, dict) else set()
    for xml_file in xml_files:
        xml_viols, rule_refs = _check_xml_file(
            xml_file,
            addon_dir=addon_dir,
            base=base,
            combined_index=combined_index,
            trans_deps=trans_deps,
            edition=edition,
            enterprise_only=enterprise_only,
            profile=profile,
        )
        violations.extend(xml_viols)
        rel_in_addon = xml_file.relative_to(addon_dir).as_posix()
        if rel_in_addon in manifest_data_set or not manifest_data_set:
            mc_rule_refs.update(rule_refs)

    for model_name, model_path, lineno in mc_models:
        expected_model_ref = f"model_{model_name.replace('.', '_')}"
        if expected_model_ref not in mc_rule_refs:
            violations.append(
                Violation(
                    rule_id="ODOO19-MC-002",
                    severity="ERROR",
                    path=model_path,
                    line=lineno,
                    message=(
                        f"Multi-company model {model_name!r} defines 'company_id' without an "
                        "ir.rule filtering on 'company_ids' in manifest data XML."
                    ),
                )
            )

    violations.extend(_check_migrations(addon_dir, base, profile=profile))

    from harness.checks.code_org import check_addon_code_organization

    violations.extend(check_addon_code_organization(addon_dir, base, cfg))
    return violations


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for standalone structural gate execution."""
    args = argv if argv is not None else sys.argv[1:]
    targets = [Path(a) for a in args]
    violations = check_addons(targets)
    for item in violations:
        print(item.format_line())
    has_errors = any(v.severity == "ERROR" for v in violations)
    return 1 if has_errors else 0
