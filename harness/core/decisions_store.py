"""Per-unit append-only waiver/decision store (`docs/02_specs/<unit>/decisions.jsonl`)."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from harness.core.fsm.store import StateStore, resolve_harness_dir

SCHEMAS_DIR = Path(__file__).resolve().parent / "schemas"
DEC_ID_RE = re.compile(r"^DEC-(\d{4})-(\d{3})$")


@dataclass(frozen=True)
class DecisionInput:
    """User-supplied fields when appending a DEC-YYYY-NNN waiver record."""

    waiver_kind: str
    reason: str
    approved_by: str
    scope_file: str | None = None
    scope_target: str | None = None


@dataclass(frozen=True)
class DeprecationSpec:
    """Parameters for deprecating an existing DEC-YYYY-NNN waiver."""

    decision_id: str
    approved_by: str
    task_id: str | None = None


@cache
def _decision_validator() -> Draft202012Validator:
    schema = json.loads((SCHEMAS_DIR / "decisions.v1.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def sha256_file(path: Path) -> str:
    """Return sha256:<hex> digest over exact UTF-8/binary file bytes."""
    return f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"


def _normalize_scope_file(raw_path: str | None) -> str | None:
    if raw_path is None:
        return None
    posix = raw_path.strip().replace("\\", "/")
    if not posix or posix.startswith("/") or ":" in posix or ".." in posix.split("/"):
        raise ValueError(f"Invalid unit-relative scope_file: {raw_path!r}")
    parts = [p for p in posix.split("/") if p not in ("", ".")]
    if not parts:
        raise ValueError(f"Empty scope_file: {raw_path!r}")
    return "/".join(parts)


def validate_decision_record(record: dict[str, Any]) -> None:
    """Validate record strictly against Core decisions.v1.json."""
    errors = sorted(_decision_validator().iter_errors(record), key=lambda e: list(e.path))
    if errors:
        raise ValueError("; ".join(f"{'/'.join(map(str, e.path))}: {e.message}" for e in errors))


def _resolve_active_task(repo_root: Path, target_unit: str, task_id: str | None) -> tuple[StateStore | None, dict[str, Any] | None]:
    db_file = resolve_harness_dir(repo_root) / "fsm_state.sqlite3"
    if not db_file.is_file():
        if task_id is not None:
            raise ValueError(f"Unknown task_id (StateStore absent): {task_id}")
        return None, None
    store = StateStore(db_file)
    if task_id is not None:
        task = store.get_task(task_id)
        if task is None:
            raise ValueError(f"Unknown task_id: {task_id}")
        return store, task
    return store, store.find_task_for_unit(target_unit)


def resolve_decisions_path(repo_root: Path, target_unit: str, task_id: str | None = None) -> Path:
    """Resolve per-unit decisions.jsonl via --tid, SQLITE_SCOPE_LOCKS fallback, or repo_root."""
    if not target_unit or "/" in target_unit or "\\" in target_unit or ".." in target_unit:
        raise ValueError(f"Invalid target_unit: {target_unit!r}")
    _, task = _resolve_active_task(repo_root, target_unit, task_id)
    base_root = Path(str(task["worktree_path"])).resolve() if task and task.get("worktree_path") else repo_root.resolve()
    return base_root / "docs" / "02_specs" / target_unit / "decisions.jsonl"


def _load_raw_records(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        validate_decision_record(rec)
        records.append(rec)
    return records


def read_decisions(
    repo_root: Path,
    target_unit: str,
    *,
    task_id: str | None = None,
    include_deprecated: bool = False,
) -> list[dict[str, Any]]:
    """Read active (or full append-only) DEC-YYYY-NNN records for target_unit."""
    path = resolve_decisions_path(repo_root, target_unit, task_id=task_id)
    raw = _load_raw_records(path)
    if include_deprecated:
        return raw
    latest: dict[str, dict[str, Any]] = {}
    for rec in raw:
        latest[str(rec["decision_id"])] = rec
    return [r for r in latest.values() if r.get("status") == "active"]


def _sync_task_digest(store: StateStore | None, task: dict[str, Any] | None, path: Path) -> None:
    if store is not None and task is not None:
        store.update_task(str(task["task_id"]), decisions_sha256=sha256_file(path))


def _next_decision_id(records: list[dict[str, Any]], year: int) -> str:
    prefix = f"DEC-{year}-"
    seq = 0
    for rec in records:
        m = DEC_ID_RE.match(str(rec.get("decision_id", "")))
        if m and int(m.group(1)) == year:
            seq = max(seq, int(m.group(2)))
    return f"{prefix}{seq + 1:03d}"


def append_decision(
    repo_root: Path,
    target_unit: str,
    entry: DecisionInput,
    *,
    task_id: str | None = None,
) -> dict[str, Any]:
    """Validate and append one new active DEC-YYYY-NNN record, syncing SQLITE_TASKS.decisions_sha256."""
    store, task = _resolve_active_task(repo_root, target_unit, task_id)
    path = resolve_decisions_path(repo_root, target_unit, task_id=task_id)
    existing = _load_raw_records(path)
    now = datetime.now(UTC).replace(microsecond=0)
    record: dict[str, Any] = {
        "schema_version": 1,
        "decision_id": _next_decision_id(existing, now.year),
        "target_unit": target_unit,
        "scope_file": _normalize_scope_file(entry.scope_file),
        "scope_target": entry.scope_target.strip() if entry.scope_target else None,
        "waiver_kind": entry.waiver_kind.strip(),
        "reason": entry.reason.strip(),
        "approved_by": entry.approved_by.strip(),
        "status": "active",
        "created_at": now.isoformat().replace("+00:00", "Z"),
    }
    validate_decision_record(record)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")
    _sync_task_digest(store, task, path)
    return record


def deprecate_decision(repo_root: Path, target_unit: str, spec: DeprecationSpec) -> dict[str, Any]:
    """Append a status='deprecated' record for decision_id and sync SQLITE_TASKS.decisions_sha256."""
    store, task = _resolve_active_task(repo_root, target_unit, spec.task_id)
    path = resolve_decisions_path(repo_root, target_unit, task_id=spec.task_id)
    existing = _load_raw_records(path)
    prior = next((r for r in reversed(existing) if r.get("decision_id") == spec.decision_id), None)
    if prior is None:
        raise KeyError(f"Decision not found in {target_unit}: {spec.decision_id}")
    updated: dict[str, Any] = {
        **prior,
        "approved_by": spec.approved_by.strip(),
        "status": "deprecated",
        "created_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    }
    validate_decision_record(updated)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(updated, sort_keys=True) + "\n")
    _sync_task_digest(store, task, path)
    return updated
