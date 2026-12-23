"""Manifest, asset bundle, dependency, layout, and test-suite structural checks."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from lxml import etree

from harness.checks.check_types import Violation, _rel_posix
from harness.checks.structural_pkg.constants import (
    ALLOWED_LICENSES,
    DEFAULT_MANIFEST_VERSION_RE,
    DEPRECATED_MANIFEST_KEYS,
    TEST_FILE_RE,
)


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
    except (SyntaxError, ValueError, TypeError, OSError) as exc:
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
    except (etree.ParseError, OSError, UnicodeDecodeError, ValueError):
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
