"""Deterministic Odoo Python/JS hygiene checks: CODE-COMMENT-001, CODE-DOCSTRING-001, CODE-HYG-001..005."""

from __future__ import annotations

import ast
import io
import re
import tokenize
from pathlib import Path
from typing import Any

from harness.core.decisions_store import read_decisions

CANONICAL_WAIVER_KINDS = frozenset(
    {
        "sudo",
        "auth-review",
        "csrf-review",
        "sql-review",
        "multi-company-exempt",
        "check-company-exempt",
        "side-effect-dep",
    }
)
_OCA_MARKER_RE = re.compile(r"\b(copyright|license|spdx-license-identifier|lgpl|agpl)\b", re.IGNORECASE)
_CODING_COOKIE_RE = re.compile(r"^#\s*-\*-\s*coding[:=]\s*[\w-]+\s*-\*-", re.IGNORECASE)
_TYPE_IGNORE_RE = re.compile(r"^#\s*type:\s*ignore\[[A-Za-z0-9_,\s-]+\]")
_WAIVER_RE = re.compile(r"^#\s*WAIVER\(([a-z-]+)\):\s*(DEC-\d{4}-\d{3})\b")
_ALLOWED_TXT = frozenset({"requirements.txt", "constraints.txt"})
_EXTRA_FORBIDDEN_PROSE_SUFFIXES = frozenset(
    {".markdown", ".text", ".adoc", ".asciidoc", ".org", ".rtf", ".log"}
)
_FORBIDDEN_DOMAIN_MODS = frozenset(
    {"odoo", "os", "pathlib", "requests", "urllib", "httpx", "socket", "subprocess", "psycopg2", "sqlite3", "shutil", "tempfile", "random", "uuid"}
)
_FORBIDDEN_TIME_CALLS = frozenset({("datetime", "now"), ("datetime", "utcnow"), ("date", "today"), ("time", "time"), ("time", "sleep")})
_JS_DOMAIN_FORBID_RE = re.compile(
    r"""(?:from|import)\s+[^'"]*['"](?:@odoo/owl|@web/|@mail/)|\b(?:fetch\s*\(|XMLHttpRequest\b|window\.|document\.|localStorage\b|Date\.now\s*\(|new\s+Date\s*\(\s*\)|Math\.random\s*\()"""
)
_JS_EMPTY_CATCH_RE = re.compile(r"(?:\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}|\.catch\s*\(\s*\([^)]*\)\s*=>\s*\{\s*\}\s*\))")


def _v(rule_id: str, path: str, line: int, message: str) -> dict[str, Any]:
    return {"rule_id": rule_id, "path": path, "line": max(1, int(line)), "severity": "ERROR", "message": message}


def _norm(p: str) -> str:
    return p.strip().replace("\\", "/").lstrip("./")


def _top_header_lines(lines: list[str]) -> set[int]:
    idx = 0
    allowed: set[int] = set()
    if idx < len(lines) and lines[idx].startswith("#!"):
        allowed.add(idx + 1)
        idx += 1
    if idx < len(lines) and _CODING_COOKIE_RE.match(lines[idx].strip()):
        allowed.add(idx + 1)
        idx += 1
    block_lines: list[int] = []
    block_text: list[str] = []
    while idx < len(lines) and lines[idx].lstrip().startswith("#"):
        block_lines.append(idx + 1)
        block_text.append(lines[idx])
        idx += 1
    if block_text and _OCA_MARKER_RE.search("\n".join(block_text)):
        allowed.update(block_lines)
    return allowed


def _is_protocol_class(node: ast.ClassDef) -> bool:
    for base in node.bases:
        name = base.attr if isinstance(base, ast.Attribute) else getattr(base, "id", "")
        if name == "Protocol":
            return True
    return False


def _allowed_pragma_lines(tree: ast.AST) -> set[int]:
    lines: set[int] = set()
    for node in ast.walk(tree):
        is_tc = isinstance(node, ast.If) and isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING"
        is_proto = isinstance(node, ast.ClassDef) and _is_protocol_class(node)
        if is_tc or is_proto:
            end = getattr(node, "end_lineno", node.lineno) or node.lineno
            lines.update(range(node.lineno, end + 1))
    return lines


def _waiver_valid(text: str, rel_posix: str, root: Path, unit: str) -> bool:
    m = _WAIVER_RE.match(text.strip())
    if not m or m.group(1) not in CANONICAL_WAIVER_KINDS:
        return False
    kind, dec_id = m.group(1), m.group(2)
    for rec in read_decisions(root, unit):
        if rec.get("decision_id") != dec_id or rec.get("waiver_kind") != kind or rec.get("target_unit") != unit:
            continue
        scope_f = rec.get("scope_file")
        if not scope_f:
            return True
        sf = _norm(str(scope_f))
        if rel_posix == sf or rel_posix.endswith(f"/{sf}"):
            return True
    return False


def check_comments(source: str, tree: ast.AST, ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """Enforce CODE-COMMENT-001 on one Python source file."""
    rel = str(ctx["rel"])
    header_ok = _top_header_lines(source.splitlines())
    pragma_ok = _allowed_pragma_lines(tree)
    viols: list[dict[str, Any]] = []
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, IndentationError):
        return viols
    for tok_type, tok_str, (row, _), _, _ in tokens:
        if tok_type != tokenize.COMMENT or row in header_ok:
            continue
        stripped = tok_str.strip()
        if _TYPE_IGNORE_RE.match(stripped):
            continue
        if stripped.lower().startswith("# pragma: no cover") and row in pragma_ok:
            continue
        if _waiver_valid(stripped, rel, Path(ctx["root"]), str(ctx["unit"])):
            continue
        viols.append(_v("CODE-COMMENT-001", rel, row, f"Disallowed comment '{stripped[:60]}'"))
    return viols


def check_docstrings(tree: ast.AST, rel: str) -> list[dict[str, Any]]:
    """Enforce CODE-DOCSTRING-001: only <=88-char single-line docstrings at body[0]."""
    valid_ids: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.body and isinstance(node.body[0], ast.Expr):
            val = node.body[0].value
            if isinstance(val, ast.Constant) and isinstance(val.value, str):
                valid_ids.add(id(node.body[0]))

    viols: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
            continue
        if id(node) not in valid_ids:
            viols.append(_v("CODE-DOCSTRING-001", rel, node.lineno, "Standalone string outside body[0] docstring slot"))
            continue
        raw = node.value.value
        end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno
        if end_ln != node.lineno or "\n" in raw or len(raw.strip()) > 88:
            viols.append(_v("CODE-DOCSTRING-001", rel, node.lineno, "Docstring must be single-line <= 88 chars"))
    return viols


def _block_ends_with_raise(stmts: list[ast.stmt]) -> bool:
    if not stmts:
        return False
    last = stmts[-1]
    if isinstance(last, ast.Raise):
        return True
    if isinstance(last, ast.If) and last.orelse:
        return _block_ends_with_raise(last.body) and _block_ends_with_raise(last.orelse)
    return False


def _handler_type_names(exc_type: ast.expr | None) -> set[str]:
    if exc_type is None:
        return set()
    if isinstance(exc_type, ast.Tuple):
        return {getattr(el, "id", "") for el in exc_type.elts}
    return {exc_type.attr if isinstance(exc_type, ast.Attribute) else getattr(exc_type, "id", "")}


def _check_domain_py(tree: ast.AST, rel: str) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
            missing = [a.arg for a in args if a.arg not in {"self", "cls"} and a.annotation is None]
            if missing or node.returns is None:
                viols.append(_v("CODE-HYG-003", rel, node.lineno, f"Missing domain type annotation in '{node.name}'"))
        elif isinstance(node, ast.Import):
            for al in node.names:
                if al.name.split(".", 1)[0] in _FORBIDDEN_DOMAIN_MODS:
                    viols.append(_v("CODE-HYG-003", rel, node.lineno, f"Forbidden domain import '{al.name}'"))
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.split(".", 1)[0] in _FORBIDDEN_DOMAIN_MODS:
            viols.append(_v("CODE-HYG-003", rel, node.lineno, f"Forbidden domain import '{node.module}'"))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            root_id = getattr(node.func.value, "id", "")
            if (root_id, node.func.attr) in _FORBIDDEN_TIME_CALLS or (root_id == "uuid" and node.func.attr == "uuid4"):
                viols.append(_v("CODE-HYG-003", rel, node.lineno, f"Non-deterministic call '{root_id}.{node.func.attr}()' in domain"))
    return viols


def check_py_hygiene(tree: ast.AST, rel: str, *, is_domain: bool) -> list[dict[str, Any]]:
    """Enforce CODE-HYG-002..004 on one Python AST."""
    viols: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names):
            viols.append(_v("CODE-HYG-002", rel, node.lineno, "Wildcard 'import *' is forbidden"))
        elif (
            (isinstance(node, ast.Import) and any(a.name.split(".", 1)[0] == "importlib" for a in node.names))
            or (isinstance(node, ast.ImportFrom) and node.module and node.module.split(".", 1)[0] == "importlib")
        ):
            viols.append(_v("CODE-HYG-002", rel, node.lineno, "Dynamic 'importlib' is forbidden"))
        elif isinstance(node, ast.Call) and getattr(node.func, "id", "") == "__import__":
            viols.append(_v("CODE-HYG-002", rel, node.lineno, "Dynamic '__import__' is forbidden"))
        elif isinstance(node, ast.With) and any(
            getattr(it.context_expr.func, "id", "") == "suppress"
            or (isinstance(it.context_expr.func, ast.Attribute) and it.context_expr.func.attr == "suppress")
            for it in node.items
            if isinstance(it.context_expr, ast.Call)
        ):
            viols.append(_v("CODE-HYG-004", rel, node.lineno, "contextlib.suppress() is forbidden"))
        elif isinstance(node, ast.ExceptHandler):
            names = _handler_type_names(node.type)
            is_pass = len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
            if node.type is None or "BaseException" in names or is_pass or ("Exception" in names and not _block_ends_with_raise(node.body)):
                viols.append(_v("CODE-HYG-004", rel, node.lineno, "Swallowed or overly broad exception handler"))
    if is_domain:
        viols.extend(_check_domain_py(tree, rel))
    return viols


def scan_hygiene_file(root: Path, unit_name: str, fpath: Path) -> list[dict[str, Any]]:
    """Run CODE-COMMENT/DOCSTRING/HYG on a single file under an Odoo unit."""
    try:
        rel = fpath.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        rel = fpath.as_posix()
    if "/tests/ac/" in f"/{rel}":
        return []
    suf = fpath.suffix.lower()
    if suf == ".ts":
        return [_v("CODE-HYG-001", rel, 1, "TypeScript files are forbidden under 02_modules/")]
    if suf == ".txt" and fpath.name not in _ALLOWED_TXT:
        return [_v("CODE-HYG-001", rel, 1, f"Unauthorized .txt file '{fpath.name}'")]
    if suf == ".md" and "/readme/" not in f"/{rel}":
        return [_v("CODE-HYG-001", rel, 1, "Markdown files under 02_modules/ must live in readme/")]
    if suf == ".rst" and fpath.name.lower() != "readme.rst" and "/readme/" not in f"/{rel}":
        return [_v("CODE-HYG-001", rel, 1, f"Unauthorized .rst file '{fpath.name}' under 02_modules/")]
    if suf in _EXTRA_FORBIDDEN_PROSE_SUFFIXES:
        return [_v("CODE-HYG-001", rel, 1, f"Unauthorized text/prose file '{fpath.name}' under 02_modules/")]
    if suf == ".js":
        txt = fpath.read_text(encoding="utf-8", errors="replace")
        out: list[dict[str, Any]] = []
        if "/static/src/domain/" in f"/{rel}" and _JS_DOMAIN_FORBID_RE.search(txt):
            out.append(_v("CODE-HYG-003", rel, 1, "Forbidden UI/IO/clock API in JS domain"))
        if _JS_EMPTY_CATCH_RE.search(txt):
            out.append(_v("CODE-HYG-004", rel, 1, "Empty JS catch handler is forbidden"))
        return out
    if suf != ".py":
        return []
    src = fpath.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(src, filename=str(fpath))
    except SyntaxError as exc:
        return [_v("CODE-SYNTAX-001", rel, exc.lineno or 1, str(exc))]
    is_domain = "/domain/" in f"/{rel}"
    return [
        *check_comments(src, tree, {"root": root, "unit": unit_name, "rel": rel}),
        *check_docstrings(tree, rel),
        *check_py_hygiene(tree, rel, is_domain=is_domain),
    ]
