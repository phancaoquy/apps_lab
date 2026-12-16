"""Lean Proof-State formatter and Circuit Breaker state tracker."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness.config import load_harness_config
from harness.runner import GateResult

RULE_LINE_RE = re.compile(
    r"^(?P<loc>[^:\n]+:\d+(?::\d+)?):\s*(?:\[(?P<rule>[^\]]+)\]\s*)?(?P<msg>.+)$"
)
RUFF_LOC_RE = re.compile(r"^\s*-->\s*([^:\n]+:\d+:\d+)")
AC_HINT_RE = re.compile(r"\b(AC-\d+)\b")


def _circuit_file(root: Path) -> Path:
    return root / ".harness" / "circuit_state.json"


def _load_circuit_state(root: Path) -> dict[str, dict[str, Any]]:
    path = _circuit_file(root)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_circuit_state(root: Path, state: dict[str, dict[str, Any]]) -> None:
    path = _circuit_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def _max_retries(root: Path) -> int:
    cfg = load_harness_config(root)
    return int(cfg.get("inner_loop", {}).get("circuit_breaker_max_retries", 3))


def record_goal_outcome(
    root: Path,
    *,
    scope_key: str,
    passed: bool,
    goal_key: str,
) -> dict[str, Any]:
    """Update consecutive failure count and open circuit on repeated same-goal fails."""
    limit = _max_retries(root)
    state = _load_circuit_state(root)
    now = datetime.now(UTC).replace(microsecond=0).isoformat()
    if passed:
        entry = {
            "scope_key": scope_key,
            "goal_key": "",
            "attempts": 0,
            "max_attempts": limit,
            "status": "CLOSED",
            "updated_utc": now,
        }
        state[scope_key] = entry
        _save_circuit_state(root, state)
        return entry

    prev = state.get(scope_key, {})
    same_goal = prev.get("goal_key") == goal_key and bool(goal_key)
    attempts = int(prev.get("attempts", 0)) + 1 if same_goal else 1
    status = "CIRCUIT_OPEN" if attempts >= limit else "CLOSED"
    entry = {
        "scope_key": scope_key,
        "goal_key": goal_key,
        "attempts": attempts,
        "max_attempts": limit,
        "status": status,
        "updated_utc": now,
    }
    state[scope_key] = entry
    _save_circuit_state(root, state)
    return entry


def get_open_circuits(root: Path) -> list[dict[str, Any]]:
    """Return any scopes currently in CIRCUIT_OPEN state."""
    state = _load_circuit_state(root)
    return [
        val
        for val in state.values()
        if isinstance(val, dict) and val.get("status") == "CIRCUIT_OPEN"
    ]


def _extract_first_failure(gate: GateResult) -> dict[str, Any]:
    raw = (gate.stdout or gate.stderr or "").strip()
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    first_line = lines[0] if lines else f"Gate '{gate.name}' failed."
    location = gate.name
    rule_id = gate.name
    msg = first_line[:240]

    for ln in lines[:6]:
        m_rule = RULE_LINE_RE.match(ln)
        if m_rule:
            location = m_rule.group("loc")
            rule_id = m_rule.group("rule") or gate.name
            msg = m_rule.group("msg")[:240]
            break
        m_ruff = RUFF_LOC_RE.match(ln)
        if m_ruff:
            location = m_ruff.group(1)

    ac_match = AC_HINT_RE.search(raw)
    return {
        "gate": gate.name,
        "rule_id": rule_id,
        "ac_id": ac_match.group(1) if ac_match else None,
        "location": location,
        "message": msg,
        "hint": f"Fix only '{rule_id}' at {location} then re-run verify.",
    }


def build_proof_state(
    results: list[GateResult],
    *,
    scope_key: str,
    circuit: dict[str, Any] | None = None,
    ac_id: str | None = None,
) -> dict[str, Any]:
    """Compress GateResults into Lean-style single active_goal Proof State JSON."""
    passed_cnt = sum(1 for g in results if g.passed and not g.skipped)
    skipped_cnt = sum(1 for g in results if g.skipped)
    failed = [g for g in results if not g.passed]
    total_cnt = len(results)

    if not failed:
        return {
            "status": "PASS",
            "scope": scope_key,
            "progress": {
                "passed": passed_cnt,
                "failed": 0,
                "skipped": skipped_cnt,
                "total": total_cnt,
            },
            "remaining_goals": 0,
            "active_goal": None,
            "circuit": circuit or {"attempts": 0, "status": "CLOSED"},
        }

    goal = _extract_first_failure(failed[0])
    if ac_id and not goal.get("ac_id"):
        goal["ac_id"] = ac_id
    circ_status = (circuit or {}).get("status", "CLOSED")
    return {
        "status": "CIRCUIT_OPEN" if circ_status == "CIRCUIT_OPEN" else "FAIL",
        "scope": scope_key,
        "progress": {
            "passed": passed_cnt,
            "failed": len(failed),
            "skipped": skipped_cnt,
            "total": total_cnt,
        },
        "remaining_goals": len(failed),
        "active_goal": goal,
        "circuit": circuit or {"attempts": 1, "status": "CLOSED"},
    }
