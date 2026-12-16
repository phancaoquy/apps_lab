"""Tests for T-008b AADR-07 FSM recovery, rebase_helpers, HITL unlock/abort & P-TLA trace conformance."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from harness.core.fsm.engine import FsmStartOpts, fsm_start, fsm_transition
from harness.core.fsm.rebase_helpers import merge_decisions_in_memory
from harness.core.fsm.recovery import UnlockOpts, fsm_abort, fsm_unlock
from harness.core.fsm.store import StateStore, Transition
from harness.hooks.pre_tool_guard import evaluate_pre_tool
from harness.plugins.verifiers.tla_tlc.trace_validator import validate_trace

REPO_ROOT = Path(__file__).resolve().parents[1]


def _setup_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "docs" / "05_workflows" / "agentic_arch").mkdir(parents=True)
    (root / "docs" / "02_specs" / "u1").mkdir(parents=True)
    (root / "src" / "u1").mkdir(parents=True)
    shutil.copytree(REPO_ROOT / "harness", root / "harness")
    shutil.copy2(REPO_ROOT / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd", root / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd")
    subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=root, check=True)
    (root / "src" / "u1" / "__init__.py").write_text("X = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "base"], cwd=root, check=True, capture_output=True)
    return root


def test_ac05_stage_aware_unlock_and_rebase_decisions_merge(tmp_path: Path) -> None:
    """AADR-07:AC-05: RESUME_ROUTER preserves last_active_state, resets counters, merges decisions, emits P-TLA trace."""
    merged, conflict = merge_decisions_in_memory(
        ['{"decision_id": "DEC-2026-001", "reason": "a"}'],
        ['{"decision_id": "DEC-2026-002", "reason": "b"}'],
    )
    assert not conflict and [d["decision_id"] for d in merged] == ["DEC-2026-001", "DEC-2026-002"]
    _, conflict2 = merge_decisions_in_memory(
        ['{"decision_id": "DEC-2026-001", "reason": "a"}'],
        ['{"decision_id": "DEC-2026-001", "reason": "other"}'],
    )
    assert conflict2

    root = _setup_repo(tmp_path)
    fsm_start(root, "T-810", FsmStartOpts(target_unit="u1", create_worktree=False))
    fsm_transition(root, "T-810", Transition("AADR01_WAIT_APPROVAL", "AADR02_DESIGN_GATE", 0, {"hitl1_locked": True}))
    fsm_transition(root, "T-810", Transition("AADR02_DESIGN_GATE", "AADR03_DEP_GATE", 0, {"hitl1_locked": True}))
    fsm_transition(root, "T-810", Transition("AADR03_DEP_GATE", "AADR04_EXEC_LOOP", 0, {"hitl1_locked": True}))
    store = StateStore.from_repo(root)
    store.update_task("T-810", circuit_trip_reason="identical_fail", consecutive_identical_fail=3)
    fsm_transition(root, "T-810", Transition("AADR04_EXEC_LOOP", "CIRCUIT_OPEN", 20, {"hitl1_locked": True}))

    un = fsm_unlock(root, "T-810", UnlockOpts(by_user="alice"))
    assert un["exit_code"] == 0 and un["state"] == "AADR04_EXEC_LOOP"
    t = store.get_task("T-810")
    assert t["unlock_count"] == 1 and t["consecutive_identical_fail"] == 0 and t["last_fail_key"] is None
    assert validate_trace(root / ".harness" / "runs" / "T-810" / "fsm_trace.jsonl", root) == []


def test_ac04_ac12_abort_keep_main_and_agent_unlock_denied(tmp_path: Path) -> None:
    """AADR-07:AC-04 & AC-12: Deny agent fsm unlock; enforce pre_merge_main_sha guard vs --keep-main on abort."""
    assert evaluate_pre_tool({"toolCall": {"name": "run_command", "args": {"CommandLine": "uv run odoo-harness fsm unlock T-1 --by agent"}}}, repo_root=REPO_ROOT)["decision"] == "deny"
    assert evaluate_pre_tool({"toolCall": {"name": "run_command", "args": {"CommandLine": "uv run odoo-harness fsm unlock T-1 --by agent"}}}, repo_root=REPO_ROOT, enforce_cedar=True)["decision"] == "deny"

    root = _setup_repo(tmp_path)
    fsm_start(root, "T-811", FsmStartOpts(target_unit="u1", create_worktree=False))
    store = StateStore.from_repo(root)
    store.update_task("T-811", pre_merge_main_sha="deadbeef")
    blocked = fsm_abort(root, "T-811")
    assert blocked["exit_code"] == 2

    ok = fsm_abort(root, "T-811", keep_main=True, by_user="alice")
    assert ok["exit_code"] == 0 and ok["state"] == "ABORTED"
    assert store.find_task_for_unit("u1") is None
    assert validate_trace(root / ".harness" / "runs" / "T-811" / "fsm_trace.jsonl", root) == []
