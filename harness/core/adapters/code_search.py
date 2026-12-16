"""Fail-closed comment/docstring-stripping ICodeSearch adapter + .harness/cache FTS5 index."""

from __future__ import annotations

import ast
import io
import re
import sqlite3
import tokenize
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from lxml import etree

from harness.core.fsm.store import resolve_harness_dir

ALLOWED_MODES = frozenset({"ast_outline", "code_stripped", "symbol", "xml_id", "regex", "fulltext"})
EXCLUDED_SEGMENTS = ("/tests/golden/", "/tests/ac/", "/.harness/", "/.git/")
SOURCE_SUFFIXES = frozenset({".py", ".xml", ".js", ".scss", ".css"})
REGEX_PREFIX_CHARS = frozenset("=(,:!&|?{};[\n")


class CodeSearchParseError(ValueError):
    """Raised fail-closed whenever a file fails strict tokenizer/AST/XML parsing."""


class CodeSearchDeniedError(PermissionError):
    """Raised when querying protected blackbox fixtures or paths escaping repo_root."""


def is_excluded_path(rel_posix: str) -> bool:
    """Return True for **/tests/{golden,ac}/**, .harness/**, and .git/** paths."""
    norm = "/" + rel_posix.replace("\\", "/").lstrip("./")
    if norm.endswith(("/tests/golden", "/tests/ac", "/.harness", "/.git")):
        return True
    return any(seg in norm for seg in EXCLUDED_SEGMENTS)


def _blank_span(chars: list[list[str]], start: tuple[int, int], end: tuple[int, int]) -> None:
    s_row, s_col = start
    e_row, e_col = end
    for row in range(s_row, e_row + 1):
        line = chars[row - 1]
        c0 = s_col if row == s_row else 0
        c1 = e_col if row == e_row else len(line)
        for idx in range(c0, min(c1, len(line))):
            if line[idx] not in ("\n", "\r"):
                line[idx] = " "


def _docstring_spans(tree: ast.AST) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(body, list) or not body:
            continue
        first = body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
            and first.end_lineno is not None
        ):
            spans.append((first.lineno, first.end_lineno))
    return spans


def strip_python(text: str) -> str:
    """Strip Python comments & docstrings via AST+tokenize, failing closed on syntax errors."""
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        raise CodeSearchParseError(f"CODE_SEARCH_PARSE_ERROR python: {exc.msg}") from exc
    doc_spans = _docstring_spans(tree)
    chars = [list(ln) for ln in text.splitlines(keepends=True)]
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, IndentationError) as exc:
        raise CodeSearchParseError(f"CODE_SEARCH_PARSE_ERROR tokenize: {exc}") from exc
    for tok in tokens:
        if tok.type == tokenize.COMMENT or (tok.type == tokenize.STRING and any(s <= tok.start[0] <= e for s, e in doc_spans)):
            _blank_span(chars, tok.start, tok.end)
    return "".join("".join(ln) for ln in chars)


def _mask_range(out: list[str], start: int, end: int) -> None:
    for pos in range(start, end):
        if out[pos] not in ("\n", "\r"):
            out[pos] = " "


def strip_xml(text: str) -> str:
    """Validate XML via lxml (no entities/network) and mask XML comments outside CDATA."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    try:
        etree.fromstring(text.encode("utf-8"), parser=parser)
    except etree.XMLSyntaxError as exc:
        raise CodeSearchParseError(f"CODE_SEARCH_PARSE_ERROR xml: {exc}") from exc
    out = list(text)
    idx, limit = 0, len(text)
    while idx < limit:
        if text.startswith("<![CDATA[", idx):
            end = text.find("]]>", idx + 9)
            idx = end + 3 if end != -1 else limit
        elif text.startswith("<!--", idx):
            end = text.find("-->", idx + 4)
            stop = end + 3 if end != -1 else limit
            _mask_range(out, idx, stop)
            idx = stop
        else:
            idx += 1
    return "".join(out)


def _scan_quoted(text: str, start: int, quote: str) -> int:
    idx, limit = start + 1, len(text)
    while idx < limit:
        ch = text[idx]
        if ch == "\\":
            idx += 2
            continue
        if ch == quote:
            return idx + 1
        if ch in ("\n", "\r") and quote != "`":
            raise CodeSearchParseError("CODE_SEARCH_PARSE_ERROR unterminated string literal")
        idx += 1
    raise CodeSearchParseError("CODE_SEARCH_PARSE_ERROR unterminated string literal")


def _scan_regex(text: str, start: int) -> int:
    idx, limit, in_class = start + 1, len(text), False
    while idx < limit:
        ch = text[idx]
        if ch == "\\":
            idx += 2
            continue
        if ch == "[":
            in_class = True
        elif ch == "]":
            in_class = False
        elif ch == "/" and not in_class:
            return idx + 1
        elif ch in ("\n", "\r"):
            raise CodeSearchParseError("CODE_SEARCH_PARSE_ERROR unterminated regex literal")
        idx += 1
    raise CodeSearchParseError("CODE_SEARCH_PARSE_ERROR unterminated regex literal")


def strip_js_scss(text: str) -> str:
    """Strip JS/SCSS line/block comments while preserving strings, templates, and regex literals."""
    out = list(text)
    idx, limit, prev = 0, len(text), "\n"
    while idx < limit:
        ch = text[idx]
        if ch in ("'", '"', "`"):
            idx = _scan_quoted(text, idx, ch)
            prev = ch
            continue
        if text.startswith("//", idx):
            end = text.find("\n", idx)
            stop = end if end != -1 else limit
            _mask_range(out, idx, stop)
            idx, prev = stop, "\n"
            continue
        if text.startswith("/*", idx):
            end = text.find("*/", idx + 2)
            if end == -1:
                raise CodeSearchParseError("CODE_SEARCH_PARSE_ERROR unterminated /* comment")
            _mask_range(out, idx, end + 2)
            idx = end + 2
            continue
        if ch == "/" and prev in REGEX_PREFIX_CHARS:
            idx, prev = _scan_regex(text, idx), "r"
            continue
        if not ch.isspace():
            prev = ch
        idx += 1
    return "".join(out)


def code_stripped(path: Path) -> str:
    """Return comment/docstring-stripped source text for path, failing closed on parse error."""
    raw = path.read_text(encoding="utf-8")
    suf = path.suffix.lower()
    if suf == ".py":
        return strip_python(raw)
    if suf == ".xml":
        return strip_xml(raw)
    if suf in {".js", ".scss", ".css"}:
        return strip_js_scss(raw)
    return raw


def ast_outline(path: Path) -> str:
    """Return stripped structural skeleton with line numbers and zero comment/docstring bytes."""
    clean = code_stripped(path)
    if path.suffix.lower() != ".py":
        return "\n".join(f"L{i}: {ln.strip()}" for i, ln in enumerate(clean.splitlines(), 1) if ln.strip())
    tree = ast.parse(clean)
    lines: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            lines.append(f"L{node.lineno}: class {node.name}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = ", ".join(a.arg for a in node.args.args)
            lines.append(f"L{node.lineno}: def {node.name}({args})")
    return "\n".join(sorted(lines, key=lambda ln: int(ln.split(":", 1)[0][1:])))


class ICodeSearch:
    """Fail-closed ICodeSearch adapter backed by comment-stripped .harness/cache FTS5."""

    def __init__(self, repo_root: Path) -> None:
        self.repo_root = repo_root.resolve()
        cache_dir = resolve_harness_dir(self.repo_root) / "cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = cache_dir / "code_search.sqlite3"
        with self._connect() as conn:
            conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS fts_docs USING fts5(path UNINDEXED, content)")
            conn.execute("CREATE TABLE IF NOT EXISTS file_meta (path TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER)")

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _safe_path(self, rel_path: str) -> Path:
        norm = rel_path.replace("\\", "/")
        if is_excluded_path(norm):
            raise CodeSearchDeniedError(f"Blackbox path denied: {rel_path}")
        target = (self.repo_root / norm).resolve()
        if not target.is_relative_to(self.repo_root):
            raise CodeSearchDeniedError(f"Path escapes repo_root: {rel_path}")
        if not target.is_file():
            raise FileNotFoundError(rel_path)
        return target

    def sync_index(self) -> int:
        """Index non-excluded source files into cache DB using stripped content only."""
        count = 0
        with self._connect() as conn:
            for cand in sorted(self.repo_root.rglob("*")):
                if not cand.is_file() or cand.suffix.lower() not in SOURCE_SUFFIXES:
                    continue
                rel = cand.relative_to(self.repo_root).as_posix()
                if is_excluded_path(rel):
                    continue
                st = cand.stat()
                row = conn.execute("SELECT mtime_ns, size FROM file_meta WHERE path = ?", (rel,)).fetchone()
                if row and row[0] == st.st_mtime_ns and row[1] == st.st_size:
                    continue
                try:
                    clean = code_stripped(cand)
                except (CodeSearchParseError, UnicodeDecodeError):
                    continue
                conn.execute("DELETE FROM fts_docs WHERE path = ?", (rel,))
                conn.execute("INSERT INTO fts_docs (path, content) VALUES (?, ?)", (rel, clean))
                conn.execute("INSERT OR REPLACE INTO file_meta (path, mtime_ns, size) VALUES (?, ?, ?)", (rel, st.st_mtime_ns, st.st_size))
                count += 1
        return count

    def _search_index(self, mode: str, raw_query: str, limit: int) -> list[dict[str, Any]]:
        self.sync_index()
        hits: list[dict[str, Any]] = []
        with self._connect() as conn:
            if mode == "regex":
                rx = re.compile(raw_query)
                for path, content in conn.execute("SELECT path, content FROM fts_docs"):
                    if m := rx.search(content):
                        line = content[: m.start()].count("\n") + 1
                        hits.append({"path": path, "line": line, "snippet": m.group(0)})
                        if len(hits) >= limit:
                            break
                return hits
            tokens = [t for t in re.findall(r"[A-Za-z0-9_]+", raw_query) if t]
            if not tokens:
                return []
            fts_q = " ".join(f'"{t}"' for t in tokens)
            for path, snip in conn.execute("SELECT path, snippet(fts_docs, 1, '', '', '...', 12) FROM fts_docs WHERE fts_docs MATCH ? LIMIT ?", (fts_q, limit)):
                hits.append({"path": path, "line": 1, "snippet": snip})
            return hits

    def query(self, request: dict[str, Any]) -> dict[str, Any]:
        """Execute JSON ICodeSearch query; enforces strip_comments=True & strip_docstrings=True."""
        mode = str(request.get("mode", "")).strip()
        if mode not in ALLOWED_MODES:
            raise ValueError(f"Unsupported ICodeSearch mode: {mode!r}")
        if mode in {"code_stripped", "ast_outline"}:
            target = self._safe_path(str(request.get("path", "")))
            text = ast_outline(target) if mode == "ast_outline" else code_stripped(target)
            return {"mode": mode, "path": target.relative_to(self.repo_root).as_posix(), "text": text, "strip_comments": True, "strip_docstrings": True}
        limit = max(1, min(int(request.get("limit", 20)), 100))
        hits = self._search_index(mode, str(request.get("query", "")), limit)
        return {"mode": mode, "hits": hits, "strip_comments": True, "strip_docstrings": True}
