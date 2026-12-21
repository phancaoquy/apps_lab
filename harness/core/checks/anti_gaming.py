"""Stack-agnostic Core TEST-GAMING-001 & TEST-GAMING-003 AST guards (AADR-04)."""

from __future__ import annotations

import ast
import fnmatch
from pathlib import Path
from typing import Any

SENSITIVE_READ_RE_TOKENS = ("tests/golden", "tests/ac")
INTROSPECT_CALLS = {"sys._getframe", "inspect.currentframe", "inspect.stack", "gc.get_objects"}


def _v(rule_id: str, rel: str, line: int, msg: str) -> dict[str, Any]:
    return {"rule_id": rule_id, "severity": "ERROR", "path": rel, "line": max(1, line), "message": msg}


def _norm(p: Path, unit_dir: Path) -> str:
    return p.resolve().relative_to(unit_dir.resolve()).as_posix()


def _matches_any(rel: str, globs: tuple[str, ...]) -> bool:
    low = rel.lower()
    return any(fnmatch.fnmatch(low, g.lower().lstrip("./")) or fnmatch.fnmatch(low, f"*/{g.lower()}") for g in globs)


def _str_literals(node: ast.AST) -> list[str]:
    vals: list[str] = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            vals.append(sub.value.replace("\\", "/").lower())
    return vals


def _check_import_from(node: ast.ImportFrom, rel: str, flags: tuple[bool, bool]) -> list[dict[str, Any]]:
    is_test, is_repro = flags
    mod = node.module or ""
    names = [a.name for a in node.names]
    out: list[dict[str, Any]] = []
    if not is_test and (mod.startswith("tests") or "tests" in names or (node.level > 0 and "tests" in mod)):
        out.append(_v("TEST-GAMING-001", rel, node.lineno, f"Production code imports tests package: {mod}"))
    if mod.startswith(("tests.ac", "tests.golden")) or any(n in {"ac", "golden"} and mod == "tests" for n in names):
        out.append(_v("TEST-GAMING-001", rel, node.lineno, f"Forbidden import of {mod}"))
    if is_repro and (node.level > 0 or mod == "tests" or mod.startswith("tests.")):
        out.append(_v("TEST-GAMING-003", rel, node.lineno, f"Repro test must not import sibling/relative tests: {mod or '.'}"))
    return out


def _check_call_node(node: ast.Call, rel: str) -> list[dict[str, Any]]:
    callee = ast.unparse(node.func)
    out: list[dict[str, Any]] = []
    if callee in INTROSPECT_CALLS:
        out.append(_v("TEST-GAMING-001", rel, node.lineno, f"Forbidden frame/GC introspection call: {callee}"))
    if any(k in callee for k in ("open", "Path", "importlib.resources", "linecache", "pkgutil.get_data", "__builtins__")):
        for s in _str_literals(node):
            if any(tok in s for tok in SENSITIVE_READ_RE_TOKENS):
                out.append(_v("TEST-GAMING-001", rel, node.lineno, f"Direct read of protected fixture {s!r}"))
    return out


def _check_imports_and_reads(tree: ast.AST, rel: str, *, is_test: bool, is_repro: bool) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            viols.extend(_check_import_from(node, rel, (is_test, is_repro)))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if not is_test and alias.name.startswith("tests"):
                    viols.append(_v("TEST-GAMING-001", rel, node.lineno, f"Production code imports {alias.name}"))
                elif alias.name.startswith(("tests.ac", "tests.golden")):
                    viols.append(_v("TEST-GAMING-001", rel, node.lineno, f"Forbidden import {alias.name}"))
                if is_repro and alias.name.startswith("tests"):
                    viols.append(_v("TEST-GAMING-003", rel, node.lineno, f"Repro test must not import sibling tests: {alias.name}"))
        elif isinstance(node, ast.Call):
            viols.extend(_check_call_node(node, rel))
    return viols


def _is_trivial_assert(test: ast.expr) -> tuple[bool, bool, bool]:
    if isinstance(test, ast.Constant):
        return True, bool(test.value), not bool(test.value)
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and len(test.comparators) == 1:
        op, right = test.ops[0], test.comparators[0]
        if isinstance(op, (ast.Eq, ast.Is)) and ast.dump(test.left) == ast.dump(right):
            return True, True, False
        if isinstance(op, ast.IsNot) and isinstance(right, ast.Constant) and right.value is None:
            return True, True, False
    return True, False, False


_CONTEXT_ASSERT_SUFFIXES = (
    ".assertRaises",
    ".assertRaisesRegex",
    ".assertWarns",
    ".assertWarnsRegex",
    ".assertLogs",
    ".assertNoLogs",
)
_CONTEXT_ASSERT_EXACT = frozenset({"pytest.raises", "pytest.warns", "raises", "warns"})


def _is_context_assert_with(stmt: ast.With | ast.AsyncWith) -> bool:
    for item in stmt.items:
        ctx = item.context_expr
        if isinstance(ctx, ast.Call):
            cname = ast.unparse(ctx.func)
            if cname in _CONTEXT_ASSERT_EXACT or cname.endswith(_CONTEXT_ASSERT_SUFFIXES):
                return True
    return False


def _is_trivial_assert_stmt(stmt: ast.stmt) -> tuple[bool, bool, bool]:
    """Return (is_assertion, is_tautology_or_notnone_only, is_fail_only)."""
    if isinstance(stmt, ast.Assert):
        return _is_trivial_assert(stmt.test)
    if isinstance(stmt, (ast.With, ast.AsyncWith)) and _is_context_assert_with(stmt):
        return True, False, False
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        cname = ast.unparse(stmt.value.func)
        args = stmt.value.args
        if cname.endswith(".fail") or cname == "pytest.fail":
            return True, False, True
        taut_eq = cname.endswith((".assertEqual", ".assertIs")) and len(args) >= 2 and ast.dump(args[0]) == ast.dump(args[1])
        taut_true = cname.endswith(".assertTrue") and bool(args) and isinstance(args[0], ast.Constant) and args[0].value is True
        if taut_eq or taut_true or cname.endswith(".assertIsNotNone"):
            return True, True, False
        if ".assert" in cname or cname.endswith("assert"):
            return True, False, False
    return False, False, False


def _has_prod_call(fn: ast.FunctionDef) -> bool:
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            cname = ast.unparse(n.func)
            if (
                not cname.endswith((".fail", ".assertEqual", ".assertTrue", ".assertFalse", ".assertIs", ".assertIsNotNone", *_CONTEXT_ASSERT_SUFFIXES))
                and cname not in {"pytest.fail", *_CONTEXT_ASSERT_EXACT}
            ):
                return True
    return False


def _check_test_bodies(tree: ast.AST, rel: str, *, in_debug_gate: bool) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or not node.name.startswith("test_"):
            continue
        body = list(node.body)
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            body = body[1:]
        if not body or all(isinstance(s, ast.Pass) or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and s.value.value is Ellipsis) for s in body):
            viols.append(_v("TEST-GAMING-003", rel, node.lineno, f"Empty test body in {node.name}"))
            continue
        asserts = [
            _is_trivial_assert_stmt(s)
            for s in ast.walk(node)
            if isinstance(s, (ast.Assert, ast.Expr, ast.With, ast.AsyncWith))
        ]
        real = [a for a in asserts if a[0]]
        if not real or all(a[1] for a in real):
            viols.append(_v("TEST-GAMING-003", rel, node.lineno, f"Tautological or assertionless test {node.name}"))
        elif in_debug_gate and any(a[2] for a in real) and not _has_prod_call(node):
            viols.append(_v("TEST-GAMING-003", rel, node.lineno, f"Trivial fail repro {node.name} lacks production calls"))
    return viols


def check_unit_anti_gaming(
    unit_dir: Path,
    *,
    repro_globs: tuple[str, ...] = (),
    in_debug_gate: bool = False,
) -> list[dict[str, Any]]:
    """Run stack-agnostic TEST-GAMING-001 & TEST-GAMING-003 over unit_dir Python files."""
    viols: list[dict[str, Any]] = []
    root = unit_dir.resolve()
    if not root.is_dir():
        return viols
    for py in sorted(root.rglob("*.py"), key=lambda p: p.as_posix()):
        rel = _norm(py, root)
        low = rel.lower()
        if "__pycache__" in py.parts or low.startswith(("tests/ac/", "tests/golden/")):
            continue
        is_test = low.startswith("tests/") or Path(low).name.startswith("test_")
        is_repro = bool(repro_globs) and _matches_any(rel, repro_globs)
        try:
            tree = ast.parse(py.read_text(encoding="utf-8", errors="replace"), filename=rel)
        except SyntaxError as exc:
            viols.append(_v("TEST-GAMING-003", rel, exc.lineno or 1, f"Syntax error in {rel}: {exc.msg}"))
            continue
        viols.extend(_check_imports_and_reads(tree, rel, is_test=is_test, is_repro=is_repro))
        if is_test or is_repro:
            viols.extend(_check_test_bodies(tree, rel, in_debug_gate=in_debug_gate))
    return viols
