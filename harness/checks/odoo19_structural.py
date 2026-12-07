"""Deterministic AST, XML, CSV, and OCA module layout checks for Odoo 19.0."""

from __future__ import annotations

import ast
import csv
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

from lxml import etree

ALLOWED_LICENSES = {"LGPL-3", "AGPL-3"}
DEPRECATED_MANIFEST_KEYS = {"description", "active"}
MANIFEST_VERSION_RE = re.compile(r"^19\.0\.\d+\.\d+\.\d+$")
ADDON_SEARCH_ROOTS = ("02_modules/apps", "02_modules/custom")
TEST_FILE_RE = re.compile(r"^(test_[a-z0-9_]+)\.py$")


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


def discover_addon_dirs(targets: Iterable[Path], repo_root: Path | None = None) -> list[Path]:
    """Discover Odoo addon directories (containing __manifest__.py) from target paths."""
    root = repo_root or Path.cwd()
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
    return sorted(addons.keys())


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
    """Run all Odoo 19 / OCA structural checks across discovered addons."""
    root = (repo_root or Path.cwd()).resolve()
    addon_dirs = discover_addon_dirs(targets, repo_root=root)
    violations: list[Violation] = []
    for addon_dir in addon_dirs:
        violations.extend(check_single_addon(addon_dir, repo_root=root))
    return violations


def check_single_addon(addon_dir: Path, repo_root: Path | None = None) -> list[Violation]:
    """Run all deterministic checks on a single Odoo 19 addon directory."""
    base = (repo_root or addon_dir.parent).resolve()
    violations: list[Violation] = []

    manifest, manifest_violations = _check_manifest_and_layout(addon_dir, base)
    violations.extend(manifest_violations)

    model_names: list[tuple[str, str, int]] = []
    for py_file in sorted(addon_dir.rglob("*.py")):
        if py_file.name == "__manifest__.py":
            continue
        py_violations, found_models = _check_python_file(py_file, addon_dir, base)
        violations.extend(py_violations)
        model_names.extend(found_models)

    violations.extend(_check_security_acl(addon_dir, base, manifest, model_names))

    for xml_file in sorted(addon_dir.rglob("*.xml")):
        violations.extend(_check_xml_file(xml_file, base))

    return violations


def _check_manifest_and_layout(
    addon_dir: Path,
    base: Path,
) -> tuple[dict[str, object] | None, list[Violation]]:
    """Validate OCA module layout, README.rst, tests/, and __manifest__.py."""
    violations: list[Violation] = []
    manifest_path = addon_dir / "__manifest__.py"
    manifest_rel = _rel_posix(manifest_path, base)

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

    version = str(manifest_data.get("version", ""))
    if not MANIFEST_VERSION_RE.match(version):
        violations.append(
            Violation(
                rule_id="OCA-MANIFEST-001",
                severity="ERROR",
                path=manifest_rel,
                line=1,
                message=(
                    f"Manifest 'version' must match 19.0.x.y.z (got {version!r})."
                ),
            )
        )

    license_name = str(manifest_data.get("license", ""))
    if license_name not in ALLOWED_LICENSES:
        violations.append(
            Violation(
                rule_id="OCA-MANIFEST-001",
                severity="ERROR",
                path=manifest_rel,
                line=1,
                message=(
                    f"Manifest 'license' must be one of {sorted(ALLOWED_LICENSES)} "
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

    return manifest_data, violations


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


def _check_python_file(
    py_file: Path,
    addon_dir: Path,
    base: Path,
) -> tuple[list[Violation], list[tuple[str, str, int]]]:
    """Run AST checks for Odoo 19 anti-patterns and collect new concrete models."""
    violations: list[Violation] = []
    concrete_models: list[tuple[str, str, int]] = []
    rel_in_addon = py_file.relative_to(addon_dir).as_posix()
    rel_path = _rel_posix(py_file, base)
    is_test_file = rel_in_addon.startswith("tests/")
    is_runtime_code = rel_in_addon.startswith(("models/", "wizard/", "wizards/", "controllers/"))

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
        return violations, concrete_models

    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            model_name = _extract_new_concrete_model(node)
            if model_name:
                concrete_models.append((model_name, rel_path, node.lineno))
            violations.extend(_check_class_body(node, rel_path))

        elif isinstance(node, ast.Attribute):
            if node.attr == "_cr":
                violations.append(
                    Violation(
                        rule_id="ODOO19-PY-004",
                        severity="ERROR",
                        path=rel_path,
                        line=node.lineno,
                        message="Direct '_cr' access is forbidden in Odoo 19; use 'self.env.cr'.",
                    )
                )
            elif node.attr == "groups_id":
                violations.append(
                    Violation(
                        rule_id="ODOO19-PY-002",
                        severity="ERROR",
                        path=rel_path,
                        line=node.lineno,
                        message="'groups_id' was renamed to 'group_ids' in Odoo 19.",
                    )
                )

        elif isinstance(node, ast.Constant) and node.value == "groups_id":
            violations.append(
                Violation(
                    rule_id="ODOO19-PY-002",
                    severity="ERROR",
                    path=rel_path,
                    line=node.lineno,
                    message="'groups_id' was renamed to 'group_ids' in Odoo 19.",
                )
            )

        elif isinstance(node, ast.Call):
            violations.extend(
                _check_call_node(
                    node,
                    lines=lines,
                    rel_path=rel_path,
                    is_test_file=is_test_file,
                    is_runtime_code=is_runtime_code,
                )
            )

    return violations, concrete_models


def _extract_new_concrete_model(class_node: ast.ClassDef) -> str | None:
    """Return _name if class defines a new concrete models.Model (not Transient/Abstract/extension)."""
    is_concrete_model = any(
        (isinstance(b, ast.Attribute) and b.attr == "Model")
        or (isinstance(b, ast.Name) and b.id == "Model")
        for b in class_node.bases
    )
    if not is_concrete_model:
        return None

    name_val: str | None = None
    inherit_vals: set[str] = set()
    for stmt in class_node.body:
        if not isinstance(stmt, ast.Assign):
            continue
        for target in stmt.targets:
            if not isinstance(target, ast.Name):
                continue
            if target.id == "_name" and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                name_val = stmt.value.value
            elif target.id == "_inherit":
                if isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                    inherit_vals.add(stmt.value.value)
                elif isinstance(stmt.value, (ast.List, ast.Tuple)):
                    for elt in stmt.value.elts:
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                            inherit_vals.add(elt.value)

    if not name_val:
        return None
    if name_val in inherit_vals:
        return None
    return name_val


def _check_class_body(class_node: ast.ClassDef, rel_path: str) -> list[Violation]:
    """Check Odoo model class attributes and deprecated methods."""
    violations: list[Violation] = []
    for stmt in class_node.body:
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name) and target.id == "_sql_constraints":
                    violations.append(
                        Violation(
                            rule_id="ODOO19-PY-001",
                            severity="ERROR",
                            path=rel_path,
                            line=stmt.lineno,
                            message=(
                                "'_sql_constraints' is deprecated in Odoo 19; "
                                "use 'models.Constraint(...)'."
                            ),
                        )
                    )
        elif isinstance(stmt, ast.FunctionDef) and stmt.name == "name_get":
            violations.append(
                Violation(
                    rule_id="ODOO19-PY-003",
                    severity="ERROR",
                    path=rel_path,
                    line=stmt.lineno,
                    message=(
                        "'name_get()' was removed in Odoo 19; "
                        "override '_compute_display_name()' instead."
                    ),
                )
            )
    return violations


def _check_call_node(
    node: ast.Call,
    *,
    lines: list[str],
    rel_path: str,
    is_test_file: bool,
    is_runtime_code: bool,
) -> list[Violation]:
    """Check dangerous or deprecated calls (sudo, execute SQL, commit)."""
    violations: list[Violation] = []
    if not isinstance(node.func, ast.Attribute):
        return violations

    attr = node.func.attr
    if attr == "sudo" and is_runtime_code and not is_test_file:
        if not _has_sudo_justification(lines, node.lineno):
            violations.append(
                Violation(
                    rule_id="ODOO19-SEC-002",
                    severity="ERROR",
                    path=rel_path,
                    line=node.lineno,
                    message=(
                        "'.sudo()' requires an explicit '# sudo: <reason>' comment "
                        "on the same or preceding line."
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

    return violations


def _has_sudo_justification(lines: list[str], lineno: int) -> bool:
    """Return True if line or previous line carries '# sudo:' justification."""
    for idx in (lineno - 1, lineno - 2):
        if 0 <= idx < len(lines) and re.search(r"#\s*sudo\s*:", lines[idx], re.IGNORECASE):
            return True
    return False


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


def _check_security_acl(
    addon_dir: Path,
    base: Path,
    manifest: dict[str, object] | None,
    concrete_models: list[tuple[str, str, int]],
) -> list[Violation]:
    """Verify every new concrete model has an entry in security/ir.model.access.csv."""
    if not concrete_models:
        return []

    violations: list[Violation] = []
    acl_path = addon_dir / "security" / "ir.model.access.csv"
    acl_rel = _rel_posix(acl_path, base)

    if manifest is not None:
        data_files = manifest.get("data") or []
        if isinstance(data_files, list) and "security/ir.model.access.csv" not in data_files:
            violations.append(
                Violation(
                    rule_id="ODOO19-SEC-001",
                    severity="ERROR",
                    path=_rel_posix(addon_dir / "__manifest__.py", base),
                    line=1,
                    message=(
                        "Module defines concrete models so 'security/ir.model.access.csv' "
                        "must be listed in manifest 'data'."
                    ),
                )
            )

    if not acl_path.is_file():
        for model_name, model_path, lineno in concrete_models:
            violations.append(
                Violation(
                    rule_id="ODOO19-SEC-001",
                    severity="ERROR",
                    path=model_path,
                    line=lineno,
                    message=(
                        f"Model {model_name!r} has no security/ir.model.access.csv file."
                    ),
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
        for row in reader:
            model_id = (row.get("model_id:id") or "").strip()
            if model_id:
                declared_models.add(model_id)

    for model_name, model_path, lineno in concrete_models:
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


def _check_xml_file(xml_file: Path, base: Path) -> list[Violation]:
    """Validate XML well-formedness and Odoo 19 XML view/QWeb standards."""
    violations: list[Violation] = []
    rel_path = _rel_posix(xml_file, base)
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
        return violations

    root = tree.getroot()
    if root.tag == "openerp":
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
        if elem.tag == "tree":
            violations.append(
                Violation(
                    rule_id="ODOO19-XML-002",
                    severity="ERROR",
                    path=rel_path,
                    line=lineno,
                    message="'<tree>' view tag was removed in Odoo 18/19; use '<list>'.",
                )
            )
        if "attrs" in elem.attrib or "states" in elem.attrib:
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
        if "t-raw" in elem.attrib:
            violations.append(
                Violation(
                    rule_id="ODOO19-XML-004",
                    severity="ERROR",
                    path=rel_path,
                    line=lineno,
                    message="'t-raw' is removed/unsafe (XSS); use 't-out'.",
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
