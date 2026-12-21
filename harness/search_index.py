"""Derived SQLite FTS5 + B-Tree search index for Odoo codebase, docs & specs."""

from __future__ import annotations

import ast
import hashlib
import os
import re
import sqlite3
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from harness.config import (
    get_base_dir,
    get_effective_edition,
    get_enterprise_dir,
    load_harness_config,
)
from harness.core.adapters.code_search import (
    CodeSearchParseError,
    code_stripped,
    is_excluded_path,
)

SCHEMA_VERSION = "3"
SEARCH_DB_REL = Path(".harness") / "search_index.sqlite3"
MAX_INDEX_FILE_BYTES = 512 * 1024
MAX_BODY_CHARS = 120_000
MAX_BASE_BODY_CHARS = 24_000
MAX_SCAN_SYMBOLS_TEXT = 16_000

EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    ".harness",
    ".audit",
    "__pycache__",
    "i18n",
    "static",
    "migrations",
}
ALLOWED_STATIC_SUBDIRS = {"src", "tests"}
EXCLUDED_STATIC_SUBDIRS = {"lib", "description", "fonts", "img", "images"}
CODE_SUFFIXES = {".py", ".xml", ".js"}
DOC_SUFFIXES = {".md", ".json", ".jsonl"}
MODEL_BASES = {"Model", "TransientModel", "AbstractModel"}

XML_ID_RE = re.compile(
    r"""<(record|template|menuitem|act_window|report)\b[^>]*\bid=["']([^"']+)["']"""
)
JS_OWL_COMPONENT_RE = re.compile(
    r"""\bclass\s+([A-Za-z_$][A-Za-z0-9_$]*)\s+extends\s+(?:[A-Za-z_$][A-Za-z0-9_$.]*\.)?Component\b"""
)
JS_EXPORT_RE = re.compile(
    r"""^\s*export\s+(?:async\s+)?(?:function|const|class)\s+([A-Za-z_$][A-Za-z0-9_$]*)""",
    re.MULTILINE,
)
MD_HEADING_RE = re.compile(r"""^#{1,2}\s+(.+)$""", re.MULTILINE)
MD_AC_RE = re.compile(r"""\b(AC-\d+)\b""")
MD_ADR_RE = re.compile(r"""\b(ADR-\d{4})\b""")
FTS_WRAPPER_CHARS = "\"'`()[]{}^*"


@dataclass(frozen=True)
class IndexedFile:
    """Descriptor for an indexable workspace or Odoo upstream file."""

    path: Path
    rel_path: str
    scope: str
    kind: str
    module: str


@dataclass(frozen=True)
class SymbolRecord:
    """Extracted symbol or identifier bound to path:line."""

    kind: str
    name: str
    module: str
    line: int
    extra: str = ""


@dataclass(frozen=True)
class SearchQueryOptions:
    """Filter and sync options passed to search_index."""

    scope: str = "all"
    kind: str = "all"
    module: str | None = None
    limit: int = 10
    auto_sync_workspace: bool = True
    sync_base: bool = False


@dataclass(frozen=True)
class SearchStats:
    """Summary of index build or current SQLite FTS5 database state."""

    db_path: str
    exists: bool
    size_kb: float
    total_files: int
    total_symbols: int
    by_scope: dict[str, int]
    updated_files: int = 0
    removed_files: int = 0
    duration_s: float = 0.0

    def to_dict(self) -> dict[str, object]:
        """Serialize stats to JSON-friendly dict."""
        return asdict(self)


def search_db_path(repo_root: Path) -> Path:
    """Return derived SQLite FTS5 index path under .harness/."""
    return repo_root.resolve() / SEARCH_DB_REL


def _connect_db(db_file: Path) -> sqlite3.Connection:
    db_file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_file), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    _ensure_schema(conn)
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    has_meta = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'"
    ).fetchone()
    if has_meta is not None:
        row = conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
        if row is None or str(row["value"]) != SCHEMA_VERSION:
            conn.executescript(
                """
                DROP TABLE IF EXISTS docs_fts;
                DROP TABLE IF EXISTS symbols;
                DROP TABLE IF EXISTS files;
                DROP TABLE IF EXISTS meta;
                """
            )
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT UNIQUE NOT NULL,
            scope TEXT NOT NULL,
            kind TEXT NOT NULL,
            module TEXT NOT NULL,
            mtime_ns INTEGER NOT NULL,
            size INTEGER NOT NULL,
            sha256 TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS symbols (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT NOT NULL,
            scope TEXT NOT NULL,
            kind TEXT NOT NULL,
            name TEXT NOT NULL,
            module TEXT NOT NULL,
            line INTEGER NOT NULL,
            extra TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_symbols_name ON symbols(name);
        CREATE INDEX IF NOT EXISTS idx_symbols_path ON symbols(path);
        CREATE INDEX IF NOT EXISTS idx_symbols_kind_module ON symbols(kind, module);
        CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
            path UNINDEXED,
            scope UNINDEXED,
            kind UNINDEXED,
            module UNINDEXED,
            title,
            symbols_text,
            body,
            tokenize="unicode61 tokenchars '_.-'"
        );
        """
    )
    row = conn.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES ('schema_version', ?)",
            (SCHEMA_VERSION,),
        )
        conn.commit()


def _should_prune_dir(
    parent_name: str,
    dir_name: str,
    *,
    skip_data: bool = False,
) -> bool:
    if skip_data and dir_name == "data":
        return True
    if dir_name in EXCLUDED_DIRS and dir_name != "static":
        return True
    return parent_name == "static" and (
        dir_name in EXCLUDED_STATIC_SUBDIRS or dir_name not in ALLOWED_STATIC_SUBDIRS
    )


def _kind_for_code_suffix(suffix: str) -> str:
    return {".py": "py", ".xml": "xml", ".js": "js"}.get(suffix, "csv")


def _walk_addon_tree(
    addon_dir: Path,
    *,
    root: Path,
    scope: str,
    module_name: str,
) -> list[IndexedFile]:
    items: list[IndexedFile] = []
    if not addon_dir.is_dir():
        return items
    skip_l10n_data = scope in {"base", "enterprise"} and module_name.startswith("l10n_")
    for dirpath, dirnames, filenames in os.walk(addon_dir):
        current = Path(dirpath)
        dirnames[:] = sorted(
            d
            for d in dirnames
            if not _should_prune_dir(current.name, d, skip_data=skip_l10n_data)
        )
        for fname in sorted(filenames):
            fpath = current / fname
            suffix = fpath.suffix.lower()
            is_acl = fname == "ir.model.access.csv"
            if suffix not in CODE_SUFFIXES and not is_acl:
                continue
            if fname.endswith((".min.js", ".map", ".po", ".pot")):
                continue
            rel = fpath.resolve().relative_to(root).as_posix()
            if is_excluded_path(rel):
                continue
            items.append(
                IndexedFile(
                    path=fpath,
                    rel_path=rel,
                    scope=scope,
                    kind=_kind_for_code_suffix(suffix),
                    module=module_name,
                )
            )
    return items


def _collect_tier_addons(
    root: Path,
    parent_dir: Path,
    scope: str,
    *,
    ignored_addons: set[str] | None = None,
) -> list[IndexedFile]:
    if not parent_dir.is_dir():
        return []
    skip = ignored_addons or set()
    items: list[IndexedFile] = []
    for sub in sorted(parent_dir.iterdir()):
        if sub.is_dir() and sub.name not in skip and (sub / "__manifest__.py").is_file():
            items.extend(
                _walk_addon_tree(sub, root=root, scope=scope, module_name=sub.name)
            )
    return items


def _collect_doc_files(root: Path) -> list[IndexedFile]:
    items: list[IndexedFile] = []
    candidates: list[tuple[Path, str]] = []
    for fixed in ("AGENTS.md", "CODING_STANDARDS.md"):
        p = root / fixed
        if p.is_file():
            candidates.append((p, "project"))
    for folder, mod_hint in (
        ("docs", "docs"),
        ("specs", "spec"),
        ("project", "project"),
    ):
        base_dir = root / folder
        if not base_dir.is_dir():
            continue
        for p in sorted(base_dir.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in DOC_SUFFIXES:
                continue
            rel = p.resolve().relative_to(root).as_posix()
            if rel.startswith("docs/00_raw_inputs/"):
                continue
            hint = mod_hint
            if folder == "specs" or rel.startswith("docs/02_specs/"):
                hint = p.stem
            elif rel.startswith("docs/06_project/"):
                hint = "project"
            candidates.append((p, hint))
    for p, mod_hint in candidates:
        items.append(
            IndexedFile(
                path=p,
                rel_path=p.resolve().relative_to(root).as_posix(),
                scope="docs",
                kind="doc",
                module=mod_hint,
            )
        )
    return items


def _collect_standards_files(root: Path) -> list[IndexedFile]:
    from harness.standards.loader import get_effective_odoo_version

    ver = get_effective_odoo_version(root)
    ver_dir = root / "harness" / "standards" / "versions" / ver
    if not ver_dir.is_dir():
        return []
    items: list[IndexedFile] = []
    candidates: list[Path] = []
    for fixed in ("profile.yaml", "generated_facts.md"):
        p = ver_dir / fixed
        if p.is_file():
            candidates.append(p)
    ref_dir = ver_dir / "references"
    if ref_dir.is_dir():
        for p in sorted(ref_dir.rglob("*")):
            if p.is_file() and p.suffix.lower() in {".txt", ".md", ".yaml", ".json"}:
                candidates.append(p)
    for p in candidates:
        items.append(
            IndexedFile(
                path=p,
                rel_path=p.resolve().relative_to(root).as_posix(),
                scope="standards",
                kind="doc",
                module=f"odoo-{ver}",
            )
        )
    return items


def _collect_scope_files(root: Path, scopes: tuple[str, ...]) -> list[IndexedFile]:
    items: list[IndexedFile] = []
    cfg = load_harness_config(root)
    ignored = {str(x) for x in (cfg.get("odoo", {}).get("third_party_addons") or [])}
    if "modules" in scopes:
        for tier in ("apps", "custom"):
            tier_ignored = ignored if tier == "apps" else set()
            items.extend(
                _collect_tier_addons(
                    root, root / "02_modules" / tier, "modules", ignored_addons=tier_ignored
                )
            )
    if "docs" in scopes:
        items.extend(_collect_doc_files(root))
    if "standards" in scopes:
        items.extend(_collect_standards_files(root))
    if "base" in scopes:
        base_dir = get_base_dir(root, cfg)
        core_base = base_dir / "odoo" / "addons" / "base"
        items.extend(
            _walk_addon_tree(core_base, root=root, scope="base", module_name="base")
        )
        items.extend(_collect_tier_addons(root, base_dir / "addons", "base"))
    if "enterprise" in scopes:
        ent_dir = get_enterprise_dir(root, cfg)
        items.extend(_collect_tier_addons(root, ent_dir, "enterprise"))
    return items


def _extract_odoo_model_attrs(cls: ast.ClassDef) -> tuple[str | None, list[str]]:
    name_val: str | None = None
    inherits: list[str] = []
    for stmt in cls.body:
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
                if isinstance(stmt.value, ast.Constant) and isinstance(
                    stmt.value.value, str
                ):
                    inherits.append(stmt.value.value)
                elif isinstance(stmt.value, (ast.List, ast.Tuple)):
                    inherits.extend(
                        elt.value
                        for elt in stmt.value.elts
                        if isinstance(elt, ast.Constant)
                        and isinstance(elt.value, str)
                    )
    return name_val, inherits


def _extract_python_symbols(
    text: str,
    item: IndexedFile,
) -> tuple[str, list[SymbolRecord]]:
    symbols: list[SymbolRecord] = []
    try:
        tree = ast.parse(text, filename=item.rel_path)
    except (SyntaxError, ValueError):
        return Path(item.rel_path).name, symbols

    title = Path(item.rel_path).name
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            symbols.append(SymbolRecord("class", node.name, item.module, node.lineno))
            if title == Path(item.rel_path).name:
                title = f"{node.name} ({item.rel_path})"
            name_val, inherits = _extract_odoo_model_attrs(node)
            if name_val:
                symbols.append(
                    SymbolRecord("model", name_val, item.module, node.lineno, node.name)
                )
            for inh in inherits:
                if inh != name_val:
                    symbols.append(
                        SymbolRecord(
                            "model",
                            inh,
                            item.module,
                            node.lineno,
                            f"inherit:{node.name}",
                        )
                    )
        elif item.scope == "modules" and isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            symbols.append(SymbolRecord("func", node.name, item.module, node.lineno))
    return title, symbols


def _extract_xml_symbols(
    text: str,
    item: IndexedFile,
) -> tuple[str, list[SymbolRecord]]:
    symbols: list[SymbolRecord] = []
    seen: set[str] = set()
    for match in XML_ID_RE.finditer(text):
        raw_id = match.group(2).strip()
        if not raw_id:
            continue
        lineno = text.count("\n", 0, match.start()) + 1
        qual = raw_id if "." in raw_id else f"{item.module}.{raw_id}"
        for sym_name in (qual, raw_id.split(".", 1)[-1]):
            if sym_name not in seen:
                seen.add(sym_name)
                symbols.append(
                    SymbolRecord(
                        "xml_id", sym_name, item.module, lineno, match.group(1)
                    )
                )
    return f"{Path(item.rel_path).name} ({item.module})", symbols


def _extract_js_symbols(
    text: str,
    item: IndexedFile,
) -> tuple[str, list[SymbolRecord]]:
    symbols: list[SymbolRecord] = []
    title = Path(item.rel_path).name
    for match in JS_OWL_COMPONENT_RE.finditer(text):
        lineno = text.count("\n", 0, match.start()) + 1
        comp = match.group(1)
        symbols.append(SymbolRecord("owl_component", comp, item.module, lineno))
        title = f"{comp} ({item.rel_path})"
    for match in JS_EXPORT_RE.finditer(text):
        lineno = text.count("\n", 0, match.start()) + 1
        symbols.append(SymbolRecord("js_export", match.group(1), item.module, lineno))
    return title, symbols


def _extract_doc_symbols(
    text: str,
    item: IndexedFile,
) -> tuple[str, list[SymbolRecord]]:
    symbols: list[SymbolRecord] = []
    heading = MD_HEADING_RE.search(text)
    title = heading.group(1).strip() if heading else Path(item.rel_path).name
    seen: set[tuple[str, str]] = set()
    for pattern, kind in ((MD_AC_RE, "ac"), (MD_ADR_RE, "adr")):
        for match in pattern.finditer(text):
            key = (kind, match.group(1))
            if key in seen:
                continue
            seen.add(key)
            lineno = text.count("\n", 0, match.start()) + 1
            symbols.append(SymbolRecord(kind, match.group(1), item.module, lineno))
    return title, symbols


def _extract_content(item: IndexedFile, text: str) -> tuple[str, list[SymbolRecord]]:
    if item.kind == "py":
        return _extract_python_symbols(text, item)
    if item.kind == "xml":
        return _extract_xml_symbols(text, item)
    if item.kind == "js":
        return _extract_js_symbols(text, item)
    if item.kind == "doc":
        return _extract_doc_symbols(text, item)
    return Path(item.rel_path).name, []


def _upsert_file_rows(
    conn: sqlite3.Connection,
    item: IndexedFile,
    file_meta: tuple[int | None, int, int, str],
    text: str,
) -> None:
    prev_id, mtime_ns, size, sha = file_meta
    sanitized = text
    if item.kind in {"py", "xml", "js"}:
        try:
            sanitized = code_stripped(item.path)
        except (CodeSearchParseError, UnicodeDecodeError, OSError):
            sanitized = ""
    title, symbols = _extract_content(item, sanitized if item.kind in {"py", "xml", "js"} else text)
    symbols_text = " ".join(s.name for s in symbols)[:MAX_SCAN_SYMBOLS_TEXT]
    body_cap = (
        MAX_BASE_BODY_CHARS if item.scope in {"base", "enterprise"} else MAX_BODY_CHARS
    )
    body_text = sanitized[:body_cap]

    if prev_id is not None:
        conn.execute(
            """
            UPDATE files
            SET scope = ?, kind = ?, module = ?, mtime_ns = ?, size = ?, sha256 = ?
            WHERE id = ?
            """,
            (item.scope, item.kind, item.module, mtime_ns, size, sha, prev_id),
        )
        conn.execute("DELETE FROM symbols WHERE path = ?", (item.rel_path,))
        conn.execute("DELETE FROM docs_fts WHERE rowid = ?", (prev_id,))
        file_id = prev_id
    else:
        cur = conn.execute(
            """
            INSERT INTO files(path, scope, kind, module, mtime_ns, size, sha256)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (item.rel_path, item.scope, item.kind, item.module, mtime_ns, size, sha),
        )
        file_id = int(cur.lastrowid)

    if symbols:
        conn.executemany(
            """
            INSERT INTO symbols(path, scope, kind, name, module, line, extra)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (item.rel_path, item.scope, s.kind, s.name, s.module, s.line, s.extra)
                for s in symbols
            ],
        )
    conn.execute(
        """
        INSERT INTO docs_fts(
            rowid, path, scope, kind, module, title, symbols_text, body
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            file_id,
            item.rel_path,
            item.scope,
            item.kind,
            item.module,
            title,
            symbols_text,
            body_text,
        ),
    )


def _sync_single_item(
    conn: sqlite3.Connection,
    item: IndexedFile,
    existing: dict[str, tuple[int, int, int, str]],
) -> bool:
    try:
        st = item.path.stat()
    except OSError:
        return False
    if st.st_size > MAX_INDEX_FILE_BYTES:
        return False
    prev = existing.get(item.rel_path)
    if prev and prev[1] == st.st_mtime_ns and prev[2] == st.st_size:
        return False

    raw_bytes = item.path.read_bytes()
    sha = hashlib.sha256(raw_bytes).hexdigest()
    if prev and prev[3] == sha:
        conn.execute(
            "UPDATE files SET mtime_ns = ?, size = ? WHERE id = ?",
            (st.st_mtime_ns, st.st_size, prev[0]),
        )
        return False

    text = raw_bytes.decode("utf-8", errors="replace")
    prev_id = prev[0] if prev else None
    _upsert_file_rows(conn, item, (prev_id, st.st_mtime_ns, st.st_size, sha), text)
    return True


def _prune_deleted(
    conn: sqlite3.Connection,
    live_paths: set[str],
    existing: dict[str, tuple[int, int, int, str]],
) -> int:
    removed = sorted(set(existing.keys()) - live_paths)
    for rel in removed:
        file_id = existing[rel][0]
        conn.execute("DELETE FROM docs_fts WHERE rowid = ?", (file_id,))
        conn.execute("DELETE FROM symbols WHERE path = ?", (rel,))
        conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
    return len(removed)


def _stats_from_conn(
    conn: sqlite3.Connection,
    db_file: Path,
    *,
    counts: tuple[int, int, float] = (0, 0, 0.0),
) -> SearchStats:
    updated, removed, duration_s = counts
    by_scope = {
        str(row["scope"]): int(row["cnt"])
        for row in conn.execute(
            "SELECT scope, COUNT(*) AS cnt FROM files GROUP BY scope"
        ).fetchall()
    }
    sym_row = conn.execute("SELECT COUNT(*) AS cnt FROM symbols").fetchone()
    total_files = sum(by_scope.values())
    size_kb = round(db_file.stat().st_size / 1024, 1) if db_file.is_file() else 0.0
    return SearchStats(
        db_path=str(db_file),
        exists=db_file.is_file(),
        size_kb=size_kb,
        total_files=total_files,
        total_symbols=int(sym_row["cnt"]) if sym_row else 0,
        by_scope=by_scope,
        updated_files=updated,
        removed_files=removed,
        duration_s=duration_s,
    )


def sync_scopes(
    repo_root: Path,
    scopes: tuple[str, ...],
) -> SearchStats:
    """Incrementally sync the specified scopes into .harness/search_index.sqlite3."""
    root = repo_root.resolve()
    db_file = search_db_path(root)
    start = time.monotonic()
    items = _collect_scope_files(root, scopes)

    conn = _connect_db(db_file)
    try:
        scope_set = set(scopes)
        rows = conn.execute(
            "SELECT id, path, scope, mtime_ns, size, sha256 FROM files"
        ).fetchall()
        existing = {
            str(r["path"]): (
                int(r["id"]),
                int(r["mtime_ns"]),
                int(r["size"]),
                str(r["sha256"]),
            )
            for r in rows
            if str(r["scope"]) in scope_set
        }
        updated = 0
        live_paths: set[str] = set()
        for item in items:
            live_paths.add(item.rel_path)
            if _sync_single_item(conn, item, existing):
                updated += 1
        removed = _prune_deleted(conn, live_paths, existing)
        conn.commit()
        dur = round(time.monotonic() - start, 3)
        return _stats_from_conn(
            conn, db_file, counts=(updated, removed, dur)
        )
    finally:
        conn.close()


def sync_workspace_index(repo_root: Path) -> SearchStats:
    """Incrementally sync modules + docs/specs/project + active standards scopes."""
    return sync_scopes(repo_root, ("modules", "docs", "standards"))


def sync_all_index(
    repo_root: Path,
    *,
    include_base: bool = True,
    include_enterprise: bool | None = None,
) -> SearchStats:
    """Sync workspace plus 01_base/community (and enterprise) into SQLite FTS5."""
    root = repo_root.resolve()
    cfg = load_harness_config(root)
    scopes: list[str] = ["modules", "docs", "standards"]
    if include_base and get_base_dir(root, cfg).is_dir():
        scopes.append("base")
    use_ee = include_enterprise
    if use_ee is None:
        use_ee = get_effective_edition(root, cfg) == "enterprise"
    if use_ee and get_enterprise_dir(root, cfg).is_dir():
        scopes.append("enterprise")
    return sync_scopes(root, tuple(scopes))


def get_index_stats(repo_root: Path) -> SearchStats:
    """Inspect .harness/search_index.sqlite3 without building it."""
    db_file = search_db_path(repo_root.resolve())
    if not db_file.is_file():
        return SearchStats(
            db_path=str(db_file),
            exists=False,
            size_kb=0.0,
            total_files=0,
            total_symbols=0,
            by_scope={},
        )
    conn = _connect_db(db_file)
    try:
        return _stats_from_conn(conn, db_file)
    finally:
        conn.close()


def build_fts5_query(raw_query: str, *, mode: str = "AND") -> str:
    """Sanitize arbitrary text into an error-free quoted FTS5 query."""
    tokens: list[str] = []
    for raw_tok in raw_query.split():
        prefix = raw_tok.endswith("*")
        cleaned = raw_tok.strip(FTS_WRAPPER_CHARS)
        if not cleaned or cleaned.upper() in {"AND", "OR", "NOT", "NEAR"}:
            continue
        escaped = cleaned.replace('"', '""')
        tokens.append(f'"{escaped}"*' if prefix else f'"{escaped}"')
    joiner = " OR " if mode == "OR" else " AND "
    return joiner.join(tokens)


def _query_symbol_hits(
    conn: sqlite3.Connection,
    raw_query: str,
    opts: SearchQueryOptions,
) -> list[dict[str, Any]]:
    terms = [
        t.strip(FTS_WRAPPER_CHARS)
        for t in raw_query.split()
        if t.strip(FTS_WRAPPER_CHARS)
    ]
    if not terms:
        return []
    first = terms[0]
    like_pat = f"{first}%"
    rows = conn.execute(
        """
        SELECT path, scope, kind, name, module, line, extra
        FROM symbols
        WHERE (name = ? OR name LIKE ?)
          AND (? = 'all' OR scope = ?)
          AND (? IS NULL OR module = ?)
          AND (? = 'all' OR kind = ?)
        ORDER BY
            CASE WHEN name = ? THEN 0 ELSE 1 END,
            CASE WHEN extra LIKE 'inherit:%' THEN 1 ELSE 0 END,
            LENGTH(name),
            path,
            line
        LIMIT ?
        """,
        [
            first,
            like_pat,
            opts.scope,
            opts.scope,
            opts.module,
            opts.module,
            opts.kind,
            opts.kind,
            first,
            opts.limit,
        ],
    ).fetchall()
    return [
        {
            "source": "symbol",
            "path": str(r["path"]),
            "line": int(r["line"]),
            "scope": str(r["scope"]),
            "kind": str(r["kind"]),
            "module": str(r["module"]),
            "title": str(r["name"]),
            "snippet": f"{r['kind']} {r['name']} ({r['extra']})".strip(),
            "score": 0.0 if str(r["name"]) == first else 1.0,
        }
        for r in rows
    ]


def _query_fts_hits(
    conn: sqlite3.Connection,
    raw_query: str,
    opts: SearchQueryOptions,
) -> list[dict[str, Any]]:
    sym_kinds = {
        "model",
        "xml_id",
        "owl_component",
        "js_export",
        "class",
        "func",
        "ac",
        "adr",
    }
    fts_kind = "all" if opts.kind in sym_kinds else opts.kind
    sql = """
        SELECT
            path, scope, kind, module, title,
            bm25(docs_fts, 0.0, 0.0, 0.0, 0.0, 5.0, 4.0, 1.0) AS rank,
            snippet(docs_fts, 6, '[', ']', '...', 18) AS snip
        FROM docs_fts
        WHERE docs_fts MATCH ?
          AND (? = 'all' OR scope = ?)
          AND (? IS NULL OR module = ?)
          AND (? = 'all' OR kind = ?)
        ORDER BY rank
        LIMIT ?
    """
    for mode in ("AND", "OR"):
        match_q = build_fts5_query(raw_query, mode=mode)
        if not match_q:
            return []
        rows = conn.execute(
            sql,
            [
                match_q,
                opts.scope,
                opts.scope,
                opts.module,
                opts.module,
                fts_kind,
                fts_kind,
                opts.limit,
            ],
        ).fetchall()
        if rows or " " not in raw_query.strip():
            return [
                {
                    "source": "fts5",
                    "path": str(r["path"]),
                    "line": 1,
                    "scope": str(r["scope"]),
                    "kind": str(r["kind"]),
                    "module": str(r["module"]),
                    "title": str(r["title"]),
                    "snippet": str(r["snip"]).replace("\n", " ").strip(),
                    "score": round(float(r["rank"]), 4),
                }
                for r in rows
            ]
    return []


def search_index(
    repo_root: Path,
    query: str,
    *,
    options: SearchQueryOptions | None = None,
) -> dict[str, Any]:
    """Query symbols + SQLite FTS5 BM25 across indexed Odoo & workspace files."""
    opts = options or SearchQueryOptions()
    root = repo_root.resolve()
    if opts.auto_sync_workspace:
        sync_workspace_index(root)
    if opts.sync_base:
        sync_all_index(root, include_base=True)

    db_file = search_db_path(root)
    if not db_file.is_file():
        return {
            "query": query,
            "scope": opts.scope,
            "kind": opts.kind,
            "limit": opts.limit,
            "total": 0,
            "base_indexed": False,
            "hits": [],
        }

    conn = _connect_db(db_file)
    try:
        stats = _stats_from_conn(conn, db_file)
        sym_hits = _query_symbol_hits(conn, query, opts)
        fts_hits = _query_fts_hits(conn, query, opts)
    finally:
        conn.close()

    merged: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, int]] = set()
    for hit in [*sym_hits, *fts_hits]:
        key = (hit["path"], hit["line"])
        if key in seen_keys:
            continue
        seen_keys.add(key)
        merged.append(hit)
        if len(merged) >= opts.limit:
            break

    base_indexed = stats.by_scope.get("base", 0) > 0
    payload: dict[str, Any] = {
        "query": query,
        "scope": opts.scope,
        "kind": opts.kind,
        "limit": opts.limit,
        "total": len(merged),
        "base_indexed": base_indexed,
        "hits": merged,
    }
    if not base_indexed and opts.scope in {"all", "base"}:
        payload["hint"] = (
            "01_base is not indexed in SQLite yet; run "
            "`uv run odoo-harness build-index` (or pass `--sync-base`) "
            "to include Odoo 19 core."
        )
    return payload
