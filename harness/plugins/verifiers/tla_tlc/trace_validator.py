"""Bidirectional fsm_trace.jsonl validator against 03_orchestrator_fsm.mmd & guard invariants."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

STATE_BLOCK_RE = re.compile(r"^\s*state\s+([A-Za-z0-9_]+)\s*\{\s*$")
CHOICE_RE = re.compile(r"^\s*state\s+([A-Za-z0-9_]+)\s+<<choice>>\s*$")
EDGE_RE = re.compile(r"^\s*(\[\*\]|[A-Za-z0-9_]+)\s*-->\s*(\[\*\]|[A-Za-z0-9_]+)")
POST_HITL1 = {
    "AADR02_DESIGN_GATE", "AADR03_DEP_GATE", "AADR04_DEBUG_GATE", "AADR04_EXEC_LOOP",
    "AADR05_KERNEL_PROOF", "AADR06_WAIT_REVIEW", "AADR08_MERGE_RELEASE", "AADR07_DEPLOY", "DONE",
}
PRE_DEPLOY = {"AADR07_DEPLOY", "DONE"}


def parse_fsm_transitions(mmd_path: Path) -> set[tuple[str, str]]:
    """Parse directed edges from 03_orchestrator_fsm.mmd expanding composites & collapsing <<choice>>."""
    raw: list[tuple[str, str]] = []
    composites: dict[str, set[str]] = {}
    choices: set[str] = set()
    stack: list[str] = []
    for line in mmd_path.read_text(encoding="utf-8").splitlines():
        if cm := CHOICE_RE.match(line):
            choices.add(cm.group(1))
        elif bm := STATE_BLOCK_RE.match(line):
            composites.setdefault(bm.group(1), set())
            stack.append(bm.group(1))
        elif line.strip() == "}" and stack:
            stack.pop()
        elif em := EDGE_RE.match(line):
            src, dst = em.group(1), em.group(2)
            raw.append((src, dst))
            if stack:
                composites[stack[-1]].update(n for n in (src, dst) if n != "[*]")
    expanded: set[tuple[str, str]] = set()
    for src, dst in raw:
        expanded.update((s, d) for s in composites.get(src, {src}) for d in composites.get(dst, {dst}))
    edges = {e for e in expanded if e[0] not in choices and e[1] not in choices}
    for ch in choices:
        ins = [s for s, d in expanded if d == ch]
        outs = [d for s, d in expanded if s == ch]
        edges.update((s, d) for s in ins for d in outs)
    return edges


def _parse_snapshot(row: dict[str, Any]) -> dict[str, Any]:
    raw = row.get("guard_snapshot", row.get("guard_snapshot_json"))
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("Missing or invalid guard_snapshot")


def _check_guard_invariants(row_idx: int, to_state: str, snap: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    if to_state in POST_HITL1 and not snap.get("hitl1_locked"):
        errs.append(f"Row {row_idx}: {to_state} entered without hitl1_locked=true")
    if to_state == "AADR06_WAIT_REVIEW" and not snap.get("proved"):
        errs.append(f"Row {row_idx}: AADR06_WAIT_REVIEW entered without proved=true")
    if to_state == "AADR08_MERGE_RELEASE" and not snap.get("hitl4_w"):
        errs.append(f"Row {row_idx}: AADR08_MERGE_RELEASE entered without hitl4_w")
    if to_state in PRE_DEPLOY:
        ok = (
            snap.get("proved")
            and snap.get("hitl4_w")
            and snap.get("merged_m")
            and snap.get("second_parent_m") == snap.get("hitl4_w")
            and snap.get("unit_diff_wm_empty") is True
        )
        if not ok:
            errs.append(f"Row {row_idx}: Dual-SHA Bridge guard failed entering {to_state}")
    return errs


def _validate_rows(
    lines: list[str], edges: set[tuple[str, str]], allowed_states: set[str]
) -> tuple[list[str], list[dict[str, Any]]]:
    errors: list[str] = []
    rows: list[dict[str, Any]] = []
    task_id: str | None = None
    previous_state: str | None = None
    for idx, line in enumerate(lines, 1):
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"Row {idx}: invalid JSON: {exc.msg}")
            continue
        if not isinstance(row, dict):
            errors.append(f"Row {idx}: trace row must be an object")
            continue
        rows.append(row)
        task_id = _validate_task_id(idx, row, task_id, errors)
        src, dst = str(row.get("from_state", "")), str(row.get("to_state", ""))
        if previous_state is not None and src != previous_state:
            errors.append(f"Row {idx}: discontinuous trace, expected {previous_state!r}, got {src!r}")
        previous_state = dst
        if src not in allowed_states or dst not in allowed_states or (src, dst) not in edges:
            errors.append(f"Row {idx}: illegal transition {src!r} -> {dst!r}")
        try:
            errors.extend(_check_guard_invariants(idx, dst, _parse_snapshot(row)))
        except (ValueError, json.JSONDecodeError) as exc:
            errors.append(f"Row {idx}: {exc}")
    return errors, rows


def _validate_task_id(idx: int, row: dict[str, Any], previous: str | None, errors: list[str]) -> str | None:
    task_id = row.get("task_id")
    if not isinstance(task_id, str) or not task_id:
        errors.append(f"Row {idx}: missing task_id")
        return previous
    if previous is not None and task_id != previous:
        errors.append(f"Row {idx}: task_id {task_id!r} does not match {previous!r}")
    return previous or task_id


def _validate_complete(rows: list[dict[str, Any]], errors: list[str]) -> None:
    if rows[0].get("from_state") != "INIT":
        errors.append("Complete trace must begin at INIT")
    if rows[-1].get("to_state") != "DONE":
        errors.append("Complete trace must end at DONE")


def validate_trace(
    trace_path: Path, repo_root: Path, *, complete: bool = False
) -> list[str]:
    """Validate trace rows and optionally require one complete task lifecycle."""
    mmd_path = repo_root / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd"
    cfg_path = repo_root / "harness" / "aadr_pipeline_contracts.yaml"
    try:
        edges = parse_fsm_transitions(mmd_path)
        raw_states = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        allowed_states = set(raw_states.get("states", []))
        lines = [ln for ln in trace_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    except OSError as exc:
        return [f"Cannot read the trace or its validation inputs: {exc}"]
    if not lines:
        return ["Empty fsm_trace.jsonl"]
    errors, rows = _validate_rows(lines, edges, allowed_states)
    if complete and rows:
        _validate_complete(rows, errors)
    return errors
