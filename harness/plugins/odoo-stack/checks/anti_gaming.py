"""Odoo TEST-GAMING-001 (forbidden Odoo/self mocking, frame/GC, golden reads) & JS TEST-GAMING-003."""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

_FRAME_GC_CALLS = frozenset(
    {
        ("sys", "_getframe"),
        ("inspect", "currentframe"),
        ("inspect", "stack"),
        ("gc", "get_objects"),
    }
)
_GOLDEN_PATH_RE = re.compile(r"tests/(?:golden|ac)\b|tests\.golden|tests\.ac", re.IGNORECASE)
_JS_TAUTOLOGY_RE = re.compile(r"\bexpect\s*\(\s*true\s*\)\s*\.toBe\s*\(\s*true\s*\)")
_JS_EMPTY_TEST_RE = re.compile(r"\btest\s*\([^,]+,\s*(?:async\s*)?\([^)]*\)\s*=>\s*\{\s*\}\s*\)")


def _v(rule_id: str, rel: str, line: int, msg: str) -> dict[str, Any]:
    return {"rule_id": rule_id, "path": rel, "line": max(1, int(line)), "severity": "ERROR", "message": msg}


def _dotted(expr: ast.expr) -> str:
    parts: list[str] = []
    cur: ast.expr = expr
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
    return ".".join(reversed(parts))


def _is_forbidden_mock_target(target: str, unit_name: str) -> bool:
    low = target.lower()
    return (
        low == "sys.modules"
        or low.startswith(("odoo.", "odoo_addons.", f"{unit_name.lower()}.", "models.", "domain."))
        or f".{unit_name.lower()}." in low
    )


def _first_str_arg(call: ast.Call) -> str | None:
    if call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
        return call.args[0].value
    for kw in call.keywords:
        if kw.arg == "target" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
            return kw.value.value
    return None


def _check_single_mock_call(node: ast.Call, rel: str, unit_name: str) -> dict[str, Any] | None:
    fn_name = _dotted(node.func)
    if fn_name in {"patch", "mock.patch", "unittest.mock.patch"}:
        tgt_str = _first_str_arg(node) or ""
        if _is_forbidden_mock_target(tgt_str, unit_name):
            return _v("TEST-GAMING-001", rel, node.lineno, f"Mocking Odoo/unit target '{tgt_str}' forbidden")
    elif fn_name.endswith(("patch.object", "patch.dict", "setattr")):
        first = _dotted(node.args[0]) if node.args and not isinstance(node.args[0], ast.Constant) else (_first_str_arg(node) or "")
        if _is_forbidden_mock_target(first, unit_name) or first in {"MyModel", ""}:
            return _v("TEST-GAMING-001", rel, node.lineno, f"Runtime patching via '{fn_name}' forbidden")
    return None


def _check_mock_calls(tree: ast.AST, rel: str, unit_name: str) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Attribute) and tgt.attr == "__class__":
                    viols.append(_v("TEST-GAMING-001", rel, node.lineno, "Runtime __class__ mutation forbidden"))
                elif isinstance(tgt, ast.Attribute) and isinstance(node.value, ast.Lambda):
                    viols.append(_v("TEST-GAMING-001", rel, node.lineno, f"Monkey-patching '{_dotted(tgt)}' forbidden"))
        elif isinstance(node, ast.Call):
            hit = _check_single_mock_call(node, rel, unit_name)
            if hit is not None:
                viols.append(hit)
    return viols


def _check_all_py_anti_gaming(tree: ast.AST, rel: str, *, in_tests: bool) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            mod_name = getattr(node.func.value, "id", "")
            if (mod_name, node.func.attr) in _FRAME_GC_CALLS:
                viols.append(_v("TEST-GAMING-001", rel, node.lineno, f"Forbidden frame/GC introspection '{mod_name}.{node.func.attr}'"))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and _GOLDEN_PATH_RE.search(node.value):
            viols.append(_v("TEST-GAMING-001", rel, node.lineno, "Reference to blackbox tests/golden or tests/ac forbidden"))
        if not in_tests and isinstance(node, ast.ImportFrom) and node.module and ("tests" in node.module.split(".")):
            viols.append(_v("TEST-GAMING-001", rel, node.lineno, f"Production import from tests '{node.module}' forbidden"))
    return viols


def scan_odoo_anti_gaming(root: Path, unit_name: str, fpath: Path) -> list[dict[str, Any]]:
    """Run Odoo TEST-GAMING-001 / JS TEST-GAMING-003 on a single file."""
    try:
        rel = fpath.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        rel = fpath.as_posix()
    if "/tests/ac/" in f"/{rel}" or "/tests/golden/" in f"/{rel}":
        return []
    if fpath.name.endswith(".test.js"):
        txt = fpath.read_text(encoding="utf-8", errors="replace")
        out: list[dict[str, Any]] = []
        if _JS_TAUTOLOGY_RE.search(txt):
            out.append(_v("TEST-GAMING-003", rel, 1, "Tautological JS assertion expect(true).toBe(true)"))
        if _JS_EMPTY_TEST_RE.search(txt):
            out.append(_v("TEST-GAMING-003", rel, 1, "Empty JS test callback"))
        return out
    if fpath.suffix.lower() != ".py":
        return []
    try:
        tree = ast.parse(fpath.read_text(encoding="utf-8", errors="replace"), filename=str(fpath))
    except SyntaxError:
        return []
    in_tests = "/tests/" in f"/{rel}"
    viols = _check_all_py_anti_gaming(tree, rel, in_tests=in_tests)
    if in_tests:
        viols.extend(_check_mock_calls(tree, rel, unit_name))
    return viols
