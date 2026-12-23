"""Public API for the derived SQLite FTS5 + B-Tree search index."""

from __future__ import annotations

from harness.search_index_pkg.query import build_fts5_query, search_index
from harness.search_index_pkg.storage import (
    get_index_stats,
    search_db_path,
    sync_all_index,
    sync_scopes,
    sync_workspace_index,
)
from harness.search_index_pkg.types import (
    ALLOWED_STATIC_SUBDIRS,
    CODE_SUFFIXES,
    DOC_SUFFIXES,
    EXCLUDED_DIRS,
    EXCLUDED_STATIC_SUBDIRS,
    FTS_WRAPPER_CHARS,
    JS_EXPORT_RE,
    JS_OWL_COMPONENT_RE,
    MAX_BASE_BODY_CHARS,
    MAX_BODY_CHARS,
    MAX_INDEX_FILE_BYTES,
    MAX_SCAN_SYMBOLS_TEXT,
    MD_AC_RE,
    MD_ADR_RE,
    MD_HEADING_RE,
    MODEL_BASES,
    SCHEMA_VERSION,
    SEARCH_DB_REL,
    XML_ID_RE,
    IndexedFile,
    SearchQueryOptions,
    SearchStats,
    SymbolRecord,
)

__all__ = [
    "ALLOWED_STATIC_SUBDIRS", "CODE_SUFFIXES", "DOC_SUFFIXES", "EXCLUDED_DIRS",
    "EXCLUDED_STATIC_SUBDIRS", "FTS_WRAPPER_CHARS", "JS_EXPORT_RE",
    "JS_OWL_COMPONENT_RE", "MAX_BASE_BODY_CHARS", "MAX_BODY_CHARS",
    "MAX_INDEX_FILE_BYTES", "MAX_SCAN_SYMBOLS_TEXT", "MD_AC_RE", "MD_ADR_RE",
    "MD_HEADING_RE", "MODEL_BASES", "SCHEMA_VERSION", "SEARCH_DB_REL", "XML_ID_RE",
    "IndexedFile", "SearchQueryOptions", "SearchStats", "SymbolRecord",
    "build_fts5_query", "get_index_stats", "search_db_path", "search_index",
    "sync_all_index", "sync_scopes", "sync_workspace_index",
]
