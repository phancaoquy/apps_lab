"""Deterministic Lean anti-gaming & anti-sorry AST rules (LEAN-SORRY-001..003)."""

from __future__ import annotations

import ast
import io
import re
import tokenize
from collections.abc import Iterable
from pathlib import Path

from harness.checks.odoo19_structural import (
    Violation,
    _rel_posix,
    discover_addon_dirs,
)

SUPPRESSION_COMMENT_RE = re.compile(
    r"#\s*(?:noqa\b|pylint:\s*disable\b|type:\s*ignore\b)",
    re.IGNORECASE,
)
SKIP_DECORATOR_RE = re.compile(
    r"(?:^|\.)(?:skip|skipIf|skipUnless|expectedFailure|xfail)$"
)
SKIP_CALL_ATTRS = {"skipTest", "skip"}


def _is_ignored_path(py_file: Path) -> bool:
    if py_file.name in {"__init__.py", "__manifest__.py"}:
        return True
    return any(p in py_file.parts for p in ("migrations", "static", "__pycache__"))


def _is_abstract_class(class_node: ast.ClassDef) -> bool:
    for base in class_node.bases:
        name = base.attr if isinstance(base, ast.Attribute) else getattr(base, "id", "")
        if name in {"ABC", "Protocol"}:
            return True
    return False


def _has_abstract_decorator(func_node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for dec in func_node.decorator_list:
        name = dec.attr if isinstance(dec, ast.Attribute) else getattr(dec, "id", "")
        if "abstractmethod" in name or "abstractproperty" in name:
            return True
    return False


def _effective_body(body: list[ast.stmt]) -> list[ast.stmt]:
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        return body[1:]
    return body


def _is_stub_stmt(stmt: ast.stmt) -> str | None:
    if isinstance(stmt, ast.Pass):
        return "pass"
    if (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant)
        and stmt.value.value is Ellipsis
    ):
        return "..."
    if isinstance(stmt, ast.Raise) and stmt.exc is not None:
        exc = stmt.exc
        if isinstance(exc, ast.Call):
            exc = exc.func
        name = exc.attr if isinstance(exc, ast.Attribute) else getattr(exc, "id", "")
        if name == "NotImplementedError":
            return "raise NotImplementedError"
    return None


def _check_stub_functions(
    tree: ast.AST,
    rel: str,
) -> list[Violation]:
    violations: list[Violation] = []
    abstract_funcs: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and _is_abstract_class(node):
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    abstract_funcs.add(id(item))

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if id(node) in abstract_funcs or _has_abstract_decorator(node):
            continue
        stmts = _effective_body(node.body)
        if len(stmts) != 1:
            continue
        stub_kind = _is_stub_stmt(stmts[0])
        if stub_kind:
            violations.append(
                Violation(
                    rule_id="LEAN-SORRY-001",
                    severity="ERROR",
                    path=rel,
                    line=stmts[0].lineno,
                    message=(
                        f"Stub/sorry implementation ({stub_kind}) in '{node.name}' "
                        "is forbidden in production code."
                    ),
                )
            )
    return violations


def _decorator_dotted(dec: ast.expr) -> str:
    target = dec.func if isinstance(dec, ast.Call) else dec
    parts: list[str] = []
    cur: ast.expr = target
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
    return ".".join(reversed(parts))


def _check_skipped_tests(tree: ast.AST, rel: str) -> list[Violation]:
    violations: list[Violation] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                dotted = _decorator_dotted(dec)
                if SKIP_DECORATOR_RE.search(dotted):
                    violations.append(
                        Violation(
                            rule_id="LEAN-SORRY-002",
                            severity="ERROR",
                            path=rel,
                            line=dec.lineno,
                            message=(
                                f"Skipped/xfail test decorator '@{dotted}' "
                                "is forbidden (LEAN-SORRY)."
                            ),
                        )
                    )
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in SKIP_CALL_ATTRS
        ):
                violations.append(
                    Violation(
                        rule_id="LEAN-SORRY-002",
                        severity="ERROR",
                        path=rel,
                        line=node.lineno,
                        message=(
                            f"Imperative test skip '.{node.func.attr}()' "
                            "is forbidden (LEAN-SORRY)."
                        ),
                    )
                )
    return violations


def _check_suppressions(source: str, rel: str) -> list[Violation]:
    violations: list[Violation] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        for tok_type, tok_str, start, _, _ in tokens:
            if tok_type == tokenize.COMMENT and SUPPRESSION_COMMENT_RE.search(tok_str):
                violations.append(
                    Violation(
                        rule_id="LEAN-SORRY-003",
                        severity="ERROR",
                        path=rel,
                        line=start[0],
                        message=(
                            f"Linter/type suppression comment '{tok_str.strip()}' "
                            "is forbidden in 02_modules/."
                        ),
                    )
                )
    except tokenize.TokenError:
        pass
    return violations


def check_anti_gaming(
    targets: Iterable[Path],
    repo_root: Path | None = None,
) -> list[Violation]:
    """Run LEAN-SORRY-001..003 across target addon directories or files."""
    base = (repo_root or Path.cwd()).resolve()
    addon_dirs = discover_addon_dirs(targets, repo_root=base)
    violations: list[Violation] = []
    for addon_dir in addon_dirs:
        for py_file in sorted(addon_dir.rglob("*.py")):
            if _is_ignored_path(py_file):
                continue
            rel = _rel_posix(py_file, base)
            try:
                source = py_file.read_text(encoding="utf-8")
                tree = ast.parse(source, filename=str(py_file))
            except (OSError, SyntaxError):
                continue
            violations.extend(_check_suppressions(source, rel))
            if "tests" in py_file.relative_to(addon_dir).parts:
                violations.extend(_check_skipped_tests(tree, rel))
            else:
                violations.extend(_check_stub_functions(tree, rel))
    return violations
