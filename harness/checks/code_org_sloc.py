"""Python SLOC counting helpers for code organization checks."""

from __future__ import annotations

import ast


def _docstring_lines(node: ast.AST) -> set[int]:
    body = getattr(node, "body", None)
    if not isinstance(body, list) or not body:
        return set()
    first = body[0]
    if (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    ):
        end = getattr(first, "end_lineno", first.lineno) or first.lineno
        return set(range(first.lineno, end + 1))
    return set()


def count_python_node_sloc(node: ast.AST, lines: list[str]) -> int:
    """Count non-blank, non-comment, non-docstring lines in an AST node."""
    start = getattr(node, "lineno", 1)
    end = getattr(node, "end_lineno", start) or start
    doc_lines = _docstring_lines(node)
    total = 0
    for lineno in range(start, min(end, len(lines)) + 1):
        if lineno in doc_lines:
            continue
        stripped = lines[lineno - 1].strip()
        if stripped and not stripped.startswith("#"):
            total += 1
    return total


def count_python_sloc(source: str) -> int:
    """Count physical Python SLOC excluding blanks, comments, and node docstrings."""
    lines = source.splitlines()
    doc_lines: set[int] = set()
    try:
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(
                node,
                (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
            ):
                doc_lines.update(_docstring_lines(node))
    except SyntaxError:
        pass
    return sum(
        1
        for idx, raw in enumerate(lines, start=1)
        if idx not in doc_lines and raw.strip() and not raw.strip().startswith("#")
    )
