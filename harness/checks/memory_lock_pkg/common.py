"""Shared constants, hashing, actor resolution, and ledger-reading helpers."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from harness.checks.freeze_lock import sha256_file_normalized
from harness.state import approvals_path

VALID_ARTIFACT_TYPES = (
    "spec",
    "architecture",
    "design",
    "adr",
    "feature",
    "task",
    "harness",
)
ADR_TITLE_RE = re.compile(r"^#\s+ADR-\d+:\s*.*$", re.MULTILINE)
ADR_STATUS_LINE_RE = re.compile(r"^##\s+Status\s*\n+([^\n]+)", re.MULTILINE)


def _reject_agent_env(action: str) -> None:
    if os.environ.get("ODOO_HARNESS_AGENT") == "1":
        raise ValueError(
            f"Human-only gate: {action} is blocked when ODOO_HARNESS_AGENT=1."
        )


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _rel_posix(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix().replace("\\", "/")


def _sha256_file(path: Path) -> str:
    return sha256_file_normalized(path)


def _normalized_text_hash(text: str) -> str:
    collapsed = " ".join(text.lower().split())
    return hashlib.sha256(collapsed.encode("utf-8")).hexdigest().lower()


def _adr_body_hash(text: str) -> str:
    cleaned = ADR_TITLE_RE.sub("", text)
    cleaned = ADR_STATUS_LINE_RE.sub("## Status\n", cleaned)
    return _normalized_text_hash(cleaned)


def resolve_github_actor(
    explicit_by: str | None = None,
    repo_root: Path | None = None,
) -> str:
    """Resolve interacting human's GitHub username (explicit -> GITHUB_ACTOR -> gh -> git)."""
    if explicit_by and explicit_by.strip():
        return explicit_by.strip().lstrip("@")

    env_actor = os.environ.get("GITHUB_ACTOR", "").strip()
    if env_actor:
        return env_actor.lstrip("@")

    cwd = str((repo_root or Path.cwd()).resolve())
    try:
        proc = subprocess.run(
            ["gh", "api", "user", "--jq", ".login"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        proc = None
    if proc is not None and proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout.strip().lstrip("@")

    try:
        proc = subprocess.run(
            ["git", "config", "user.name"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        proc = None
    if proc is not None and proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout.strip()

    raise ValueError(
        "Unable to determine GitHub actor. Pass `--by <github_username>`, "
        "set GITHUB_ACTOR, or authenticate with `gh auth login`."
    )


def load_approvals(repo_root: Path) -> list[dict[str, Any]]:
    """Load all hash-chained approval records from project/approvals.jsonl."""
    path = approvals_path(repo_root)
    if not path.is_file():
        return []
    records: list[dict[str, Any]] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if line:
            records.append(json.loads(line))
    return records


def _latest_by_key(records: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for rec in records:
        key = (str(rec.get("artifact_type", "")), str(rec.get("artifact_id", "")))
        latest[key] = rec
    return latest


def _write_lock_file(
    path: Path,
    *,
    header_meta: dict[str, Any],
    entries: list[tuple[str, str]],
) -> None:
    lines = [
        f"# approved_by: {header_meta['approved_by']}",
        f"# approved_at_utc: {header_meta['approved_at_utc']}",
    ]
    for key in ("kind", "version", "bundle_sha256"):
        if key in header_meta and header_meta[key] is not None:
            lines.append(f"# {key}: {header_meta[key]}")
    for digest, rel_key in sorted(entries, key=lambda item: item[1]):
        lines.append(f"{digest}  {rel_key}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
