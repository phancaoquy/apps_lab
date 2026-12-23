"""Shared types and limits for the derived search index."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path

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
