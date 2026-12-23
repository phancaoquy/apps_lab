"""Deterministic OCA naming convention checks (OCA-NAME-001..005)."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable
from pathlib import Path

from lxml import etree

from harness.checks.check_types import (
    Violation,
    _rel_posix,
    discover_addon_dirs,
)
from harness.checks.structural_pkg.constants import ALL_MODEL_BASES
from harness.checks.structural_pkg.python_model import _extract_name_and_inherits

ADDON_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
MODEL_PY_DIRS = {"models", "wizard", "wizards", "report", "reports"}
VIEW_XML_SUFFIXES = (
    "_views.xml",
    "_view.xml",
    "_menus.xml",
    "_menu.xml",
    "_templates.xml",
    "_template.xml",
    "_wizard.xml",
    "_report.xml",
)
REPORT_XML_SUFFIXES = ("_reports.xml", "_report.xml", "_templates.xml", "_template.xml")
COMPUTE_ATTR_RULES = (
    ("compute", "_compute_", "computed field callback"),
    ("inverse", "_inverse_", "inverse field callback"),
    ("search", "_search_", "search field callback"),
)
DECORATOR_PREFIX_RULES = (
    ("depends", "_compute_"),
    ("constrains", "_check_"),
    ("onchange", "_onchange_"),
)


def _is_model_class(class_node: ast.ClassDef) -> bool:
    for base in class_node.bases:
        attr = base.attr if isinstance(base, ast.Attribute) else getattr(base, "id", "")
        if attr in ALL_MODEL_BASES:
            return True
    return False


def _decorator_names(func_node: ast.FunctionDef) -> set[str]:
    names: set[str] = set()
    for dec in func_node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Attribute):
            names.add(target.attr)
        elif isinstance(target, ast.Name):
            names.add(target.id)
    return names


def _check_model_file_name(
    tree: ast.AST,
    py_file: Path,
    addon_name: str,
    rel: str,
) -> list[Violation]:
    new_models: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef) or not _is_model_class(node):
            continue
        name_val, inherit_vals = _extract_name_and_inherits(node)
        if name_val and name_val not in inherit_vals:
            new_models.append((node.lineno, name_val))
    if len(new_models) != 1:
        return []
    lineno, model_name = new_models[0]
    expected_stem = model_name.replace(".", "_")
    if py_file.stem in {expected_stem, addon_name}:
        return []
    return [
        Violation(
            rule_id="OCA-NAME-002",
            severity="ERROR",
            path=rel,
            line=lineno,
            message=(
                f"Model file '{py_file.name}' defines '{model_name}'; "
                f"rename to '{expected_stem}.py' (or '{addon_name}.py') per OCA."
            ),
        )
    ]


def _check_field_callbacks(
    stmt: ast.Assign,
    rel: str,
) -> list[Violation]:
    call = stmt.value
    if not isinstance(call, ast.Call):
        return []
    violations: list[Violation] = []
    for kw in call.keywords:
        for attr_key, prefix, label in COMPUTE_ATTR_RULES:
            if kw.arg != attr_key:
                continue
            if not isinstance(kw.value, ast.Constant):
                continue
            val = kw.value.value
            if isinstance(val, str) and not val.startswith(prefix):
                violations.append(
                    Violation(
                        rule_id="OCA-NAME-004",
                        severity="ERROR",
                        path=rel,
                        line=stmt.lineno,
                        message=(
                            f"{label} {val!r} must start with '{prefix}' per OCA."
                        ),
                    )
                )
    return violations


def _check_method_prefixes(stmt: ast.FunctionDef, rel: str) -> list[Violation]:
    decs = _decorator_names(stmt)
    violations: list[Violation] = []
    for dec_name, prefix in DECORATOR_PREFIX_RULES:
        if dec_name in decs and not stmt.name.startswith(prefix):
            violations.append(
                Violation(
                    rule_id="OCA-NAME-004",
                    severity="ERROR",
                    path=rel,
                    line=stmt.lineno,
                    message=(
                        f"Method '{stmt.name}' decorated with @api.{dec_name} "
                        f"must start with '{prefix}'."
                    ),
                )
            )
    return violations


def _check_python_file_naming(
    py_file: Path,
    addon_name: str,
    root: Path,
) -> list[Violation]:
    try:
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
    except (OSError, SyntaxError):
        return []
    rel = _rel_posix(py_file, root)
    violations: list[Violation] = []
    if py_file.parent.name in MODEL_PY_DIRS:
        violations.extend(_check_model_file_name(tree, py_file, addon_name, rel))
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef) or not _is_model_class(node):
            continue
        for stmt in node.body:
            if isinstance(stmt, ast.Assign):
                violations.extend(_check_field_callbacks(stmt, rel))
            elif isinstance(stmt, ast.FunctionDef):
                violations.extend(_check_method_prefixes(stmt, rel))
    return violations


def _check_python_naming(addon_dir: Path, root: Path) -> list[Violation]:
    violations: list[Violation] = []
    for py_file in sorted(addon_dir.rglob("*.py")):
        if py_file.name in {"__init__.py", "__manifest__.py"}:
            continue
        if any(p in py_file.parts for p in ("tests", "migrations", "static")):
            continue
        violations.extend(
            _check_python_file_naming(py_file, addon_dir.name, root)
        )
    return violations


def _check_xml_file_suffix(xml_file: Path, rel: str) -> list[Violation]:
    parent_name = xml_file.parent.name
    if parent_name == "views" and not xml_file.name.endswith(VIEW_XML_SUFFIXES):
        return [
            Violation(
                rule_id="OCA-NAME-003",
                severity="ERROR",
                path=rel,
                line=1,
                message=(
                    f"View XML '{xml_file.name}' must end with one of "
                    f"{', '.join(VIEW_XML_SUFFIXES)}."
                ),
            )
        ]
    if parent_name in {"report", "reports"} and not xml_file.name.endswith(
        REPORT_XML_SUFFIXES
    ):
        return [
            Violation(
                rule_id="OCA-NAME-003",
                severity="ERROR",
                path=rel,
                line=1,
                message=(
                    f"Report XML '{xml_file.name}' must end with one of "
                    f"{', '.join(REPORT_XML_SUFFIXES)}."
                ),
            )
        ]
    return []


def _expected_xml_id_token(model_attr: str) -> str | None:
    if model_attr == "ir.ui.view":
        return "view"
    if model_attr.startswith("ir.actions."):
        return "action"
    if model_attr == "ir.ui.menu":
        return "menu"
    if model_attr == "ir.rule":
        return "rule"
    return None


def _check_xml_naming(addon_dir: Path, root: Path) -> list[Violation]:
    violations: list[Violation] = []
    for xml_file in sorted(addon_dir.rglob("*.xml")):
        if "static" in xml_file.parts:
            continue
        rel = _rel_posix(xml_file, root)
        violations.extend(_check_xml_file_suffix(xml_file, rel))
        try:
            tree = etree.parse(str(xml_file))
        except (OSError, etree.XMLSyntaxError):
            continue
        for rec in tree.getroot().xpath(".//record[@id and @model]"):
            token = _expected_xml_id_token(rec.get("model", ""))
            rec_id = rec.get("id", "")
            short_id = rec_id.split(".", 1)[-1].lower()
            if token and token not in short_id:
                violations.append(
                    Violation(
                        rule_id="OCA-NAME-005",
                        severity="ERROR",
                        path=rel,
                        line=rec.sourceline or 1,
                        message=(
                            f"Record id {rec_id!r} for model '{rec.get('model')}' "
                            f"must include '{token}' per OCA naming conventions."
                        ),
                    )
                )
        for menu in tree.getroot().xpath(".//menuitem[@id]"):
            menu_id = menu.get("id", "")
            if "menu" not in menu_id.split(".", 1)[-1].lower():
                violations.append(
                    Violation(
                        rule_id="OCA-NAME-005",
                        severity="ERROR",
                        path=rel,
                        line=menu.sourceline or 1,
                        message=(
                            f"Menuitem id {menu_id!r} must include 'menu' "
                            "per OCA naming conventions."
                        ),
                    )
                )
    return violations


def check_naming_conventions(
    targets: Iterable[Path],
    repo_root: Path | None = None,
) -> list[Violation]:
    """Run OCA-NAME-001..005 across target addon directories or files."""
    base = (repo_root or Path.cwd()).resolve()
    addon_dirs = discover_addon_dirs(targets, repo_root=base)
    violations: list[Violation] = []
    for addon_dir in addon_dirs:
        if not ADDON_NAME_RE.match(addon_dir.name):
            violations.append(
                Violation(
                    rule_id="OCA-NAME-001",
                    severity="ERROR",
                    path=_rel_posix(addon_dir, base),
                    line=1,
                    message=(
                        f"Addon folder {addon_dir.name!r} must match ^[a-z][a-z0-9_]*$."
                    ),
                )
            )
        violations.extend(_check_python_naming(addon_dir, base))
        violations.extend(_check_xml_naming(addon_dir, base))
    return violations
