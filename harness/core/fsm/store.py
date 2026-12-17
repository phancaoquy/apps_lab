"""SQLite StateStore resolving .harness/ via --git-common-dir (WAL, BEGIN IMMEDIATE, 4 tables)."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DDL = """
CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    feature_id TEXT,
    state TEXT NOT NULL DEFAULT 'INIT',
    last_active_state TEXT,
    circuit_trip_reason TEXT,
    debug_gate_state TEXT,
    target_unit TEXT NOT NULL,
    target_env TEXT NOT NULL DEFAULT 'staging',
    deployed_baseline TEXT,
    worktree_path TEXT,
    current_ac_id TEXT,
    last_fail_key TEXT,
    repro_test_hashes TEXT,
    repro_test_nodes TEXT,
    decisions_sha256 TEXT,
    expected_git_tag TEXT,
    ac_attempt INTEGER NOT NULL DEFAULT 0,
    pre_exec_stage_attempts INTEGER NOT NULL DEFAULT 0,
    qa_post_code_epoch_failures INTEGER NOT NULL DEFAULT 0,
    review_epoch_rejections INTEGER NOT NULL DEFAULT 0,
    epoch_failed_attempts INTEGER NOT NULL DEFAULT 0,
    consecutive_identical_fail INTEGER NOT NULL DEFAULT 0,
    unlock_count INTEGER NOT NULL DEFAULT 0,
    pre_exec_base_sha TEXT,
    pre_merge_main_sha TEXT,
    approved_worktree_sha TEXT,
    merged_main_sha TEXT,
    release_commit_sha TEXT
);
CREATE TABLE IF NOT EXISTS scope_locks (
    scope_key TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    lock_kind TEXT NOT NULL DEFAULT 'unit',
    acquired_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS transitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL REFERENCES tasks(task_id),
    from_state TEXT NOT NULL,
    to_state TEXT NOT NULL,
    exit_code INTEGER NOT NULL,
    guard_snapshot_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sequences (
    name TEXT PRIMARY KEY,
    next_val INTEGER NOT NULL
);
INSERT OR IGNORE INTO sequences (name, next_val) VALUES ('deploy_receipt', 1);
"""

UPDATABLE_TASK_COLS = (
    "feature_id", "state", "last_active_state", "circuit_trip_reason", "debug_gate_state",
    "target_unit", "target_env", "deployed_baseline", "worktree_path", "current_ac_id",
    "last_fail_key", "repro_test_hashes", "repro_test_nodes", "decisions_sha256",
    "expected_git_tag", "ac_attempt", "pre_exec_stage_attempts", "qa_post_code_epoch_failures",
    "review_epoch_rejections", "epoch_failed_attempts", "consecutive_identical_fail",
    "unlock_count", "pre_exec_base_sha", "pre_merge_main_sha", "approved_worktree_sha",
    "merged_main_sha", "release_commit_sha",
)
TASK_DEFAULTS: dict[str, Any] = {
    "feature_id": None, "state": "INIT", "last_active_state": None,
    "circuit_trip_reason": None, "debug_gate_state": None, "target_env": "staging",
    "deployed_baseline": None, "worktree_path": None, "current_ac_id": None,
    "last_fail_key": None, "repro_test_hashes": None, "repro_test_nodes": None,
    "decisions_sha256": None, "expected_git_tag": None, "ac_attempt": 0,
    "pre_exec_stage_attempts": 0, "qa_post_code_epoch_failures": 0,
    "review_epoch_rejections": 0, "epoch_failed_attempts": 0,
    "consecutive_identical_fail": 0, "unlock_count": 0, "pre_exec_base_sha": None,
    "pre_merge_main_sha": None, "approved_worktree_sha": None, "merged_main_sha": None,
    "release_commit_sha": None,
}
INSERT_TASK_SQL = (
    "INSERT INTO tasks (task_id, " + ", ".join(UPDATABLE_TASK_COLS) + ") "
    "VALUES (:task_id, " + ", ".join(f":{c}" for c in UPDATABLE_TASK_COLS) + ")"
)
UPDATE_TASK_SQL = (
    "UPDATE tasks SET feature_id=:feature_id, state=:state, last_active_state=:last_active_state, "
    "circuit_trip_reason=:circuit_trip_reason, debug_gate_state=:debug_gate_state, "
    "target_unit=:target_unit, target_env=:target_env, deployed_baseline=:deployed_baseline, "
    "worktree_path=:worktree_path, current_ac_id=:current_ac_id, last_fail_key=:last_fail_key, "
    "repro_test_hashes=:repro_test_hashes, repro_test_nodes=:repro_test_nodes, "
    "decisions_sha256=:decisions_sha256, expected_git_tag=:expected_git_tag, ac_attempt=:ac_attempt, "
    "pre_exec_stage_attempts=:pre_exec_stage_attempts, qa_post_code_epoch_failures=:qa_post_code_epoch_failures, "
    "review_epoch_rejections=:review_epoch_rejections, epoch_failed_attempts=:epoch_failed_attempts, "
    "consecutive_identical_fail=:consecutive_identical_fail, unlock_count=:unlock_count, "
    "pre_exec_base_sha=:pre_exec_base_sha, pre_merge_main_sha=:pre_merge_main_sha, "
    "approved_worktree_sha=:approved_worktree_sha, merged_main_sha=:merged_main_sha, "
    "release_commit_sha=:release_commit_sha WHERE task_id=:task_id"
)


@dataclass(frozen=True)
class Transition:
    """Immutable state edge record passed to StateStore.record_transition."""

    from_state: str
    to_state: str
    exit_code: int = 0
    guard_snapshot: dict[str, Any] | None = None


class ScopeLockConflictError(RuntimeError):
    """Raised when unit:<target_unit> is already owned by another task_id."""


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def resolve_harness_dir(repo_root: Path) -> Path:
    """Resolve <git-common-dir>/.harness for shared main/worktree state."""
    root = repo_root.resolve()
    if (root / ".git").exists():
        proc = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=str(root),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if proc.returncode == 0 and proc.stdout.strip():
            common = Path(proc.stdout.strip())
            if not common.is_absolute():
                common = (root / common).resolve()
            else:
                common = common.resolve()
            return common.parent / ".harness"
    return root / ".harness"


class StateStore:
    """Thread/process-safe SQLite StateStore (WAL + BEGIN IMMEDIATE + busy_timeout=5000)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=5.0, isolation_level=None)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(DDL)
        finally:
            conn.close()

    @classmethod
    def from_repo(cls, repo_root: Path) -> StateStore:
        """Open StateStore inside <git-common-dir>/.harness/fsm_state.sqlite3."""
        return cls(resolve_harness_dir(repo_root) / "fsm_state.sqlite3")

    @contextmanager
    def _tx(self, *, write: bool = True) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            if conn.in_transaction:
                conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def next_receipt_seq(self) -> int:
        """Atomically allocate monotonic deploy_receipt receipt_seq >= 1."""
        with self._tx() as conn:
            row = conn.execute("SELECT next_val FROM sequences WHERE name = 'deploy_receipt'").fetchone()
            seq = int(row["next_val"]) if row is not None else 1
            conn.execute(
                "INSERT INTO sequences (name, next_val) VALUES ('deploy_receipt', ?) "
                "ON CONFLICT(name) DO UPDATE SET next_val = excluded.next_val",
                (seq + 1,),
            )
            return seq

    def create_task(self, **fields: Any) -> dict[str, Any]:
        """Insert a new task row and return it."""
        if "task_id" not in fields or "target_unit" not in fields:
            raise ValueError("task_id and target_unit are required")
        allowed = {"task_id", *UPDATABLE_TASK_COLS}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Unknown task column(s): {sorted(unknown)}")
        params = {**TASK_DEFAULTS, **fields}
        with self._tx() as conn:
            conn.execute(INSERT_TASK_SQL, params)
        return self.get_task(str(fields["task_id"])) or {}

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        """Fetch one task row by primary key."""
        with self._tx(write=False) as conn:
            row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            return dict(row) if row is not None else None

    def claim_new_task(self, task_id: str, target_unit: str, **fields: Any) -> None:
        """Reserve a task and scope before creating its Git worktree."""
        with self._tx() as conn:
            key = f"unit:{target_unit}"
            owner = conn.execute("SELECT task_id FROM scope_locks WHERE scope_key = ?", (key,)).fetchone()
            if owner is not None:
                raise ScopeLockConflictError(f"{key} is locked by {owner['task_id']}")
            if conn.execute("SELECT 1 FROM tasks WHERE task_id = ?", (task_id,)).fetchone():
                raise ScopeLockConflictError(f"Task already exists: {task_id}")
            conn.execute(INSERT_TASK_SQL, {**TASK_DEFAULTS, **fields, "task_id": task_id, "target_unit": target_unit})
            conn.execute(
                "INSERT INTO scope_locks (scope_key, task_id, lock_kind, acquired_at) VALUES (?, ?, 'unit', ?)",
                (key, task_id, _utc_now()),
            )

    def cancel_unstarted_task(self, task_id: str, target_unit: str) -> None:
        """Clear reservations after Git fails before the first transition."""
        with self._tx() as conn:
            row = conn.execute("SELECT state FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if row is not None and row["state"] == "INIT":
                conn.execute("DELETE FROM scope_locks WHERE scope_key = ? AND task_id = ?", (f"unit:{target_unit}", task_id))
                conn.execute("DELETE FROM tasks WHERE task_id = ?", (task_id,))

    def update_task(self, task_id: str, **updates: Any) -> dict[str, Any]:
        """Update whitelisted columns on an existing task row."""
        unknown = set(updates) - set(UPDATABLE_TASK_COLS)
        if unknown:
            raise ValueError(f"Unknown/immutable task column(s): {sorted(unknown)}")
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if row is None:
                raise KeyError(f"Task not found: {task_id}")
            if not updates:
                return dict(row)
            merged = {**dict(row), **updates}
            conn.execute(UPDATE_TASK_SQL, merged)
            after = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            return dict(after) if after is not None else {}

    def acquire_unit_lock(self, task_id: str, target_unit: str) -> None:
        """Acquire unit:<target_unit> idempotently for owning task_id or raise ScopeLockConflictError."""
        key = f"unit:{target_unit}"
        with self._tx() as conn:
            row = conn.execute("SELECT task_id FROM scope_locks WHERE scope_key = ?", (key,)).fetchone()
            if row is not None:
                if str(row["task_id"]) != task_id:
                    raise ScopeLockConflictError(f"{key} is locked by {row['task_id']}")
                return
            conn.execute(
                "INSERT INTO scope_locks (scope_key, task_id, lock_kind, acquired_at) VALUES (?, ?, 'unit', ?)",
                (key, task_id, _utc_now()),
            )

    def release_unit_lock(self, task_id: str, target_unit: str) -> bool:
        """Release unit:<target_unit> iff owned by task_id."""
        with self._tx() as conn:
            cur = conn.execute("DELETE FROM scope_locks WHERE scope_key = ? AND task_id = ?", (f"unit:{target_unit}", task_id))
            return cur.rowcount > 0

    def find_task_for_unit(self, target_unit: str) -> dict[str, Any] | None:
        """Resolve the owning task row holding scope_locks['unit:<target_unit>']."""
        with self._tx(write=False) as conn:
            row = conn.execute(
                "SELECT t.* FROM scope_locks s JOIN tasks t ON s.task_id = t.task_id WHERE s.scope_key = ?",
                (f"unit:{target_unit}",),
            ).fetchone()
            return dict(row) if row is not None else None

    def find_crashed_merge_task(self) -> dict[str, Any] | None:
        """Return any task row with non-null pre_merge_main_sha for crash recovery."""
        with self._tx(write=False) as conn:
            row = conn.execute("SELECT * FROM tasks WHERE pre_merge_main_sha IS NOT NULL LIMIT 1").fetchone()
            return dict(row) if row is not None else None

    def record_transition(self, task_id: str, edge: Transition) -> int:
        """Append a state transition row with serialized guard_snapshot_json."""
        snap = json.dumps(edge.guard_snapshot or {}, sort_keys=True)
        with self._tx() as conn:
            cur = conn.execute(
                "INSERT INTO transitions (task_id, from_state, to_state, exit_code, guard_snapshot_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (task_id, edge.from_state, edge.to_state, edge.exit_code, snap, _utc_now()),
            )
            return int(cur.lastrowid or 0)

    def advance_task(self, task_id: str, edge: Transition) -> None:
        """Persist the transition and task state atomically."""
        snapshot = json.dumps(edge.guard_snapshot or {}, sort_keys=True)
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if row is None or row["state"] != edge.from_state:
                raise ScopeLockConflictError(f"Task {task_id} no longer at {edge.from_state}")
            updates = {**dict(row), "state": edge.to_state}
            if edge.to_state not in {"CIRCUIT_OPEN", "TAMPER_ABORT", "DONE", "ABORTED"}:
                updates["last_active_state"] = edge.to_state
            conn.execute(UPDATE_TASK_SQL, updates)
            conn.execute(
                "INSERT INTO transitions (task_id, from_state, to_state, exit_code, guard_snapshot_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (task_id, edge.from_state, edge.to_state, edge.exit_code, snapshot, _utc_now()),
            )

    def list_transitions(self, task_id: str) -> list[dict[str, Any]]:
        """List transitions for task_id ordered by id ascending."""
        with self._tx(write=False) as conn:
            rows = conn.execute("SELECT * FROM transitions WHERE task_id = ? ORDER BY id ASC", (task_id,)).fetchall()
            return [dict(r) for r in rows]
