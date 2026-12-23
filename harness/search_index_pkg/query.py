"""Safe FTS query building and indexed search execution."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from harness.search_index_pkg.storage import (
    _connect_db,
    _stats_from_conn,
    search_db_path,
    sync_all_index,
    sync_workspace_index,
)
from harness.search_index_pkg.types import (
    FTS_WRAPPER_CHARS,
    SearchQueryOptions,
)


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
