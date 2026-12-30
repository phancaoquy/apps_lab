"""Shared stdlib helper for SLP SQLite data_dir discovery and safe WAL opening."""

from __future__ import annotations

import os
import sqlite3
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

SLP_DATA_DIR_ENV = "SLP_GRAPH_DATA_DIR"
PLUGIN_DATA_REL = Path(".gemini") / "antigravity" / "plugin_data" / "slp-graph"
DEFAULT_DATA_REL = Path(".gemini") / "slp-graph-data"
DB_FILENAME = "slp-graph.db"

DataDirSource = Literal["cli", "env", "plugin_data", "default"]


@dataclass(frozen=True)
class ResolvedDataDir:
    """Resolved SLP data directory and which precedence rule selected it."""

    path: Path
    source: DataDirSource


class SlpDbOpenError(RuntimeError):
    """Structured fail-closed error when opening or preparing slp-graph.db."""

    def __init__(
        self,
        code: str,
        *,
        data_dir: Path,
        reason: str,
        hint: str,
    ) -> None:
        self.code = code
        self.data_dir = data_dir
        self.db_path = data_dir / DB_FILENAME
        self.reason = reason
        self.hint = hint
        super().__init__(reason)

    def to_payload(self) -> dict[str, str]:
        """Serialize error to a deterministic CLI JSON payload."""
        return {
            "status": "ERROR",
            "error": self.code,
            "message": self.reason,
            "data_dir": str(self.data_dir),
            "db_path": str(self.db_path),
            "reason": self.reason,
            "hint": self.hint,
        }


def _remediation_hint() -> str:
    return (
        "Retry with --data-dir <writable_path> or set "
        f"{SLP_DATA_DIR_ENV}=<writable_path>."
    )


def resolve_slp_data_dir(
    explicit: str | Path | None = None,
    *,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> ResolvedDataDir:
    """Resolve data_dir: explicit CLI > env > plugin_data > default."""
    if explicit is not None:
        raw_explicit = str(explicit).strip()
        if raw_explicit:
            return ResolvedDataDir(
                path=Path(raw_explicit).expanduser().resolve(),
                source="cli",
            )

    env_map = os.environ if env is None else env
    raw_env = str(env_map.get(SLP_DATA_DIR_ENV) or "").strip()
    if raw_env:
        return ResolvedDataDir(
            path=Path(raw_env).expanduser().resolve(),
            source="env",
        )

    base_home = Path.home() if home is None else home
    plugin_data_dir = base_home / PLUGIN_DATA_REL
    default_data_dir = base_home / DEFAULT_DATA_REL
    if (plugin_data_dir / DB_FILENAME).is_file():
        return ResolvedDataDir(
            path=plugin_data_dir.expanduser().resolve(),
            source="plugin_data",
        )
    if (default_data_dir / DB_FILENAME).is_file():
        return ResolvedDataDir(
            path=default_data_dir.expanduser().resolve(),
            source="default",
        )
    if plugin_data_dir.is_dir():
        return ResolvedDataDir(
            path=plugin_data_dir.expanduser().resolve(),
            source="plugin_data",
        )

    return ResolvedDataDir(
        path=default_data_dir.expanduser().resolve(),
        source="default",
    )


def preflight_writable_dir(data_dir: Path) -> None:
    """Verify data_dir exists (or can be created) and allows creating temp files."""
    if data_dir.exists() and not data_dir.is_dir():
        raise SlpDbOpenError(
            "DATA_DIR_NOT_WRITABLE",
            data_dir=data_dir,
            reason=f"Target data_dir exists but is not a directory: {data_dir}",
            hint=_remediation_hint(),
        )

    try:
        data_dir.mkdir(parents=True, exist_ok=True)
    except (PermissionError, OSError) as exc:
        raise SlpDbOpenError(
            "DATA_DIR_NOT_WRITABLE",
            data_dir=data_dir,
            reason=f"Cannot create data_dir ({data_dir}): {exc}",
            hint=_remediation_hint(),
        ) from exc

    probe_path = data_dir / f".slp_write_probe_{uuid.uuid4().hex}.tmp"
    fd: int | None = None
    try:
        fd = os.open(
            probe_path,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
            0o600,
        )
    except (PermissionError, OSError) as exc:
        raise SlpDbOpenError(
            "DATA_DIR_NOT_WRITABLE",
            data_dir=data_dir,
            reason=(
                "Directory is not writable "
                f"(cannot create SQLite -wal/-shm files): {exc}"
            ),
            hint=_remediation_hint(),
        ) from exc
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
            try:
                probe_path.unlink(missing_ok=True)
            except OSError:
                pass


def open_slp_database(
    data_dir: Path,
    schema_sql: str,
    *,
    busy_timeout_ms: int = 5000,
) -> tuple[sqlite3.Connection, Path]:
    """Open slp-graph.db safely in WAL mode with busy_timeout set before DDL."""
    timeout_ms = max(0, int(busy_timeout_ms))
    db_path = data_dir / DB_FILENAME
    preflight_writable_dir(data_dir)

    try:
        conn = sqlite3.connect(str(db_path), timeout=timeout_ms / 1000.0)
    except PermissionError as exc:
        raise SlpDbOpenError(
            "DATA_DIR_NOT_WRITABLE",
            data_dir=data_dir,
            reason=f"Permission denied opening database {db_path}: {exc}",
            hint=_remediation_hint(),
        ) from exc
    except sqlite3.Error as exc:
        raise SlpDbOpenError(
            "SQLITE_OPEN_FAILED",
            data_dir=data_dir,
            reason=(
                "SQLite failed to open WAL database "
                f"(check directory permissions or -wal/-shm creation): {exc}"
            ),
            hint=_remediation_hint(),
        ) from exc

    conn.row_factory = sqlite3.Row
    try:
        conn.execute(f"PRAGMA busy_timeout = {timeout_ms}")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(schema_sql)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("ROLLBACK")
    except PermissionError as exc:
        conn.close()
        raise SlpDbOpenError(
            "DATA_DIR_NOT_WRITABLE",
            data_dir=data_dir,
            reason=(
                "Permission denied creating SQLite -wal/-shm files "
                f"for {db_path}: {exc}"
            ),
            hint=_remediation_hint(),
        ) from exc
    except sqlite3.Error as exc:
        conn.close()
        raise SlpDbOpenError(
            "SQLITE_OPEN_FAILED",
            data_dir=data_dir,
            reason=(
                "SQLite failed to open WAL database "
                f"(check directory permissions or -wal/-shm creation): {exc}"
            ),
            hint=_remediation_hint(),
        ) from exc

    return conn, db_path
