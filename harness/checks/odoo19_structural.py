"""Deterministic AST, XML, CSV, security, multi-company, and OCA layout checks (version-generic)."""

from __future__ import annotations

import ast
import csv
import io
import re
import sys
import tokenize
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

from lxml import etree

from harness.checks.odoo19_index import load_combined_index, transitive_depends
from harness.config import get_effective_edition, load_harness_config
from harness.core.decisions_store import read_decisions
from harness.standards import get_effective_odoo_version, load_standards_profile

ALLOWED_LICENSES = {"LGPL-3", "AGPL-3"}
DEPRECATED_MANIFEST_KEYS = {"description", "active"}
DEFAULT_MANIFEST_VERSION_RE = re.compile(r"^19\.0\.\d+\.\d+\.\d+$")
ADDON_SEARCH_ROOTS = ("02_modules/apps", "02_modules/custom")
TEST_FILE_RE = re.compile(r"^(test_[a-z0-9_]+)\.py$")
QUALIFIED_XML_ID_RE = re.compile(r"^([a-z][a-z0-9_]*)\.([a-zA-Z0-9_]+)$")
EVAL_REF_RE = re.compile(r"""\bref\(\s*["']([a-z][a-z0-9_]*\.[a-zA-Z0-9_]+)["']\s*\)""")
MIGRATION_FILE_RE = re.compile(r"^(pre|post|end)-.*\.py$")
MODEL_DOT_NAME_RE = re.compile(r"^[a-z][a-z0-9]*(\.[a-z][a-z0-9]*)+$")
SLOP_COMMENT_RE = re.compile(r"#\s*(?:TODO|FIXME|HACK|XXX|WORKAROUND)\b", re.IGNORECASE)
WAIVER_COMMENT_RE = re.compile(r"#\s*WAIVER\(([a-z-]+)\):\s*(DEC-\d{4}-\d{3})\b")
RELATIONAL_FIELDS = {"Many2one", "One2many", "Many2many"}
SHARED_COMODELS = {
    "res.company",
    "res.currency",
    "res.country",
    "res.country.state",
    "res.lang",
    "res.users",
    "res.groups",
}
SHARED_COMODEL_PREFIXES = ("ir.", "mail.", "utm.", "bus.")
ACL_MODEL_BASES = {"Model", "TransientModel"}
ALL_MODEL_BASES = {"Model", "TransientModel", "AbstractModel"}


@dataclass(frozen=True)
class Violation:
    """Represents a single deterministic rule violation."""

    rule_id: str
    severity: str
    path: str
    line: int
    message: str

    def format_line(self) -> str:
        """Render a compiler-style diagnostic line."""
        return f"{self.path}:{self.line}: [{self.severity}:{self.rule_id}] {self.message}"

    def to_dict(self) -> dict[str, object]:
        """Serialize violation to a plain dictionary."""
        return asdict(self)


def discover_addon_dirs(
    targets: Iterable[Path],
    repo_root: Path | None = None,
    *,
    include_third_party: bool = False,
) -> list[Path]:
    """Discover Odoo addon directories (containing __manifest__.py) from target paths."""
    root = repo_root or Path.cwd()
    ignored = (
        set()
        if include_third_party
        else {str(x) for x in (load_harness_config(root).get("odoo", {}).get("third_party_addons") or [])}
    )
    candidates = list(targets)
    if not candidates:
        candidates = [root / rel for rel in ADDON_SEARCH_ROOTS if (root / rel).exists()]

    addons: dict[Path, None] = {}
    for target in candidates:
        resolved = target if target.is_absolute() else (root / target)
        if not resolved.exists():
            continue
        if resolved.is_file():
            addon_dir = _find_enclosing_addon(resolved)
            if addon_dir is not None:
                addons[addon_dir] = None
            continue
        if (resolved / "__manifest__.py").is_file():
            addons[resolved.resolve()] = None
            continue
        for manifest in sorted(resolved.rglob("__manifest__.py")):
            addons[manifest.parent.resolve()] = None
    return sorted(
        p
        for p in addons
        if include_third_party or not (p.parent.name == "apps" and p.name in ignored)
    )


def _find_enclosing_addon(file_path: Path) -> Path | None:
    """Walk upwards to find the addon directory containing file_path."""
    current = file_path.resolve().parent
    while current != current.parent:
        if (current / "__manifest__.py").is_file():
            return current
        current = current.parent
    return None


def _rel_posix(path: Path, base: Path) -> str:
    """Return path relative to base using forward slashes when possible."""
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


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
    enterprise_only = set(cfg.get("odoo", {}).get("enterprise_only_modules", ()))
    allowed_licenses = set(
        cfg.get("odoo", {}).get("allowed_licenses", {}).get(edition, ALLOWED_LICENSES)
    )
    arch_cfg = cfg.get("architecture", {})
    enforce_tier_isolation = bool(arch_cfg.get("enforce_tier_isolation", True))
    primitive_modules = set(arch_cfg.get("primitive_modules", ()))
    slop_cfg = cfg.get("anti_slop", {})
    block_unsolicited_md = bool(slop_cfg.get("block_unsolicited_markdown", True))
    ban_slop_comments = bool(slop_cfg.get("ban_slop_comments", True))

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


def _check_manifest_assets(
    manifest_data: dict[str, object],
    manifest_rel: str,
    manifest_prof: dict[str, object],
) -> list[Violation]:
    """Validate manifest `assets` bundles against forbidden legacy bundles."""
    assets = manifest_data.get("assets")
    if not isinstance(assets, dict):
        return []
    forbidden = {str(b) for b in (manifest_prof.get("forbidden_asset_bundles") or [])}
    unit_bundle = str(manifest_prof.get("unit_test_bundle") or "web.assets_unit_tests")
    violations: list[Violation] = []
    for bundle in sorted(str(k) for k in assets):
        if bundle in forbidden:
            violations.append(
                Violation(
                    rule_id="ODOO19-ASSET-001",
                    severity="ERROR",
                    path=manifest_rel,
                    line=1,
                    message=(
                        f"Legacy asset bundle {bundle!r} is removed in this Odoo version; "
                        f"use {unit_bundle!r}."
                    ),
                )
            )
    return violations


def _check_manifest_and_layout(
    addon_dir: Path,
    base: Path,
    *,
    allowed_licenses: set[str] | None = None,
    block_unsolicited_md: bool = True,
    profile: dict[str, object] | None = None,
) -> tuple[dict[str, object] | None, list[Violation]]:
    """Validate OCA module layout, README.rst, tests/, icon, load order, and __manifest__.py."""
    violations: list[Violation] = []
    manifest_path = addon_dir / "__manifest__.py"
    manifest_rel = _rel_posix(manifest_path, base)

    if block_unsolicited_md:
        for md_file in sorted(addon_dir.rglob("*.md")):
            rel_in_addon = md_file.relative_to(addon_dir).as_posix()
            if not rel_in_addon.startswith("readme/"):
                violations.append(
                    Violation(
                        rule_id="ODOO19-SLOP-001",
                        severity="ERROR",
                        path=_rel_posix(md_file, base),
                        line=1,
                        message=(
                            f"Unsolicited Markdown file {rel_in_addon!r} inside addon is forbidden "
                            "(use README.rst or readme/*.md OCA fragments)."
                        ),
                    )
                )

    readme_path = addon_dir / "README.rst"
    if not readme_path.is_file() or not readme_path.read_text(encoding="utf-8").strip():
        violations.append(
            Violation(
                rule_id="OCA-STRUCT-001",
                severity="ERROR",
                path=_rel_posix(readme_path, base),
                line=1,
                message="Module must include a non-empty README.rst (OCA standard).",
            )
        )

    manifest_data: dict[str, object] | None = None
    try:
        raw_manifest = manifest_path.read_text(encoding="utf-8")
        parsed = ast.literal_eval(raw_manifest)
        if not isinstance(parsed, dict):
            raise ValueError("Manifest must evaluate to a dict.")
        manifest_data = parsed
    except Exception as exc:
        violations.append(
            Violation(
                rule_id="OCA-MANIFEST-001",
                severity="ERROR",
                path=manifest_rel,
                line=1,
                message=f"Invalid __manifest__.py: {exc}",
            )
        )
        return None, violations

    installable = bool(manifest_data.get("installable", True))
    if installable:
        violations.extend(_check_tests_layout(addon_dir, base))

    if manifest_data.get("application") is True:
        icon_path = addon_dir / "static" / "description" / "icon.png"
        if not icon_path.is_file():
            violations.append(
                Violation(
                    rule_id="OCA-STRUCT-004",
                    severity="ERROR",
                    path=manifest_rel,
                    line=1,
                    message=(
                        "Application modules ('application': True) must include "
                        "'static/description/icon.png'."
                    ),
                )
            )

    manifest_prof = dict((profile or {}).get("manifest") or {})
    ver_regex_str = str(manifest_prof.get("version_regex") or "")
    manifest_ver_re = (
        re.compile(ver_regex_str) if ver_regex_str else DEFAULT_MANIFEST_VERSION_RE
    )
    ver_prefix = str(manifest_prof.get("version_prefix") or "19.0.")
    version = str(manifest_data.get("version", ""))
    if not manifest_ver_re.match(version):
        violations.append(
            Violation(
                rule_id="OCA-MANIFEST-001",
                severity="ERROR",
                path=manifest_rel,
                line=1,
                message=(
                    f"Manifest 'version' must match {ver_prefix}x.y.z (got {version!r})."
                ),
            )
        )

    violations.extend(_check_manifest_assets(manifest_data, manifest_rel, manifest_prof))

    effective_licenses = allowed_licenses or ALLOWED_LICENSES
    license_name = str(manifest_data.get("license", ""))
    if license_name not in effective_licenses:
        violations.append(
            Violation(
                rule_id="OCA-MANIFEST-001",
                severity="ERROR",
                path=manifest_rel,
                line=1,
                message=(
                    f"Manifest 'license' must be one of {sorted(effective_licenses)} "
                    f"(got {license_name!r})."
                ),
            )
        )

    author = manifest_data.get("author")
    if not isinstance(author, str) or not author.strip():
        violations.append(
            Violation(
                rule_id="OCA-MANIFEST-001",
                severity="ERROR",
                path=manifest_rel,
                line=1,
                message="Manifest 'author' must be a non-empty string.",
            )
        )

    for bad_key in sorted(DEPRECATED_MANIFEST_KEYS & set(manifest_data.keys())):
        violations.append(
            Violation(
                rule_id="OCA-MANIFEST-001",
                severity="ERROR",
                path=manifest_rel,
                line=1,
                message=(
                    f"Deprecated manifest key {bad_key!r} is forbidden by OCA "
                    "(use README.rst instead of 'description'; drop 'active')."
                ),
            )
        )

    for key in ("data", "demo"):
        entries = manifest_data.get(key) or []
        if not isinstance(entries, list):
            continue
        seen: set[str] = set()
        for entry in entries:
            if not isinstance(entry, str):
                continue
            if entry in seen:
                violations.append(
                    Violation(
                        rule_id="OCA-MANIFEST-002",
                        severity="ERROR",
                        path=manifest_rel,
                        line=1,
                        message=f"Duplicate entry {entry!r} in manifest '{key}'.",
                    )
                )
            seen.add(entry)
            target_file = addon_dir / entry
            if not target_file.is_file():
                violations.append(
                    Violation(
                        rule_id="OCA-MANIFEST-002",
                        severity="ERROR",
                        path=manifest_rel,
                        line=1,
                        message=f"File {entry!r} listed in manifest '{key}' does not exist.",
                    )
                )

    violations.extend(_check_manifest_data_order(addon_dir, manifest_rel, manifest_data))
    violations.extend(_check_external_python_deps(base, manifest_rel, manifest_data))
    return manifest_data, violations


def _check_manifest_data_order(
    addon_dir: Path,
    manifest_rel: str,
    manifest_data: dict[str, object],
) -> list[Violation]:
    """Ensure security group XML precedes ACL CSV, which precedes views/*.xml."""
    violations: list[Violation] = []
    entries = manifest_data.get("data") or []
    if not isinstance(entries, list):
        return violations

    acl_rel = "security/ir.model.access.csv"
    if acl_rel not in entries:
        return violations
    acl_idx = entries.index(acl_rel)

    for idx, entry in enumerate(entries):
        if not isinstance(entry, str):
            continue
        if entry.startswith("views/") and entry.endswith(".xml") and idx < acl_idx:
            violations.append(
                Violation(
                    rule_id="OCA-MANIFEST-003",
                    severity="ERROR",
                    path=manifest_rel,
                    line=1,
                    message=(
                        f"View file {entry!r} is listed before {acl_rel!r} in manifest 'data'."
                    ),
                )
            )
        elif entry.startswith("security/") and entry.endswith(".xml") and idx > acl_idx:
            sec_file = addon_dir / entry
            if sec_file.is_file() and _xml_defines_groups(sec_file):
                violations.append(
                    Violation(
                        rule_id="OCA-MANIFEST-003",
                        severity="ERROR",
                        path=manifest_rel,
                        line=1,
                        message=(
                            f"Security group file {entry!r} must appear before {acl_rel!r} "
                            "in manifest 'data'."
                        ),
                    )
                )
    return violations


def _xml_defines_groups(xml_path: Path) -> bool:
    """Return True if xml_path defines res.groups, res.groups.privilege, or ir.module.category."""
    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        tree = etree.parse(str(xml_path), parser=parser)
        for elem in tree.getroot().iter("record"):
            if elem.attrib.get("model") in {
                "res.groups",
                "res.groups.privilege",
                "ir.module.category",
            }:
                return True
    except Exception:
        return False
    return False


def _norm_pkg(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def _check_external_python_deps(
    base: Path,
    manifest_rel: str,
    manifest_data: dict[str, object],
) -> list[Violation]:
    """Ensure manifest external_dependencies.python packages are listed in docker/requirements.txt."""
    ext_deps = manifest_data.get("external_dependencies")
    if not isinstance(ext_deps, dict):
        return []
    py_deps = ext_deps.get("python")
    if not isinstance(py_deps, (list, tuple)) or not py_deps:
        return []

    req_file = base / "docker" / "requirements.txt"
    if not req_file.is_file():
        return []

    declared_reqs: set[str] = set()
    for raw_line in req_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        pkg = re.split(r"[=<>!~\[;\s]", line, maxsplit=1)[0]
        if pkg:
            declared_reqs.add(_norm_pkg(pkg))

    violations: list[Violation] = []
    for dep in py_deps:
        if isinstance(dep, str) and dep.strip() and _norm_pkg(dep) not in declared_reqs:
            violations.append(
                Violation(
                    rule_id="ODOO19-DEP-003",
                    severity="ERROR",
                    path=manifest_rel,
                    line=1,
                    message=(
                        f"Python external dependency {dep!r} is missing from docker/requirements.txt."
                    ),
                )
            )
    return violations


def _check_manifest_dependencies(
    addon_dir: Path,
    base: Path,
    manifest: dict[str, object] | None,
    combined_index: dict[str, dict[str, list[str]]],
    *,
    edition: str = "community",
    enterprise_only: set[str] | None = None,
) -> list[Violation]:
    """Ensure every manifest dependency exists in index and respects CE/EE edition."""
    if manifest is None:
        return []
    deps = manifest.get("depends") or []
    if not isinstance(deps, (list, tuple)):
        return []
    manifest_rel = _rel_posix(addon_dir / "__manifest__.py", base)
    ee_set = enterprise_only or set()
    violations: list[Violation] = []
    for dep in deps:
        if not isinstance(dep, str) or not dep.strip():
            continue
        if edition == "community" and dep in ee_set:
            violations.append(
                Violation(
                    rule_id="ODOO19-ED-001",
                    severity="ERROR",
                    path=manifest_rel,
                    line=1,
                    message=(
                        f"Module {dep!r} is Odoo Enterprise-only and forbidden in Community edition "
                        "(set odoo.edition='enterprise' in harness/config.yaml if targeting Enterprise)."
                    ),
                )
            )
            continue
        if dep not in combined_index:
            violations.append(
                Violation(
                    rule_id="ODOO19-DEP-001",
                    severity="ERROR",
                    path=manifest_rel,
                    line=1,
                    message=f"Unknown manifest dependency {dep!r} (not found in 01_base or 02_modules).",
                )
            )
    return violations


def _check_inherit_dependencies(
    inherit_refs: list[tuple[str, str, int]],
    *,
    all_local_new_models: set[str],
    trans_deps: set[str],
    combined_index: dict[str, dict[str, list[str]]],
) -> list[Violation]:
    """Ensure every _inherit model exists locally or in transitive manifest depends."""
    allowed_models: set[str] = set(all_local_new_models)
    for dep in trans_deps:
        entry = combined_index.get(dep)
        if entry:
            allowed_models.update(entry.get("models", ()))

    violations: list[Violation] = []
    for inherited_model, rel_path, lineno in inherit_refs:
        if inherited_model not in allowed_models:
            violations.append(
                Violation(
                    rule_id="ODOO19-DEP-002",
                    severity="ERROR",
                    path=rel_path,
                    line=lineno,
                    message=(
                        f"Inherited model {inherited_model!r} is not defined in this module "
                        "or its transitive manifest 'depends'."
                    ),
                )
            )
    return violations


def _check_tests_layout(addon_dir: Path, base: Path) -> list[Violation]:
    """Ensure installable modules have tests/__init__.py importing all test_*.py."""
    violations: list[Violation] = []
    tests_dir = addon_dir / "tests"
    tests_init = tests_dir / "__init__.py"
    test_files = (
        sorted(p for p in tests_dir.glob("test_*.py") if TEST_FILE_RE.match(p.name))
        if tests_dir.is_dir()
        else []
    )
    if not tests_init.is_file() or not test_files:
        violations.append(
            Violation(
                rule_id="OCA-STRUCT-002",
                severity="ERROR",
                path=_rel_posix(tests_dir, base),
                line=1,
                message=(
                    "Installable module must contain tests/__init__.py and at least "
                    "one tests/test_*.py suite."
                ),
            )
        )
        return violations

    try:
        tree = ast.parse(tests_init.read_text(encoding="utf-8"), filename=str(tests_init))
    except SyntaxError as exc:
        violations.append(
            Violation(
                rule_id="OCA-STRUCT-003",
                severity="ERROR",
                path=_rel_posix(tests_init, base),
                line=exc.lineno or 1,
                message=f"Syntax error in tests/__init__.py: {exc.msg}",
            )
        )
        return violations

    imported_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 1:
            if node.module:
                imported_names.add(node.module)
            else:
                for alias in node.names:
                    imported_names.add(alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imported_names.add(alias.name.split(".")[-1])

    for test_file in test_files:
        stem = test_file.stem
        if stem not in imported_names:
            violations.append(
                Violation(
                    rule_id="OCA-STRUCT-003",
                    severity="ERROR",
                    path=_rel_posix(tests_init, base),
                    line=1,
                    message=(
                        f"Test module '{stem}' exists in tests/ but is not imported "
                        "in tests/__init__.py."
                    ),
                )
            )
    return violations


def _extract_model_meta(class_node: ast.ClassDef) -> tuple[str | None, set[str]]:
    """Return (new_model_name_if_new, base_names_set) for an Odoo model class."""
    bases = set()
    for b in class_node.bases:
        if isinstance(b, ast.Attribute):
            bases.add(b.attr)
        elif isinstance(b, ast.Name):
            bases.add(b.id)

    if not (bases & ALL_MODEL_BASES):
        return None, bases

    name_val, inherit_vals = _extract_name_and_inherits(class_node)
    if not name_val or name_val in inherit_vals:
        return None, bases
    return name_val, bases


def _extract_name_and_inherits(class_node: ast.ClassDef) -> tuple[str | None, list[str]]:
    """Extract literal _name and _inherit strings from an Odoo model class body."""
    name_val: str | None = None
    inherit_vals: list[str] = []
    for stmt in class_node.body:
        if not isinstance(stmt, ast.Assign):
            continue
        for target in stmt.targets:
            if not isinstance(target, ast.Name):
                continue
            if (
                target.id == "_name"
                and isinstance(stmt.value, ast.Constant)
                and isinstance(stmt.value.value, str)
            ):
                name_val = stmt.value.value
            elif target.id == "_inherit":
                if isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                    inherit_vals.append(stmt.value.value)
                elif isinstance(stmt.value, (ast.List, ast.Tuple)):
                    for elt in stmt.value.elts:
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                            inherit_vals.append(elt.value)
    return name_val, inherit_vals


@dataclass(frozen=True)
class _WaiverCtx:
    repo_root: Path
    addon_name: str
    rel_path: str


def _decision_matches_waiver(
    rec: dict[str, object],
    dec_ids: list[str],
    kind: str,
    wctx: _WaiverCtx,
) -> bool:
    if (
        rec.get("decision_id") not in dec_ids
        or rec.get("waiver_kind") != kind
        or rec.get("target_unit") != wctx.addon_name
    ):
        return False
    scope_f = rec.get("scope_file")
    if not scope_f:
        return True
    rel_norm = wctx.rel_path.replace("\\", "/").lstrip("./")
    sf = str(scope_f).strip().replace("\\", "/").lstrip("./")
    return rel_norm == sf or rel_norm.endswith(f"/{sf}")


def _has_valid_waiver(
    lines: list[str],
    line_range: range,
    *,
    kind: str,
    wctx: _WaiverCtx,
) -> bool:
    """Return True if any line in line_range has an active DEC waiver matching kind & unit."""
    dec_ids = [
        match.group(2)
        for idx in line_range
        if 0 <= idx < len(lines)
        for match in WAIVER_COMMENT_RE.finditer(lines[idx])
        if match.group(1) == kind
    ]
    if not dec_ids:
        return False
    try:
        records = read_decisions(wctx.repo_root, wctx.addon_name)
    except (ValueError, OSError):
        return False
    return any(_decision_matches_waiver(rec, dec_ids, kind, wctx) for rec in records)


def _route_comment_range(lines: list[str], dec_lineno: int, func_lineno: int) -> range:
    start_idx = max(0, dec_lineno - 1)
    idx = start_idx - 1
    while idx >= 0 and lines[idx].strip().startswith("#"):
        start_idx = idx
        idx -= 1
    end_idx = min(len(lines), max(dec_lineno, func_lineno))
    return range(start_idx, end_idx)


def _extract_comodel(call_node: ast.Call) -> str | None:
    """Extract constant string comodel_name from fields.Many2one/One2many/Many2many call."""
    if call_node.args and isinstance(call_node.args[0], ast.Constant):
        if isinstance(call_node.args[0].value, str):
            return call_node.args[0].value
    for kw in call_node.keywords:
        if kw.arg == "comodel_name" and isinstance(kw.value, ast.Constant):
            if isinstance(kw.value.value, str):
                return kw.value.value
    return None


def _has_true_kwarg(call_node: ast.Call, kw_name: str) -> bool:
    for kw in call_node.keywords:
        if kw.arg == kw_name and isinstance(kw.value, ast.Constant) and kw.value.value is True:
            return True
    return False


def _check_multi_company_class(
    class_node: ast.ClassDef,
    *,
    lines: list[str],
    wctx: _WaiverCtx,
) -> tuple[list[Violation], str | None]:
    """Check _check_company_auto and check_company=True when class defines company_id."""
    rel_path = wctx.rel_path
    violations: list[Violation] = []
    if _has_valid_waiver(lines, range(class_node.lineno - 2, class_node.lineno), kind="multi-company-exempt", wctx=wctx):
        return violations, None

    name_val, inherit_vals = _extract_name_and_inherits(class_node)
    model_name = name_val or (inherit_vals[0] if len(inherit_vals) == 1 else None)

    has_company_id = False
    has_check_company_auto = False
    rel_fields: list[tuple[str, str | None, ast.Call, int]] = []

    for stmt in class_node.body:
        if not isinstance(stmt, ast.Assign):
            continue
        for target in stmt.targets:
            if not isinstance(target, ast.Name):
                continue
            if (
                target.id == "_check_company_auto"
                and isinstance(stmt.value, ast.Constant)
                and stmt.value.value is True
            ):
                has_check_company_auto = True
            if isinstance(stmt.value, ast.Call):
                field_type = _field_call_name(stmt.value)
                if field_type in RELATIONAL_FIELDS:
                    comodel = _extract_comodel(stmt.value)
                    if target.id == "company_id" and comodel == "res.company":
                        has_company_id = True
                    elif target.id != "company_id":
                        rel_fields.append((target.id, comodel, stmt.value, stmt.lineno))

    if not has_company_id:
        return violations, None

    if not has_check_company_auto:
        violations.append(
            Violation(
                rule_id="ODOO19-MC-001",
                severity="ERROR",
                path=rel_path,
                line=class_node.lineno,
                message=(
                    f"Model {model_name or class_node.name!r} defines 'company_id' so it must "
                    "set '_check_company_auto = True'."
                ),
            )
        )

    for field_name, comodel, call_node, lineno in rel_fields:
        if comodel and (
            comodel in SHARED_COMODELS or comodel.startswith(SHARED_COMODEL_PREFIXES)
        ):
            continue
        if _has_valid_waiver(lines, range(lineno - 2, lineno), kind="check-company-exempt", wctx=wctx):
            continue
        if not _has_true_kwarg(call_node, "check_company"):
            violations.append(
                Violation(
                    rule_id="ODOO19-MC-003",
                    severity="ERROR",
                    path=rel_path,
                    line=lineno,
                    message=(
                        f"Relational field {field_name!r} on multi-company model must set "
                        "'check_company=True' (or annotate '# WAIVER(check-company-exempt): DEC-YYYY-NNN')."
                    ),
                )
            )

    return violations, model_name


def _field_call_name(call_node: ast.Call) -> str | None:
    if isinstance(call_node.func, ast.Attribute):
        return call_node.func.attr
    if isinstance(call_node.func, ast.Name):
        return call_node.func.id
    return None


def _check_route_decorators(
    func_node: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    lines: list[str],
    wctx: _WaiverCtx,
    forbid_type_json: bool = True,
) -> list[Violation]:
    """Check @http.route / @route decorators for Odoo 19 JSON-RPC and auth/CSRF reviews."""
    rel_path = wctx.rel_path
    violations: list[Violation] = []
    for dec in func_node.decorator_list:
        if not isinstance(dec, ast.Call):
            continue
        dec_name = _field_call_name(dec)
        if dec_name != "route":
            continue
        for kw in dec.keywords:
            if (
                forbid_type_json
                and kw.arg == "type"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value == "json"
            ):
                violations.append(
                    Violation(
                        rule_id="ODOO19-PY-008",
                        severity="ERROR",
                        path=rel_path,
                        line=dec.lineno,
                        message="@route(type='json') is deprecated in Odoo 19+; use type='jsonrpc'.",
                    )
                )
            elif (
                kw.arg == "auth"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value in {"public", "none"}
            ):
                if not _has_valid_waiver(
                    lines, _route_comment_range(lines, dec.lineno, func_node.lineno), kind="auth-review", wctx=wctx
                ):
                    violations.append(
                        Violation(
                            rule_id="ODOO19-SEC-004",
                            severity="ERROR",
                            path=rel_path,
                            line=dec.lineno,
                            message=(
                                f"Route with auth={kw.value.value!r} requires an active "
                                "'# WAIVER(auth-review): DEC-YYYY-NNN' decision comment."
                            ),
                        )
                    )
            elif (
                kw.arg == "csrf"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value is False
            ):
                if not _has_valid_waiver(
                    lines, _route_comment_range(lines, dec.lineno, func_node.lineno), kind="csrf-review", wctx=wctx
                ):
                    violations.append(
                        Violation(
                            rule_id="ODOO19-SEC-004",
                            severity="ERROR",
                            path=rel_path,
                            line=dec.lineno,
                            message=(
                                "Route with csrf=False requires an active "
                                "'# WAIVER(csrf-review): DEC-YYYY-NNN' decision comment."
                            ),
                        )
                    )
    return violations


def _is_raw_x2many_tuple(node: ast.AST) -> bool:
    """Return True for legacy Odoo x2many 3-tuples like `(0, 0, {...})` or `(6, 0, ids)`."""
    if not isinstance(node, ast.Tuple) or len(node.elts) != 3:
        return False
    code_elt, id_elt, third_elt = node.elts
    if not isinstance(code_elt, ast.Constant) or type(code_elt.value) is not int:
        return False
    code = code_elt.value
    if code in {0, 1}:
        return isinstance(third_elt, ast.Dict)
    if code == 6:
        id_zero = isinstance(id_elt, ast.Constant) and id_elt.value == 0
        return id_zero and isinstance(
            third_elt, (ast.List, ast.Call, ast.Attribute, ast.Name, ast.Set, ast.Tuple)
        )
    if code in {2, 3, 4}:
        third_zero = isinstance(third_elt, ast.Constant) and third_elt.value in {0, False}
        nonzero_or_expr = isinstance(id_elt, (ast.Name, ast.Attribute, ast.Call)) or (
            isinstance(id_elt, ast.Constant)
            and type(id_elt.value) is int
            and id_elt.value > 0
        )
        return third_zero and nonzero_or_expr
    return False


def _has_decorator_named(func: ast.FunctionDef | ast.AsyncFunctionDef, target: str) -> bool:
    for dec in func.decorator_list:
        if isinstance(dec, ast.Name) and dec.id == target:
            return True
        if isinstance(dec, ast.Attribute) and dec.attr == target:
            return True
    return False


def _check_n_plus_one_loops(
    tree: ast.Module,
    rel_path: str,
    py_prof: dict[str, object],
) -> list[Violation]:
    """Warn on ORM search()/search_count()/browse() inside `for ... in self:` loops."""
    if not py_prof.get("warn_n_plus_one_in_self_loop", True):
        return []
    violations: list[Violation] = []
    for loop in ast.walk(tree):
        if not isinstance(loop, ast.For):
            continue
        if not (isinstance(loop.iter, ast.Name) and loop.iter.id == "self"):
            continue
        for inner in ast.walk(loop):
            if not isinstance(inner, ast.Call):
                continue
            if (
                isinstance(inner.func, ast.Attribute)
                and inner.func.attr in {"search", "search_count", "browse"}
            ):
                violations.append(
                    Violation(
                        rule_id="ODOO19-PERF-001",
                        severity="WARNING",
                        path=rel_path,
                        line=inner.lineno,
                        message=(
                            f"Potential N+1 ORM query '.{inner.func.attr}()' inside "
                            "'for ... in self:' loop; batch or prefetch outside loop."
                        ),
                    )
                )
    return violations


def _check_python_ast(
    py_file: Path,
    addon_dir: Path,
    base: Path,
    *,
    rel_in_addon: str,
    lines: list[str],
    tree: ast.Module,
    is_primitive_module: bool = False,
    enforce_tier_isolation: bool = True,
    custom_modules: set[str] | None = None,
    ban_slop_comments: bool = True,
    profile: dict[str, object] | None = None,
) -> tuple[
    list[Violation],
    list[tuple[str, str, int]],
    list[tuple[str, str, int]],
    list[tuple[str, str, int]],
]:
    """Run AST checks for Odoo anti-patterns and collect ACL/inherit/MC metadata."""
    violations: list[Violation] = []
    acl_models: list[tuple[str, str, int]] = []
    inherit_refs: list[tuple[str, str, int]] = []
    mc_models: list[tuple[str, str, int]] = []
    py_prof = dict((profile or {}).get("python") or {})

    rel_path = _rel_posix(py_file, base)
    wctx = _WaiverCtx(repo_root=base, addon_name=addon_dir.name, rel_path=rel_path)
    is_test_file = rel_in_addon.startswith("tests/")
    is_runtime_code = rel_in_addon.startswith(
        ("models/", "wizard/", "wizards/", "controllers/", "primitives/")
    )
    is_apps_tier = addon_dir.parent.name == "apps"
    blocked_custom_imports = custom_modules if (enforce_tier_isolation and is_apps_tier and custom_modules) else set()

    if ban_slop_comments and is_runtime_code and not is_test_file:
        try:
            tokens = tokenize.generate_tokens(io.StringIO("\n".join(lines)).readline)
            for tok_type, tok_str, start, _, _ in tokens:
                if tok_type == tokenize.COMMENT and SLOP_COMMENT_RE.search(tok_str):
                    violations.append(
                        Violation(
                            rule_id="ODOO19-SLOP-002",
                            severity="ERROR",
                            path=rel_path,
                            line=start[0],
                            message=(
                                "Unresolved slop/workaround comment found; implement root-cause fix "
                                "or track as a task in docs/06_project/tasks.json."
                            ),
                        )
                    )
        except tokenize.TokenError:
            pass

    if is_runtime_code and not is_test_file:
        violations.extend(_check_n_plus_one_loops(tree, rel_path, py_prof))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if py_prof.get("forbid_odoo_osv", True) and (
                    alias.name == "odoo.osv" or alias.name.startswith("odoo.osv.")
                ):
                    violations.append(
                        Violation(
                            rule_id="ODOO19-PY-006",
                            severity="ERROR",
                            path=rel_path,
                            line=node.lineno,
                            message="'odoo.osv' is deprecated in this Odoo version; use 'odoo.fields.Domain'.",
                        )
                    )
                if blocked_custom_imports and alias.name.startswith("odoo.addons."):
                    imported_mod = alias.name.split(".")[2] if len(alias.name.split(".")) >= 3 else ""
                    if imported_mod in blocked_custom_imports:
                        violations.append(
                            Violation(
                                rule_id="ODOO19-ARCH-001",
                                severity="ERROR",
                                path=rel_path,
                                line=node.lineno,
                                message=(
                                    f"Reusable module in 02_modules/apps/ must not import from "
                                    f"02_modules/custom/{imported_mod}."
                                ),
                            )
                        )

        elif isinstance(node, ast.ImportFrom):
            if (
                py_prof.get("forbid_odoo_osv", True)
                and node.module
                and (node.module == "odoo.osv" or node.module.startswith("odoo.osv."))
            ):
                violations.append(
                    Violation(
                        rule_id="ODOO19-PY-006",
                        severity="ERROR",
                        path=rel_path,
                        line=node.lineno,
                        message="'odoo.osv' is deprecated in this Odoo version; use 'odoo.fields.Domain'.",
                    )
                )
            if blocked_custom_imports and node.module and node.module.startswith("odoo.addons."):
                imported_mod = node.module.split(".")[2] if len(node.module.split(".")) >= 3 else ""
                if imported_mod in blocked_custom_imports:
                    violations.append(
                        Violation(
                            rule_id="ODOO19-ARCH-001",
                            severity="ERROR",
                            path=rel_path,
                            line=node.lineno,
                            message=(
                                f"Reusable module in 02_modules/apps/ must not import from "
                                f"02_modules/custom/{imported_mod}."
                            ),
                        )
                    )

        elif isinstance(node, ast.ClassDef):
            new_model, bases = _extract_model_meta(node)
            if new_model and (bases & ACL_MODEL_BASES):
                acl_models.append((new_model, rel_path, node.lineno))
            if new_model and (bases & ACL_MODEL_BASES) and is_runtime_code and not is_test_file:
                violations.extend(_check_new_model_oca_conventions(node, new_model, rel_path))
            if bases & ALL_MODEL_BASES:
                name_val, inherit_vals = _extract_name_and_inherits(node)
                for inh in inherit_vals:
                    if name_val and inh == name_val and not _is_extension_class(node):
                        continue
                    inherit_refs.append((inh, rel_path, node.lineno))
                if is_runtime_code and ("Model" in bases):
                    mc_viols, mc_model = _check_multi_company_class(
                        node, lines=lines, wctx=wctx
                    )
                    violations.extend(mc_viols)
                    if mc_model:
                        mc_models.append((mc_model, rel_path, node.lineno))
            violations.extend(
                _check_class_body(
                    node,
                    rel_path,
                    py_prof=py_prof,
                    is_model_class=bool(bases & ACL_MODEL_BASES),
                )
            )

        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if is_runtime_code and not is_test_file:
                violations.extend(
                    _check_route_decorators(
                        node,
                        lines=lines,
                        wctx=wctx,
                        forbid_type_json=bool(py_prof.get("forbid_route_type_json", True)),
                    )
                )

        elif isinstance(node, ast.Attribute):
            if node.attr == "_cr" and py_prof.get("forbid_self_cr", True):
                violations.append(
                    Violation(
                        rule_id="ODOO19-PY-004",
                        severity="ERROR",
                        path=rel_path,
                        line=node.lineno,
                        message="Direct '_cr' access is deprecated in this Odoo version; use 'self.env.cr'.",
                    )
                )
            elif node.attr == "groups_id" and py_prof.get("forbid_groups_id", True):
                violations.append(
                    Violation(
                        rule_id="ODOO19-PY-002",
                        severity="ERROR",
                        path=rel_path,
                        line=node.lineno,
                        message="'groups_id' was renamed to 'group_ids' in Odoo 19+.",
                    )
                )

        elif (
            isinstance(node, ast.Constant)
            and node.value == "groups_id"
            and py_prof.get("forbid_groups_id", True)
        ):
            violations.append(
                Violation(
                    rule_id="ODOO19-PY-002",
                    severity="ERROR",
                    path=rel_path,
                    line=node.lineno,
                    message="'groups_id' was renamed to 'group_ids' in Odoo 19+.",
                )
            )

        elif (
            isinstance(node, ast.List)
            and py_prof.get("forbid_raw_x2many_tuples", True)
            and is_runtime_code
            and not is_test_file
        ):
            for elt in node.elts:
                if _is_raw_x2many_tuple(elt):
                    violations.append(
                        Violation(
                            rule_id="ODOO19-PY-010",
                            severity="ERROR",
                            path=rel_path,
                            line=elt.lineno,
                            message=(
                                "Raw x2many command tuple is deprecated; "
                                "use `odoo.fields.Command` helpers (create/update/unlink/link/set)."
                            ),
                        )
                    )

        elif isinstance(node, ast.Call):
            violations.extend(
                _check_call_node(
                    node,
                    lines=lines,
                    wctx=wctx,
                    is_test_file=is_test_file,
                    is_runtime_code=is_runtime_code,
                    is_primitive_module=is_primitive_module,
                    py_prof=py_prof,
                )
            )

    return violations, acl_models, inherit_refs, mc_models


def _is_extension_class(class_node: ast.ClassDef) -> bool:
    name_val, inherit_vals = _extract_name_and_inherits(class_node)
    return bool(inherit_vals) and (name_val is None or name_val in inherit_vals)


def _check_new_model_oca_conventions(
    class_node: ast.ClassDef,
    model_name: str,
    rel_path: str,
) -> list[Violation]:
    """Enforce OCA _description and dot-notation _name on new Odoo models."""
    violations: list[Violation] = []
    name_lineno = class_node.lineno
    has_description = False

    for stmt in class_node.body:
        if not isinstance(stmt, ast.Assign):
            continue
        for target in stmt.targets:
            if not isinstance(target, ast.Name):
                continue
            if target.id == "_name":
                name_lineno = stmt.lineno
            elif (
                target.id == "_description"
                and isinstance(stmt.value, ast.Constant)
                and isinstance(stmt.value.value, str)
                and stmt.value.value.strip()
            ):
                has_description = True

    if not has_description:
        violations.append(
            Violation(
                rule_id="OCA-MODEL-001",
                severity="ERROR",
                path=rel_path,
                line=class_node.lineno,
                message=(
                    f"Model {model_name!r} is missing a non-empty '_description' attribute; "
                    "add `_description = \"<Human Title>\"` per OCA guidelines."
                ),
            )
        )

    if not MODEL_DOT_NAME_RE.match(model_name):
        suggested = model_name.replace("_", ".")
        violations.append(
            Violation(
                rule_id="OCA-MODEL-002",
                severity="ERROR",
                path=rel_path,
                line=name_lineno,
                message=(
                    f"Model _name {model_name!r} must use lowercase dot notation without "
                    f"underscores (rename to {suggested!r})."
                ),
            )
        )

    return violations


def _check_class_body(
    class_node: ast.ClassDef,
    rel_path: str,
    *,
    py_prof: dict[str, object] | None = None,
    is_model_class: bool = False,
) -> list[Violation]:
    """Check Odoo model class attributes and deprecated methods."""
    violations: list[Violation] = []
    prof = py_prof or {}
    for stmt in class_node.body:
        if isinstance(stmt, ast.Assign) and prof.get("forbid_sql_constraints", True):
            for target in stmt.targets:
                if isinstance(target, ast.Name) and target.id == "_sql_constraints":
                    violations.append(
                        Violation(
                            rule_id="ODOO19-PY-001",
                            severity="ERROR",
                            path=rel_path,
                            line=stmt.lineno,
                            message=(
                                "'_sql_constraints' is deprecated in Odoo 19+; "
                                "use 'models.Constraint(...)'."
                            ),
                        )
                    )
        elif isinstance(stmt, ast.FunctionDef):
            if stmt.name == "name_get" and prof.get("forbid_name_get", True):
                violations.append(
                    Violation(
                        rule_id="ODOO19-PY-003",
                        severity="ERROR",
                        path=rel_path,
                        line=stmt.lineno,
                        message=(
                            "'name_get()' was removed in Odoo 17+; "
                            "override '_compute_display_name()' instead."
                        ),
                    )
                )
            elif (
                stmt.name == "create"
                and is_model_class
                and prof.get("require_model_create_multi", True)
                and not _has_decorator_named(stmt, "model_create_multi")
            ):
                violations.append(
                    Violation(
                        rule_id="ODOO19-PY-011",
                        severity="ERROR",
                        path=rel_path,
                        line=stmt.lineno,
                        message=(
                            "Model 'create()' override must be decorated with "
                            "'@api.model_create_multi'."
                        ),
                    )
                )
    return violations


def _check_call_node(
    node: ast.Call,
    *,
    lines: list[str],
    wctx: _WaiverCtx,
    is_test_file: bool,
    is_runtime_code: bool,
    is_primitive_module: bool = False,
    py_prof: dict[str, object] | None = None,
) -> list[Violation]:
    """Check dangerous or deprecated calls (sudo, execute SQL, commit, read_group, access API)."""
    rel_path = wctx.rel_path
    violations: list[Violation] = []
    if not isinstance(node.func, ast.Attribute):
        return violations
    prof = py_prof or {}

    attr = node.func.attr
    if attr == "sudo" and is_runtime_code and not is_test_file:
        if not _has_valid_waiver(lines, range(node.lineno - 2, node.lineno), kind="sudo", wctx=wctx):
            violations.append(
                Violation(
                    rule_id="ODOO19-SEC-002",
                    severity="ERROR",
                    path=rel_path,
                    line=node.lineno,
                    message=(
                        "'.sudo()' requires an active '# WAIVER(sudo): DEC-YYYY-NNN' decision "
                        "comment on the same or preceding line. [AGENT-FIX] Wrap narrow privileged "
                        "operations in `primitives/` or record a human-approved waiver."
                    ),
                )
            )

    elif attr == "commit" and not is_test_file:
        if _looks_like_cursor(node.func.value):
            violations.append(
                Violation(
                    rule_id="ODOO19-PY-005",
                    severity="ERROR",
                    path=rel_path,
                    line=node.lineno,
                    message="Manual 'cr.commit()' is forbidden outside tests.",
                )
            )

    elif (
        attr == "read_group"
        and prof.get("forbid_read_group", True)
        and is_runtime_code
        and not is_test_file
    ):
        violations.append(
            Violation(
                rule_id="ODOO19-PY-007",
                severity="ERROR",
                path=rel_path,
                line=node.lineno,
                message=(
                    "'read_group()' is deprecated in Odoo 19+; "
                    "use '_read_group()' or 'formatted_read_group()'."
                ),
            )
        )

    elif (
        attr in {"check_access_rights", "check_access_rule", "_filter_access_rules"}
        and prof.get("forbid_check_access_rights", True)
    ):
        violations.append(
            Violation(
                rule_id="ODOO19-PY-009",
                severity="ERROR",
                path=rel_path,
                line=node.lineno,
                message=(
                    f"'{attr}()' is deprecated in Odoo 18+; "
                    "use 'check_access()', 'has_access()', or '_filtered_access()'."
                ),
            )
        )

    elif attr in {"execute", "execute_query"} and node.args:
        if _looks_like_cursor(node.func.value) or attr == "execute_query":
            first_arg = node.args[0]
            if _is_dynamic_sql_expr(first_arg):
                violations.append(
                    Violation(
                        rule_id="ODOO19-SEC-003",
                        severity="ERROR",
                        path=rel_path,
                        line=node.lineno,
                        message=(
                            "Dynamic string SQL interpolation/concatenation is forbidden; "
                            "use odoo.tools.SQL(...) or parameterized query tuples."
                        ),
                    )
                )
            elif (
                is_runtime_code
                and not is_test_file
                and not is_primitive_module
                and not _has_valid_waiver(lines, range(node.lineno - 2, node.lineno), kind="sql-review", wctx=wctx)
            ):
                violations.append(
                    Violation(
                        rule_id="ODOO19-ARCH-002",
                        severity="ERROR",
                        path=rel_path,
                        line=node.lineno,
                        message=(
                            "Direct SQL execution outside primitive_modules/primitives/ requires "
                            "'# WAIVER(sql-review): DEC-YYYY-NNN' on the same or preceding line (prefer ORM methods). "
                            "[AGENT-FIX] Wrap parameterized SQL helpers in `primitives/`."
                        ),
                    )
                )

    return violations


def _looks_like_cursor(expr: ast.AST) -> bool:
    """Heuristic check whether expr refers to cr / env.cr."""
    if isinstance(expr, ast.Name) and expr.id in {"cr", "_cr"}:
        return True
    if isinstance(expr, ast.Attribute) and expr.attr in {"cr", "_cr"}:
        return True
    return False


def _is_dynamic_sql_expr(expr: ast.AST) -> bool:
    """Detect f-strings, %, +, or .format(...) in SQL query argument."""
    if isinstance(expr, ast.JoinedStr):
        return True
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Mod, ast.Add)):
        return True
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and expr.func.attr == "format"
    ):
        return True
    return False


def _validate_cross_module_ref(
    qualified_id: str,
    *,
    addon_name: str,
    rel_path: str,
    lineno: int,
    combined_index: dict[str, dict[str, list[str]]] | None,
    trans_deps: set[str] | None,
    edition: str = "community",
    enterprise_only: set[str] | None = None,
) -> list[Violation]:
    """Validate mod.xml_id against transitive depends and target module XML IDs."""
    match = QUALIFIED_XML_ID_RE.match(qualified_id)
    if not match:
        return []
    target_mod, xml_id = match.group(1), match.group(2)
    if target_mod == addon_name:
        return []

    violations: list[Violation] = []
    if edition == "community" and enterprise_only and target_mod in enterprise_only:
        violations.append(
            Violation(
                rule_id="ODOO19-ED-001",
                severity="ERROR",
                path=rel_path,
                line=lineno,
                message=(
                    f"XML ID {qualified_id!r} targets Enterprise-only module {target_mod!r} "
                    "in Community edition."
                ),
            )
        )
    if combined_index is None or trans_deps is None:
        return violations
    if target_mod not in trans_deps:
        violations.append(
            Violation(
                rule_id="ODOO19-XML-006",
                severity="ERROR",
                path=rel_path,
                line=lineno,
                message=(
                    f"Cross-module XML ID {qualified_id!r} references {target_mod!r}, "
                    "which is not in transitive manifest 'depends'."
                ),
            )
        )
    if target_mod in combined_index:
        known_ids = combined_index[target_mod].get("xml_ids", [])
        is_dynamic_module_id = (
            target_mod == "base"
            and xml_id.startswith("module_")
            and xml_id[len("module_") :] in combined_index
        )
        if xml_id not in known_ids and not is_dynamic_module_id:
            violations.append(
                Violation(
                    rule_id="ODOO19-XML-007",
                    severity="ERROR",
                    path=rel_path,
                    line=lineno,
                    message=f"XML ID {qualified_id!r} was not found in module {target_mod!r}.",
                )
            )
    return violations


def _check_security_acl(
    addon_dir: Path,
    base: Path,
    manifest: dict[str, object] | None,
    acl_models: list[tuple[str, str, int]],
    *,
    combined_index: dict[str, dict[str, list[str]]] | None = None,
    trans_deps: set[str] | None = None,
) -> list[Violation]:
    """Verify every new concrete/transient model has valid ACL rows with groups."""
    violations: list[Violation] = []
    acl_path = addon_dir / "security" / "ir.model.access.csv"
    acl_rel = _rel_posix(acl_path, base)

    if acl_models and manifest is not None:
        data_files = manifest.get("data") or []
        if isinstance(data_files, list) and "security/ir.model.access.csv" not in data_files:
            violations.append(
                Violation(
                    rule_id="ODOO19-SEC-001",
                    severity="ERROR",
                    path=_rel_posix(addon_dir / "__manifest__.py", base),
                    line=1,
                    message=(
                        "Module defines concrete/transient models so 'security/ir.model.access.csv' "
                        "must be listed in manifest 'data'."
                    ),
                )
            )

    if not acl_path.is_file():
        for model_name, model_path, lineno in acl_models:
            violations.append(
                Violation(
                    rule_id="ODOO19-SEC-001",
                    severity="ERROR",
                    path=model_path,
                    line=lineno,
                    message=f"Model {model_name!r} has no security/ir.model.access.csv file.",
                )
            )
        return violations

    declared_models: set[str] = set()
    with acl_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "model_id:id" not in reader.fieldnames:
            violations.append(
                Violation(
                    rule_id="ODOO19-SEC-001",
                    severity="ERROR",
                    path=acl_rel,
                    line=1,
                    message="security/ir.model.access.csv must include 'model_id:id' header.",
                )
            )
            return violations

        for row_num, row in enumerate(reader, start=2):
            model_id = (row.get("model_id:id") or "").strip()
            group_id = (row.get("group_id:id") or "").strip()
            if model_id:
                declared_models.add(model_id)
                violations.extend(
                    _validate_cross_module_ref(
                        model_id,
                        addon_name=addon_dir.name,
                        rel_path=acl_rel,
                        lineno=row_num,
                        combined_index=combined_index,
                        trans_deps=trans_deps,
                    )
                )
            if group_id:
                violations.extend(
                    _validate_cross_module_ref(
                        group_id,
                        addon_name=addon_dir.name,
                        rel_path=acl_rel,
                        lineno=row_num,
                        combined_index=combined_index,
                        trans_deps=trans_deps,
                    )
                )
            grants_perm = any(
                (row.get(col) or "").strip() == "1"
                for col in ("perm_read", "perm_write", "perm_create", "perm_unlink")
            )
            if grants_perm and not group_id:
                violations.append(
                    Violation(
                        rule_id="ODOO19-SEC-005",
                        severity="ERROR",
                        path=acl_rel,
                        line=row_num,
                        message=(
                            "Access rule granting permissions must specify a non-empty 'group_id:id' "
                            "(groupless ACLs are forbidden in this Odoo version)."
                        ),
                    )
                )

    for model_name, model_path, lineno in acl_models:
        expected_xml_id = f"model_{model_name.replace('.', '_')}"
        if expected_xml_id not in declared_models and not any(
            m.endswith(f".{expected_xml_id}") for m in declared_models
        ):
            violations.append(
                Violation(
                    rule_id="ODOO19-SEC-001",
                    severity="ERROR",
                    path=model_path,
                    line=lineno,
                    message=(
                        f"Model {model_name!r} is missing an ACL row for "
                        f"{expected_xml_id!r} in security/ir.model.access.csv."
                    ),
                )
            )
    return violations


def _check_xml_element_rules(
    elem: etree._Element,
    *,
    rel_path: str,
    xml_prof: dict[str, object],
    is_static_owl: bool,
    is_static_or_test: bool,
) -> list[Violation]:
    """Validate Odoo version XML, view, QWeb, and OWL template rules on a single element."""
    violations: list[Violation] = []
    lineno = elem.sourceline or 1
    if elem.tag == "tree" and xml_prof.get("forbid_tree_tag", True):
        violations.append(
            Violation(
                rule_id="ODOO19-XML-002",
                severity="ERROR",
                path=rel_path,
                line=lineno,
                message="'<tree>' view tag was removed in Odoo 18+; use '<list>'.",
            )
        )
    if xml_prof.get("forbid_attrs_states", True) and (
        "attrs" in elem.attrib or "states" in elem.attrib
    ):
        bad_attr = "attrs" if "attrs" in elem.attrib else "states"
        violations.append(
            Violation(
                rule_id="ODOO19-XML-003",
                severity="ERROR",
                path=rel_path,
                line=lineno,
                message=(
                    f"Deprecated '{bad_attr}=' attribute is removed in Odoo 17+; "
                    "use direct Python expressions on invisible/readonly/required."
                ),
            )
        )
    if "t-raw" in elem.attrib and xml_prof.get("forbid_t_raw", True):
        violations.append(
            Violation(
                rule_id="ODOO19-XML-004",
                severity="ERROR",
                path=rel_path,
                line=lineno,
                message="'t-raw' is removed/unsafe (XSS); use 't-out'.",
            )
        )
    if "t-esc" in elem.attrib and xml_prof.get("forbid_t_esc", True):
        violations.append(
            Violation(
                rule_id="ODOO19-XML-011",
                severity="ERROR",
                path=rel_path,
                line=lineno,
                message="'t-esc' is deprecated; use 't-out'.",
            )
        )
    if (
        is_static_owl
        and xml_prof.get("require_t_key_in_owl_foreach", True)
        and "t-foreach" in elem.attrib
        and "t-key" not in elem.attrib
    ):
        violations.append(
            Violation(
                rule_id="ODOO19-OWL-001",
                severity="ERROR",
                path=rel_path,
                line=lineno,
                message="OWL 't-foreach' element must declare a unique 't-key' attribute.",
            )
        )
    if not is_static_or_test and elem.tag == "field":
        fname = elem.attrib.get("name")
        if fname == "view_mode" and xml_prof.get("forbid_tree_in_view_mode", True):
            modes = [tok.strip() for tok in (elem.text or "").split(",") if tok.strip()]
            if "tree" in modes:
                violations.append(
                    Violation(
                        rule_id="ODOO19-XML-008",
                        severity="ERROR",
                        path=rel_path,
                        line=lineno,
                        message=(
                            "'tree' inside <field name='view_mode'> was removed in "
                            "Odoo 18+; use 'list'."
                        ),
                    )
                )
        elif fname == "groups_id" and xml_prof.get("forbid_xml_groups_id", True):
            violations.append(
                Violation(
                    rule_id="ODOO19-XML-010",
                    severity="ERROR",
                    path=rel_path,
                    line=lineno,
                    message="XML field 'groups_id' was renamed to 'group_ids' in Odoo 19+.",
                )
            )
        elif fname == "numbercall" and xml_prof.get("forbid_cron_numbercall", True):
            parent = elem.getparent()
            if (
                parent is not None
                and parent.tag == "record"
                and parent.attrib.get("model") == "ir.cron"
            ):
                violations.append(
                    Violation(
                        rule_id="ODOO19-XML-009",
                        severity="ERROR",
                        path=rel_path,
                        line=lineno,
                        message="'numbercall' field on ir.cron was removed in Odoo 18+.",
                    )
                )
    return violations


def _check_xml_file(
    xml_file: Path,
    *,
    addon_dir: Path,
    base: Path,
    combined_index: dict[str, dict[str, list[str]]] | None = None,
    trans_deps: set[str] | None = None,
    edition: str = "community",
    enterprise_only: set[str] | None = None,
    profile: dict[str, object] | None = None,
) -> tuple[list[Violation], set[str]]:
    """Validate XML well-formedness, versioned XML rules, cross-module refs, and ir.rule MC."""
    violations: list[Violation] = []
    mc_rule_models: set[str] = set()
    rel_path = _rel_posix(xml_file, base)
    rel_parts = xml_file.relative_to(addon_dir).parts
    is_static_or_test = "static" in rel_parts or "tests" in rel_parts
    is_static_owl = "static" in rel_parts and "src" in rel_parts and "tests" not in rel_parts
    xml_prof = dict((profile or {}).get("xml") or {})

    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        tree = etree.parse(str(xml_file), parser=parser)
    except etree.XMLSyntaxError as exc:
        violations.append(
            Violation(
                rule_id="ODOO19-XML-001",
                severity="ERROR",
                path=rel_path,
                line=exc.lineno or 1,
                message=f"XML syntax error: {exc}",
            )
        )
        return violations, mc_rule_models

    root = tree.getroot()
    if root.tag == "openerp" and xml_prof.get("forbid_openerp_tag", True):
        violations.append(
            Violation(
                rule_id="ODOO19-XML-005",
                severity="ERROR",
                path=rel_path,
                line=root.sourceline or 1,
                message="Deprecated '<openerp>' root tag; use '<odoo>'.",
            )
        )

    for elem in root.iter():
        if not isinstance(elem.tag, str):
            continue
        lineno = elem.sourceline or 1
        violations.extend(
            _check_xml_element_rules(
                elem,
                rel_path=rel_path,
                xml_prof=xml_prof,
                is_static_owl=is_static_owl,
                is_static_or_test=is_static_or_test,
            )
        )

        if not is_static_or_test:
            for attr_name in ("ref", "parent", "action"):
                val = (elem.attrib.get(attr_name) or "").strip()
                if val and QUALIFIED_XML_ID_RE.match(val):
                    violations.extend(
                        _validate_cross_module_ref(
                            val,
                            addon_name=addon_dir.name,
                            rel_path=rel_path,
                            lineno=lineno,
                            combined_index=combined_index,
                            trans_deps=trans_deps,
                            edition=edition,
                            enterprise_only=enterprise_only,
                        )
                    )
            if elem.tag == "record":
                rec_id = (elem.attrib.get("id") or "").strip()
                if rec_id and QUALIFIED_XML_ID_RE.match(rec_id):
                    violations.extend(
                        _validate_cross_module_ref(
                            rec_id,
                            addon_name=addon_dir.name,
                            rel_path=rel_path,
                            lineno=lineno,
                            combined_index=combined_index,
                            trans_deps=trans_deps,
                            edition=edition,
                            enterprise_only=enterprise_only,
                        )
                    )
                if elem.attrib.get("model") == "ir.rule":
                    mc_model = _extract_mc_rule_model(elem)
                    if mc_model:
                        mc_rule_models.add(mc_model)
            groups_attr = (elem.attrib.get("groups") or "").strip()
            if groups_attr:
                for token in groups_attr.split(","):
                    cleaned = token.strip().lstrip("!")
                    if QUALIFIED_XML_ID_RE.match(cleaned):
                        violations.extend(
                            _validate_cross_module_ref(
                                cleaned,
                                addon_name=addon_dir.name,
                                rel_path=rel_path,
                                lineno=lineno,
                                combined_index=combined_index,
                                trans_deps=trans_deps,
                                edition=edition,
                                enterprise_only=enterprise_only,
                            )
                        )
            eval_attr = elem.attrib.get("eval") or ""
            if eval_attr:
                for match in EVAL_REF_RE.finditer(eval_attr):
                    violations.extend(
                        _validate_cross_module_ref(
                            match.group(1),
                            addon_name=addon_dir.name,
                            rel_path=rel_path,
                            lineno=lineno,
                            combined_index=combined_index,
                            trans_deps=trans_deps,
                            edition=edition,
                            enterprise_only=enterprise_only,
                        )
                    )

    return violations, mc_rule_models


def _extract_mc_rule_model(record_elem: etree._Element) -> str | None:
    """Return local model XML ID (e.g. 'model_foo_bar') if an ir.rule <record> filters on company_ids."""
    model_ref: str | None = None
    has_company_ids = False
    for field_elem in record_elem.findall("field"):
        fname = field_elem.attrib.get("name")
        if fname == "model_id":
            model_ref = (field_elem.attrib.get("ref") or "").strip()
        elif fname == "domain_force":
            domain_txt = (field_elem.text or "") + " " + (field_elem.attrib.get("eval") or "")
            if "company_ids" in domain_txt:
                has_company_ids = True
    if not (model_ref and has_company_ids):
        return None
    local_ref = model_ref.split(".", 1)[-1]
    return local_ref if local_ref.startswith("model_") else None


def _check_migrations(
    addon_dir: Path,
    base: Path,
    *,
    profile: dict[str, object] | None = None,
) -> list[Violation]:
    """Validate OCA/Odoo migration folder versions and migrate(cr, version) scripts."""
    mig_dir = addon_dir / "migrations"
    if not mig_dir.is_dir():
        return []

    manifest_prof = dict((profile or {}).get("manifest") or {})
    ver_regex_str = str(manifest_prof.get("version_regex") or "")
    ver_re = re.compile(ver_regex_str) if ver_regex_str else DEFAULT_MANIFEST_VERSION_RE
    ver_prefix = str(manifest_prof.get("version_prefix") or "19.0.")
    odoo_ver = str((profile or {}).get("odoo_version") or "19.0")

    violations: list[Violation] = []
    for sub in sorted(mig_dir.iterdir()):
        if not sub.is_dir() or sub.name == "__pycache__":
            continue
        sub_rel = _rel_posix(sub, base)
        if not ver_re.match(sub.name):
            violations.append(
                Violation(
                    rule_id="ODOO19-MIG-001",
                    severity="ERROR",
                    path=sub_rel,
                    line=1,
                    message=(
                        f"Migration folder {sub.name!r} must match Odoo {odoo_ver} version "
                        f"format '{ver_prefix}x.y.z'."
                    ),
                )
            )
            continue

        for py_file in sorted(sub.glob("*.py")):
            if py_file.name == "__init__.py":
                continue
            py_rel = _rel_posix(py_file, base)
            if not MIGRATION_FILE_RE.match(py_file.name):
                violations.append(
                    Violation(
                        rule_id="ODOO19-MIG-001",
                        severity="ERROR",
                        path=py_rel,
                        line=1,
                        message=(
                            f"Migration script {py_file.name!r} must match "
                            "'^(pre|post|end)-.*\\.py$'."
                        ),
                    )
                )
                continue
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            except SyntaxError as exc:
                violations.append(
                    Violation(
                        rule_id="ODOO19-MIG-001",
                        severity="ERROR",
                        path=py_rel,
                        line=exc.lineno or 1,
                        message=f"Syntax error in migration script: {exc.msg}",
                    )
                )
                continue
            has_migrate_fn = any(
                isinstance(stmt, ast.FunctionDef)
                and stmt.name == "migrate"
                and len(stmt.args.args) >= 2
                for stmt in tree.body
            )
            if not has_migrate_fn:
                violations.append(
                    Violation(
                        rule_id="ODOO19-MIG-001",
                        severity="ERROR",
                        path=py_rel,
                        line=1,
                        message="Migration script must define top-level 'def migrate(cr, version):'.",
                    )
                )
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


if __name__ == "__main__":
    raise SystemExit(main())
