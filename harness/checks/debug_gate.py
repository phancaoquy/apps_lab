"""Deterministic AC-mapped bug debugging gate (.harness/debug/<bug_id>.json)."""

from __future__ import annotations

import hashlib
import json
import shlex
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness.checks.impact_graph import ImpactOptions, analyze_impact


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _debug_dir(root: Path) -> Path:
    return root / ".harness" / "debug"


def _session_path(root: Path, bug_id: str) -> Path:
    clean = bug_id.strip()
    if not clean or "/" in clean or "\\" in clean or ".." in clean:
        raise ValueError(f"Invalid bug_id {bug_id!r}.")
    return _debug_dir(root) / f"{clean}.json"


def _load_session(root: Path, bug_id: str) -> dict[str, Any]:
    path = _session_path(root, bug_id)
    if not path.is_file():
        raise ValueError(f"Debug session {bug_id!r} not found under .harness/debug/.")
    return json.loads(path.read_text(encoding="utf-8"))


def _save_session(root: Path, data: dict[str, Any]) -> Path:
    path = _session_path(root, str(data["bug_id"]))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def _run_repro_command(root: Path, cmd: str) -> tuple[int, str]:
    tokens = shlex.split(cmd, posix=True)
    if not tokens:
        raise ValueError("Reproduction command must be non-empty.")
    proc = subprocess.run(
        tokens,
        cwd=str(root),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    combined = (proc.stdout + "\n" + proc.stderr).strip()
    return proc.returncode, combined


def debug_start(
    root: Path,
    bug_id: str,
    *,
    module: str,
    details: tuple[list[str], str],
) -> dict[str, Any]:
    """Initialize a debug session requiring RED reproduction before prod edits."""
    ac_ids, symptom = details
    clean_sym = symptom.strip()
    if not clean_sym:
        raise ValueError("Symptom description must be non-empty.")
    clean_acs = [a.strip() for a in ac_ids if a.strip()]
    if not clean_acs:
        raise ValueError("At least one target AC-XX ID is required.")
    now = _utc_now()
    data: dict[str, Any] = {
        "bug_id": bug_id.strip(),
        "module": module.strip(),
        "ac_ids": clean_acs,
        "symptom": clean_sym,
        "status": "OPEN",
        "repro_cmd": None,
        "red_exit_code": None,
        "red_output_sha256": None,
        "red_excerpt": None,
        "root_cause": None,
        "fix_plan": None,
        "impact_summary": None,
        "green_exit_code": None,
        "created_utc": now,
        "updated_utc": now,
    }
    _save_session(root, data)
    return data


def debug_repro(root: Path, bug_id: str, *, cmd: str) -> dict[str, Any]:
    """Run repro_cmd on unpatched code and require non-zero RED failure."""
    data = _load_session(root, bug_id)
    rc, output = _run_repro_command(root, cmd)
    if rc == 0:
        raise ValueError(
            f"Reproduction command exited 0 (did not reproduce bug): {cmd!r}. "
            "Write a failing minimal test/command first."
        )
    digest = hashlib.sha256(output.encode("utf-8", errors="replace")).hexdigest()[:16]
    data["repro_cmd"] = cmd
    data["red_exit_code"] = rc
    data["red_output_sha256"] = digest
    data["red_excerpt"] = output[-400:]
    data["status"] = "RED_CONFIRMED"
    data["updated_utc"] = _utc_now()
    _save_session(root, data)
    return data


def debug_propose(
    root: Path,
    bug_id: str,
    *,
    root_cause: str,
    fix_plan: str,
) -> dict[str, Any]:
    """Record root cause & AC-aligned fix plan, unlocking production edits."""
    data = _load_session(root, bug_id)
    if data.get("status") not in {"RED_CONFIRMED", "READY_TO_FIX"}:
        raise ValueError(
            f"Cannot propose fix for {bug_id!r} in status {data.get('status')!r}; "
            "run `odoo-harness debug repro` first to confirm RED failure."
        )
    if not root_cause.strip() or not fix_plan.strip():
        raise ValueError("Both --root-cause and --fix-plan must be non-empty.")
    impact = analyze_impact(root, ImpactOptions(module=str(data["module"])))
    data["root_cause"] = root_cause.strip()
    data["fix_plan"] = fix_plan.strip()
    data["impact_summary"] = {
        "scope_tier": impact.scope_tier,
        "affected_modules": impact.affected_modules,
        "required_gates": impact.required_gates,
    }
    data["status"] = "READY_TO_FIX"
    data["updated_utc"] = _utc_now()
    _save_session(root, data)
    return data


def debug_verify(root: Path, bug_id: str) -> dict[str, Any]:
    """Verify repro_cmd now passes GREEN and mark debug session RESOLVED."""
    data = _load_session(root, bug_id)
    if data.get("status") != "READY_TO_FIX":
        raise ValueError(
            f"Cannot verify {bug_id!r} in status {data.get('status')!r}; "
            "expected READY_TO_FIX."
        )
    cmd = str(data.get("repro_cmd") or "").strip()
    if not cmd:
        raise ValueError(f"Debug session {bug_id!r} is missing repro_cmd.")
    rc, output = _run_repro_command(root, cmd)
    if rc != 0:
        raise ValueError(
            f"Debug fix check failed (exit={rc}) for {bug_id!r}:\n{output[-400:]}"
        )
    data["green_exit_code"] = 0
    data["status"] = "RESOLVED"
    data["updated_utc"] = _utc_now()
    _save_session(root, data)
    return data


def list_debug_sessions(
    root: Path,
    *,
    active_only: bool = False,
) -> list[dict[str, Any]]:
    """Return tracked debug sessions from .harness/debug/."""
    folder = _debug_dir(root)
    if not folder.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for path in sorted(folder.glob("*.json")):
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(obj, dict):
            if active_only and obj.get("status") == "RESOLVED":
                continue
            items.append(obj)
    return items
