"""Sync AADR-06 proof, ACs, and contained media into the Agentic Dashboard SQLite DB."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness.core.slp_data_dir import (
    SlpDbOpenError,
    open_slp_database,
    resolve_slp_data_dir,
)

DEFAULT_MODULES = "live-board,slp,final-review"
DEFAULT_PORT = 5390
MEDIA_TYPES: dict[str, tuple[str, str]] = {
    ".png": ("image", "image/png"),
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".webp": ("image", "image/webp"),
    ".webm": ("video", "video/webm"),
    ".mp4": ("video", "video/mp4"),
}
AC_PATTERN = re.compile(r"(?<![A-Za-z0-9])(AC-\d+)(?![A-Za-z0-9])", re.IGNORECASE)
SAFE_ID_RE = re.compile(r"[^a-zA-Z0-9_-]+")
SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS assignments (
  id TEXT PRIMARY KEY,
  workspace_path TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL,
  objective TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'ACTIVE'
    CHECK (status IN ('ACTIVE','ACCEPTED','PAUSED','CANCELLED')),
  pattern TEXT NOT NULL DEFAULT 'network'
    CHECK (pattern IN ('loop','chain','network','graph')),
  brief_revision INTEGER NOT NULL DEFAULT 1,
  constraints_json TEXT NOT NULL DEFAULT '[]',
  acceptance_criteria_json TEXT NOT NULL DEFAULT '[]',
  unknowns_json TEXT NOT NULL DEFAULT '[]',
  owner_role TEXT NOT NULL DEFAULT 'lead',
  owner_conversation_id TEXT,
  handoff_offer_json TEXT,
  handoff_history_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS observations (
  id TEXT PRIMARY KEY,
  assignment_id TEXT NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
  task_id TEXT,
  command TEXT NOT NULL,
  exit_code INTEGER NOT NULL,
  output_excerpt TEXT NOT NULL DEFAULT '',
  git_head TEXT,
  git_diff_stat TEXT,
  source_ref TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS graph_nodes (
  id TEXT PRIMARY KEY,
  assignment_id TEXT NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
  node_type TEXT NOT NULL
    CHECK (node_type IN ('Entity','Claim','Source','Artifact','Run')),
  canonical_key TEXT NOT NULL,
  label TEXT NOT NULL,
  payload_json TEXT NOT NULL DEFAULT '{}',
  confidence REAL NOT NULL DEFAULT 1.0,
  version INTEGER NOT NULL DEFAULT 1,
  active INTEGER NOT NULL DEFAULT 1,
  source_node_id TEXT,
  author_role TEXT NOT NULL DEFAULT 'lead',
  conversation_id TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS media_artifacts (
  id TEXT PRIMARY KEY,
  assignment_id TEXT NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
  task_id TEXT,
  ac_key TEXT,
  kind TEXT NOT NULL CHECK (kind IN ('image','video')),
  mime_type TEXT NOT NULL,
  file_path TEXT NOT NULL,
  caption TEXT NOT NULL DEFAULT '',
  sha256 TEXT NOT NULL DEFAULT '',
  byte_size INTEGER NOT NULL DEFAULT 0,
  metadata_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS manual_checks (
  id TEXT PRIMARY KEY,
  assignment_id TEXT NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
  ac_key TEXT NOT NULL,
  label TEXT NOT NULL,
  verdict TEXT NOT NULL DEFAULT 'PENDING'
    CHECK (verdict IN ('PENDING','PASS','FAIL','SKIPPED')),
  notes TEXT NOT NULL DEFAULT '',
  reviewer TEXT NOT NULL DEFAULT 'human',
  brief_revision INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL,
  UNIQUE(assignment_id, ac_key)
);

CREATE INDEX IF NOT EXISTS idx_observations_assignment
  ON observations(assignment_id, task_id);
CREATE INDEX IF NOT EXISTS idx_nodes_lookup
  ON graph_nodes(assignment_id, node_type, canonical_key, active);
CREATE INDEX IF NOT EXISTS idx_media_assignment
  ON media_artifacts(assignment_id, ac_key);
CREATE INDEX IF NOT EXISTS idx_manual_checks_assignment
  ON manual_checks(assignment_id);
"""


def _normalize_modules(raw: str) -> str:
    parts = [item.strip() for item in raw.split(",") if item.strip()]
    return ",".join(parts) if parts else DEFAULT_MODULES


def _is_valid_port(port: int) -> bool:
    return 1 <= port <= 65535


def _is_safe_segment(raw: str) -> bool:
    return bool(raw) and ".." not in raw and bool(SAFE_SEGMENT_RE.fullmatch(raw))


def _allowed_media_roots(root: Path) -> tuple[Path, ...]:
    allowed: list[Path] = []
    for raw_base in (root / ".harness" / "runs", root / ".harness" / "evidence"):
        if _has_symlink_within(root, raw_base):
            continue
        try:
            resolved_base = raw_base.resolve(strict=False)
        except OSError:
            continue
        if resolved_base != root and resolved_base.is_relative_to(root):
            allowed.append(resolved_base)
    return tuple(allowed)


def _contained_child(root: Path, base: Path, *parts: str) -> Path | None:
    if _has_symlink_within(root, base):
        return None
    try:
        resolved_base = base.resolve(strict=False)
    except OSError:
        return None
    if resolved_base == root or not resolved_base.is_relative_to(root):
        return None
    raw_candidate = base.joinpath(*parts)
    if _has_symlink_within(root, raw_candidate):
        return None
    try:
        candidate = resolved_base.joinpath(*parts).resolve(strict=False)
    except OSError:
        return None
    if (
        candidate == resolved_base
        or not candidate.is_relative_to(resolved_base)
        or not candidate.is_relative_to(root)
    ):
        return None
    return candidate


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _safe_slug(raw: str) -> str:
    cleaned = SAFE_ID_RE.sub("_", raw).strip("_")
    return cleaned or "latest"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _is_link_or_junction(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    return bool(is_junction and is_junction())


def _has_symlink_within(root: Path, candidate: Path) -> bool:
    """Return True if candidate or any parent strictly under root is a link/junction."""
    cur = candidate
    while cur != cur.parent:
        if cur == root:
            return False
        if _is_link_or_junction(cur):
            return True
        cur = cur.parent
    return False


def _validate_media_candidate(root: Path, raw: str | Path) -> Path | None:
    text = str(raw).strip()
    if not text or "\x00" in text:
        return None
    p = Path(text)
    if _is_link_or_junction(p):
        return None
    candidate = p if p.is_absolute() else (root / p)
    if candidate.suffix.lower() not in MEDIA_TYPES:
        return None
    if _has_symlink_within(root, candidate):
        return None
    try:
        resolved = candidate.resolve(strict=False)
    except OSError:
        return None
    allowed_roots = _allowed_media_roots(root)
    if resolved.suffix.lower() not in MEDIA_TYPES or not resolved.is_relative_to(root):
        return None
    if not any(
        resolved != base and resolved.is_relative_to(base) for base in allowed_roots
    ):
        return None
    if not resolved.is_file():
        return None
    return resolved


def _extract_ac_key(text: str) -> str | None:
    match = AC_PATTERN.search(text)
    return match.group(1).upper() if match else None


def _read_acs(root: Path, unit: str) -> tuple[list[tuple[str, str]], dict[str, Any]]:
    if not _is_safe_segment(unit):
        raise ValueError(f"Invalid unit identifier: {unit!r}")
    contract_path = _contained_child(
        root, root / "docs" / "02_specs", unit, "ac_contract.json"
    )
    contract = _load_json(contract_path) if contract_path else None
    contract = contract or {}
    acs: list[tuple[str, str]] = []
    for item in contract.get("acceptance_criteria") or []:
        if not isinstance(item, dict):
            continue
        ac_id = str(item.get("ac_id") or "").strip().upper()
        if not ac_id:
            continue
        desc = str(item.get("description") or ac_id).strip()
        acs.append((ac_id, desc))
    return acs, contract


def _load_proof_candidate(
    root: Path, entry: Path, unit: str, contract_tid: str | None
) -> tuple[float, str, dict[str, Any], Path] | None:
    if not entry.is_dir() or _is_link_or_junction(entry):
        return None
    runs_dir = root / ".harness" / "runs"
    proof_path = _contained_child(root, runs_dir, entry.name, "proof_state.json")
    data = _load_json(proof_path) if proof_path is not None else None
    if data is None or proof_path is None:
        return None
    p_unit = str(data.get("target_unit") or data.get("unit") or "")
    p_tid = str(data.get("task_id") or entry.name)
    if not _is_safe_segment(p_tid):
        return None
    if p_unit == unit or (contract_tid and p_tid == contract_tid):
        return (proof_path.stat().st_mtime, p_tid, data, proof_path)
    return None


def _find_proof_state(
    root: Path, unit: str, tid: str | None, contract_tid: str | None
) -> tuple[str | None, dict[str, Any] | None, Path | None]:
    if tid and not _is_safe_segment(tid):
        raise ValueError(f"Invalid task_id identifier: {tid!r}")
    fallback_tid = tid if tid else contract_tid
    runs_dir = root / ".harness" / "runs"
    if _has_symlink_within(root, runs_dir):
        return fallback_tid, None, None
    try:
        resolved_runs = runs_dir.resolve(strict=False)
    except OSError:
        return fallback_tid, None, None
    if resolved_runs == root or not resolved_runs.is_relative_to(root):
        return fallback_tid, None, None
    if tid:
        proof_path = _contained_child(root, runs_dir, tid, "proof_state.json")
        if proof_path is None:
            return tid, None, None
        return tid, _load_json(proof_path), proof_path if proof_path.is_file() else None
    if not runs_dir.is_dir():
        return contract_tid, None, None

    candidates = [
        item
        for entry in runs_dir.iterdir()
        if (item := _load_proof_candidate(root, entry, unit, contract_tid))
    ]
    if not candidates:
        return contract_tid, None, None
    candidates.sort(key=lambda item: item[0], reverse=True)
    _, best_tid, best_data, best_path = candidates[0]
    return best_tid, best_data, best_path


def _collect_run_dir_candidates(run_dir: Path) -> list[Path]:
    found: list[Path] = []
    if not run_dir.is_dir() or _is_link_or_junction(run_dir):
        return found
    for dirpath, dirnames, filenames in os.walk(run_dir, followlinks=False):
        base = Path(dirpath)
        kept_dirs: list[str] = []
        for name in sorted(dirnames):
            sub = base / name
            if _is_link_or_junction(sub):
                continue
            kept_dirs.append(name)
        dirnames[:] = kept_dirs
        for name in sorted(filenames):
            file_path = base / name
            if (
                not _is_link_or_junction(file_path)
                and file_path.suffix.lower() in MEDIA_TYPES
            ):
                found.append(file_path)
    return found


def _discover_media(
    root: Path, tid: str | None, proof: dict[str, Any] | None
) -> tuple[list[dict[str, Any]], int]:
    raw_entries: list[str] = []
    qp = (proof or {}).get("quantitative_proof") or {}
    ui = qp.get("ui_ux_metrics") if isinstance(qp, dict) else None
    if isinstance(ui, dict):
        for shot in ui.get("screenshots") or []:
            raw_entries.append(str(shot))
    if tid and _is_safe_segment(tid):
        run_dir = _contained_child(root, root / ".harness" / "runs", tid)
        if run_dir is not None:
            for path in _collect_run_dir_candidates(run_dir):
                raw_entries.append(str(path))

    seen_raw: set[str] = set()
    seen_resolved: set[Path] = set()
    items: list[dict[str, Any]] = []
    rejected = 0
    for raw in raw_entries:
        norm_key = raw.strip()
        if not norm_key or norm_key in seen_raw:
            continue
        seen_raw.add(norm_key)
        resolved = _validate_media_candidate(root, norm_key)
        if resolved is None:
            rejected += 1
            continue
        if resolved in seen_resolved:
            continue
        seen_resolved.add(resolved)
        kind, mime_type = MEDIA_TYPES[resolved.suffix.lower()]
        items.append(
            {
                "file_path": resolved.as_posix(),
                "kind": kind,
                "mime_type": mime_type,
                "sha256": _sha256_file(resolved),
                "byte_size": resolved.stat().st_size,
                "caption": resolved.name,
                "ac_key": _extract_ac_key(resolved.name),
                "rel_path": resolved.relative_to(root).as_posix(),
            }
        )
    return items, rejected


def _open_db(data_dir: Path) -> tuple[sqlite3.Connection, Path]:
    return open_slp_database(data_dir, SCHEMA_SQL, busy_timeout_ms=5000)


def _upsert_assignment(
    conn: sqlite3.Connection,
    meta: dict[str, Any],
) -> str:
    root: Path = meta["root"]
    unit: str = meta["unit"]
    task_id: str | None = meta["task_id"]
    acs: list[tuple[str, str]] = meta["acs"]
    now = _now_iso()
    workspace_posix = root.as_posix()
    key_material = json.dumps(
        [workspace_posix.lower(), unit, task_id or ""], separators=(",", ":")
    ).encode("utf-8")
    key_hash = _sha256_bytes(key_material)[:12]
    title = f"Final Review: {unit}" + (f" ({task_id})" if task_id else "")
    det_id = f"asgn_hr_{key_hash}_{_safe_slug(unit)}_{_safe_slug(task_id or 'latest')}"
    ac_strings = [f"{ac_id}: {desc}" for ac_id, desc in acs]
    objective = f"Human AADR-06 final review for {unit}"
    row = conn.execute(
        "SELECT id FROM assignments "
        r"WHERE LOWER(REPLACE(workspace_path, '\', '/')) = LOWER(?) AND title = ?",
        (workspace_posix, title),
    ).fetchone()
    if row is not None:
        assignment_id = str(row["id"])
        conn.execute(
            """
            UPDATE assignments
            SET workspace_path = ?, objective = ?,
                acceptance_criteria_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (workspace_posix, objective, json.dumps(ac_strings), now, assignment_id),
        )
        return assignment_id

    conn.execute(
        """
        INSERT INTO assignments (
          id, workspace_path, title, objective, status, pattern,
          acceptance_criteria_json, owner_role, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 'ACTIVE', 'network', ?, 'lead', ?, ?)
        """,
        (det_id, workspace_posix, title, objective, json.dumps(ac_strings), now, now),
    )
    return det_id


def _sync_manual_checks(
    conn: sqlite3.Connection, assignment_id: str, acs: list[tuple[str, str]]
) -> int:
    now = _now_iso()
    for ac_id, desc in acs:
        mc_id = f"mc_{_sha256_bytes(f'{assignment_id}:{ac_id}'.encode())[:12]}"
        conn.execute(
            """
            INSERT OR IGNORE INTO manual_checks (
              id, assignment_id, ac_key, label, verdict, notes,
              reviewer, brief_revision, updated_at
            ) VALUES (?, ?, ?, ?, 'PENDING', '', 'human', 1, ?)
            """,
            (mc_id, assignment_id, ac_id, desc, now),
        )
    row = conn.execute(
        "SELECT COUNT(*) FROM manual_checks WHERE assignment_id = ?",
        (assignment_id,),
    ).fetchone()
    return int(row[0]) if row else 0


def _update_media_row(
    conn: sqlite3.Connection,
    existing_id: str,
    task_id: str | None,
    item: dict[str, Any],
) -> None:
    conn.execute(
        """
        UPDATE media_artifacts
        SET task_id = ?, ac_key = ?, kind = ?, mime_type = ?,
            caption = ?, sha256 = ?, byte_size = ?, metadata_json = ?
        WHERE id = ?
        """,
        (
            task_id,
            item["ac_key"],
            item["kind"],
            item["mime_type"],
            item["caption"],
            item["sha256"],
            item["byte_size"],
            json.dumps({"rel_path": item["rel_path"]}),
            existing_id,
        ),
    )


def _insert_media_row(
    conn: sqlite3.Connection,
    assignment_id: str,
    task_id: str | None,
    item: dict[str, Any],
) -> str:
    fp, sha = item["file_path"], item["sha256"]
    med_id = f"med_{_sha256_bytes(f'{assignment_id}:{fp}:{sha}'.encode())[:12]}"
    conn.execute(
        """
        INSERT INTO media_artifacts (
          id, assignment_id, task_id, ac_key, kind, mime_type,
          file_path, caption, sha256, byte_size, metadata_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            med_id,
            assignment_id,
            task_id,
            item["ac_key"],
            item["kind"],
            item["mime_type"],
            fp,
            item["caption"],
            sha,
            item["byte_size"],
            json.dumps({"rel_path": item["rel_path"]}),
            _now_iso(),
        ),
    )
    return med_id


def _sync_media(
    conn: sqlite3.Connection,
    assignment_id: str,
    task_id: str | None,
    media_items: list[dict[str, Any]],
) -> int:
    existing = conn.execute(
        "SELECT id, file_path, sha256 FROM media_artifacts WHERE assignment_id = ?",
        (assignment_id,),
    ).fetchall()
    by_path: dict[str, tuple[str, str]] = {
        str(r["file_path"]).replace("\\", "/"): (str(r["id"]), str(r["sha256"] or ""))
        for r in existing
    }
    for item in media_items:
        fp, sha = item["file_path"], item["sha256"]
        if fp in by_path:
            existing_id, existing_sha = by_path[fp]
            if sha and sha != existing_sha:
                _update_media_row(conn, existing_id, task_id, item)
                by_path[fp] = (existing_id, sha)
    seen_hashes = {sha for _, sha in by_path.values() if sha}
    for item in media_items:
        fp, sha = item["file_path"], item["sha256"]
        if fp in by_path or (sha and sha in seen_hashes):
            continue
        med_id = _insert_media_row(conn, assignment_id, task_id, item)
        by_path[fp] = (med_id, sha)
        if sha:
            seen_hashes.add(sha)
    row = conn.execute(
        "SELECT COUNT(*) FROM media_artifacts WHERE assignment_id = ?",
        (assignment_id,),
    ).fetchone()
    return int(row[0]) if row else 0


def _sync_observation(
    conn: sqlite3.Connection,
    assignment_id: str,
    unit: str,
    obs_input: dict[str, Any],
) -> None:
    source_ref = obs_input["source_ref"]
    excerpt = obs_input["excerpt"][:4000]
    exit_code = int(obs_input["exit_code"])
    excerpt_sha = _sha256_bytes(excerpt.encode())
    obs_key = f"{assignment_id}:{source_ref}:{exit_code}:{excerpt_sha}"
    obs_id = f"obs_{_sha256_bytes(obs_key.encode())[:12]}"
    conn.execute(
        """
        INSERT OR IGNORE INTO observations (
          id, assignment_id, task_id, command, exit_code,
          output_excerpt, git_head, source_ref, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            obs_id,
            assignment_id,
            obs_input.get("task_id"),
            f"odoo-harness verify {unit}",
            exit_code,
            excerpt,
            obs_input.get("commit_sha"),
            source_ref,
            _now_iso(),
        ),
    )


def _upsert_aadr06_node(
    conn: sqlite3.Connection,
    assignment_id: str,
    unit: str,
    payload: dict[str, Any],
) -> None:
    label = f"AADR-06 Review Context ({unit})"
    row = conn.execute(
        """
        SELECT id FROM graph_nodes
        WHERE assignment_id = ? AND node_type = 'Artifact'
          AND canonical_key = 'harness:aadr06' AND active = 1
        """,
        (assignment_id,),
    ).fetchone()
    if row is not None:
        conn.execute(
            "UPDATE graph_nodes SET label = ?, payload_json = ? WHERE id = ?",
            (label, json.dumps(payload), str(row["id"])),
        )
        return
    node_id = f"gn_{_sha256_bytes(f'{assignment_id}:harness:aadr06'.encode())[:12]}"
    conn.execute(
        """
        INSERT INTO graph_nodes (
          id, assignment_id, node_type, canonical_key, label, payload_json,
          confidence, version, active, author_role, created_at
        ) VALUES (?, ?, 'Artifact', 'harness:aadr06', ?, ?, 1.0, 1, 1, 'lead', ?)
        """,
        (node_id, assignment_id, label, json.dumps(payload), _now_iso()),
    )


def _resolve_slp_dir(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_dir = os.environ.get("SLP_GRAPH_PLUGIN_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return (Path.home() / ".gemini" / "config" / "plugins" / "slp-graph").resolve()


def _build_commands(unit: str, tid: str) -> tuple[str, str]:
    approve_cmd = (
        f"uv run odoo-harness review decide {unit} --tid {tid} "
        "--decision APPROVED --release-approved --sign-key <path>"
    )
    reject_cmd = (
        f"uv run odoo-harness review decide {unit} --tid {tid} "
        '--decision REJECTED --feedback "<reason>" --sign-key <path>'
    )
    return approve_cmd, reject_cmd


def _observation_from_inputs(
    root: Path,
    tid: str | None,
    proof_info: tuple[dict[str, Any] | None, Path | None],
    evidence_path: Path | None,
) -> dict[str, Any] | None:
    proof, proof_path = proof_info
    if proof is not None and proof_path is not None:
        status = str(proof.get("status") or "UNKNOWN")
        return {
            "task_id": tid,
            "commit_sha": proof.get("commit_sha"),
            "exit_code": 0 if status == "PROVED" else 1,
            "source_ref": proof_path.relative_to(root).as_posix(),
            "excerpt": json.dumps(proof, indent=2),
        }
    if evidence_path is not None and evidence_path.is_file():
        text = evidence_path.read_text(encoding="utf-8", errors="replace")
        passed = "Overall Status**: PASS" in text
        return {
            "task_id": tid,
            "commit_sha": None,
            "exit_code": 0 if passed else 1,
            "source_ref": evidence_path.relative_to(root).as_posix(),
            "excerpt": text,
        }
    return None


def _report_path(root: Path, tid: str | None, evidence_path: Path | None) -> str | None:
    if tid and _is_safe_segment(tid):
        rr = _contained_child(root, root / ".harness" / "runs", tid, "REVIEW_REPORT.md")
        if rr is not None and rr.is_file():
            return rr.relative_to(root).as_posix()
    if evidence_path is not None and evidence_path.is_file():
        return evidence_path.relative_to(root).as_posix()
    return None


def _raise_write_error(
    data_dir: Path, db_path: Path, exc: PermissionError | sqlite3.Error
) -> None:
    code = (
        "DATA_DIR_NOT_WRITABLE"
        if isinstance(exc, PermissionError)
        else "SQLITE_OPEN_FAILED"
    )
    raise SlpDbOpenError(
        code,
        data_dir=data_dir,
        reason=f"SQLite write failed for {db_path}: {exc}",
        hint=(
            "Retry with --data-dir <writable_path> or set "
            "SLP_GRAPH_DATA_DIR=<writable_path>."
        ),
    ) from exc


def _persist_review_sync(
    conn: sqlite3.Connection,
    sync_ctx: dict[str, Any],
) -> tuple[str, int, int]:
    with conn:
        assignment_id = _upsert_assignment(
            conn,
            {
                "root": sync_ctx["root"],
                "unit": sync_ctx["unit"],
                "task_id": sync_ctx["tid"],
                "acs": sync_ctx["acs"],
            },
        )
        ac_count = _sync_manual_checks(conn, assignment_id, sync_ctx["acs"])
        media_count = _sync_media(
            conn, assignment_id, sync_ctx["tid"], sync_ctx["media_items"]
        )
        obs = sync_ctx["obs"]
        if obs is not None:
            _sync_observation(conn, assignment_id, sync_ctx["unit"], obs)
        _upsert_aadr06_node(conn, assignment_id, sync_ctx["unit"], sync_ctx["payload"])
    return assignment_id, ac_count, media_count


def sync_review_data(args: argparse.Namespace) -> dict[str, Any]:
    """Read harness artifacts read-only and idempotently sync into slp-graph.db."""
    root = Path(args.root).expanduser().resolve()
    resolved_data = resolve_slp_data_dir(args.data_dir)
    data_dir = resolved_data.path
    unit = str(args.unit).strip()
    if not _is_safe_segment(unit):
        raise ValueError(f"Invalid unit identifier: {unit!r}")
    if args.tid is not None and not _is_safe_segment(str(args.tid).strip()):
        raise ValueError(f"Invalid task_id identifier: {args.tid!r}")

    acs, contract = _read_acs(root, unit)
    raw_contract_tid = str(contract.get("task_id") or "").strip() or None
    contract_tid = (
        raw_contract_tid
        if (raw_contract_tid and _is_safe_segment(raw_contract_tid))
        else None
    )
    req_tid = str(args.tid).strip() if args.tid is not None else None
    tid, proof, proof_path = _find_proof_state(root, unit, req_tid, contract_tid)
    effective_tid = tid or "T-UNKNOWN"
    evidence_path = _contained_child(
        root, root / ".harness" / "evidence", f"latest-{unit}.md"
    )
    media_items, rejected_media = _discover_media(root, tid, proof)
    approve_cmd, reject_cmd = _build_commands(unit, effective_tid)
    payload = {
        "unit": unit,
        "task_id": effective_tid,
        "commit_sha": str((proof or {}).get("commit_sha") or "") or None,
        "proof_status": str((proof or {}).get("status") or "UNKNOWN"),
        "ui_probe_mode": str(
            (contract.get("ui_probe") or {}).get("mode") or "backend_only"
        ),
        "security_changed": bool((proof or {}).get("security_changed", False)),
        "approve_cmd": approve_cmd,
        "reject_cmd": reject_cmd,
        "report_path": _report_path(root, tid, evidence_path),
    }
    obs = _observation_from_inputs(root, tid, (proof, proof_path), evidence_path)

    conn, db_path = _open_db(data_dir)
    try:
        try:
            assignment_id, ac_count, media_count = _persist_review_sync(
                conn,
                {
                    "root": root,
                    "unit": unit,
                    "tid": tid,
                    "acs": acs,
                    "media_items": media_items,
                    "obs": obs,
                    "payload": payload,
                },
            )
        except (PermissionError, sqlite3.Error) as exc:
            _raise_write_error(data_dir, db_path, exc)
    finally:
        conn.close()

    url = (
        f"http://127.0.0.1:{args.port}/?assignment_id={assignment_id}&tab=final-review"
    )
    return {
        "status": "SYNCED",
        "assignment_id": assignment_id,
        "unit": unit,
        "task_id": effective_tid,
        "db_path": str(db_path),
        "data_dir": str(data_dir),
        "data_dir_source": resolved_data.source,
        "url": url,
        "ac_count": ac_count,
        "media_count": media_count,
        "rejected_media_count": rejected_media,
        "approve_cmd": approve_cmd,
        "reject_cmd": reject_cmd,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="odoo-harness review-ui",
        description="Sync AADR-06 proof and media into Agentic Dashboard Final Review",
    )
    parser.add_argument("unit", help="Target unit / Odoo module name")
    parser.add_argument("--tid", default=None, help="Run task ID under .harness/runs/")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--data-dir",
        default=None,
        help=(
            "SQLite data directory "
            "(precedence: --data-dir > SLP_GRAPH_DATA_DIR > "
            "~/.gemini/antigravity/plugin_data/slp-graph > "
            "~/.gemini/slp-graph-data)"
        ),
    )
    parser.add_argument("--slp-plugin-dir", default=None)
    parser.add_argument("--modules", default=DEFAULT_MODULES)
    parser.add_argument("--root", default=str(Path.cwd()))
    parser.add_argument("--sync-only", action="store_true")
    parser.add_argument("--json", action="store_true", dest="as_json")
    return parser


def _emit_error(code: str, message: str, *, as_json: bool, slp_dir: Path) -> int:
    if as_json:
        print(
            json.dumps(
                {
                    "status": "ERROR",
                    "error": code,
                    "message": message,
                    "slp_dir": str(slp_dir),
                },
                indent=2,
            )
        )
    else:
        print(f"{code}: {message}", file=sys.stderr)
    return 1


def _emit_db_error(exc: SlpDbOpenError, *, as_json: bool) -> int:
    if as_json:
        print(json.dumps(exc.to_payload(), indent=2))
    else:
        print(
            f"{exc.code}: {exc.reason}\ndb_path: {exc.db_path}\nhint: {exc.hint}",
            file=sys.stderr,
        )
    return 1


def _preflight_review_args(
    args: argparse.Namespace, slp_dir: Path
) -> tuple[str, str] | None:
    if not _is_valid_port(args.port):
        _emit_error(
            "INVALID_PORT",
            f"Port must be between 1 and 65535 (got {args.port})",
            as_json=args.as_json,
            slp_dir=slp_dir,
        )
        return None
    unit = str(args.unit).strip()
    if not _is_safe_segment(unit):
        _emit_error(
            "INVALID_IDENTIFIER",
            f"Invalid unit identifier: {unit!r}",
            as_json=args.as_json,
            slp_dir=slp_dir,
        )
        return None
    if args.tid is not None and not _is_safe_segment(str(args.tid).strip()):
        _emit_error(
            "INVALID_IDENTIFIER",
            f"Invalid task_id identifier: {args.tid!r}",
            as_json=args.as_json,
            slp_dir=slp_dir,
        )
        return None
    return unit, _normalize_modules(args.modules)


def _check_launch_prereqs(
    args: argparse.Namespace, slp_dir: Path, web_mjs: Path
) -> bool:
    if args.sync_only:
        return True
    if not web_mjs.is_file():
        _emit_error(
            "SLP_PLUGIN_NOT_FOUND",
            f"Missing slp-graph server/web.mjs at {web_mjs}",
            as_json=args.as_json,
            slp_dir=slp_dir,
        )
        return False
    if shutil.which("node") is None:
        _emit_error(
            "NODE_NOT_FOUND",
            "node executable not found on PATH",
            as_json=args.as_json,
            slp_dir=slp_dir,
        )
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for `odoo-harness review-ui`."""
    args = _build_parser().parse_args(argv)
    slp_dir = _resolve_slp_dir(args.slp_plugin_dir)
    parsed = _preflight_review_args(args, slp_dir)
    if parsed is None:
        return 1
    _, modules = parsed
    web_mjs = slp_dir / "server" / "web.mjs"
    if not _check_launch_prereqs(args, slp_dir, web_mjs):
        return 1
    try:
        receipt = sync_review_data(args)
    except ValueError as exc:
        return _emit_error(
            "INVALID_IDENTIFIER",
            str(exc),
            as_json=args.as_json,
            slp_dir=slp_dir,
        )
    except SlpDbOpenError as exc:
        return _emit_db_error(exc, as_json=args.as_json)
    if args.sync_only:
        print(json.dumps(receipt, indent=2))
        return 0

    stream = sys.stderr if args.as_json else sys.stdout
    print(f"{receipt['url']} (preferred port {args.port})", file=stream, flush=True)
    command = [
        "node",
        str(web_mjs),
        "--data-dir",
        receipt["data_dir"],
        "--port",
        str(args.port),
        "--modules",
        modules,
    ]
    try:
        proc = subprocess.run(command, check=False)
    except KeyboardInterrupt:
        return 0
    return int(proc.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
