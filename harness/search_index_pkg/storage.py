"""SQLite schema, incremental synchronization, and index statistics."""

from __future__ import annotations

import hashlib
import sqlite3
import time
from pathlib import Path

from harness.config import (
    get_base_dir,
    get_effective_edition,
    get_enterprise_dir,
    load_harness_config,
)
from harness.core.adapters.code_search import CodeSearchParseError, code_stripped
from harness.search_index_pkg.collect import _collect_scope_files, _extract_content
from harness.search_index_pkg.types import (
    MAX_BASE_BODY_CHARS,
    MAX_BODY_CHARS,
    MAX_INDEX_FILE_BYTES,
    MAX_SCAN_SYMBOLS_TEXT,
    SCHEMA_VERSION,
    SEARCH_DB_REL,
    IndexedFile,
    SearchStats,
)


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
