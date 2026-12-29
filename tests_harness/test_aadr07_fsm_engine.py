"""Tests for T-008a Thin FSM Engine, stage skill projection, P-TLA trace conformance, and circuit trips."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import yaml

from harness.core.fsm.engine import (
    FsmStartOpts,
    apply_review_rejection,
    fsm_start,
    fsm_status,
    fsm_transition,
    project_stage_skills,
    record_failure_and_check_circuit,
    validate_qa_review_round,
)
from harness.core.fsm.store import StateStore, Transition
from harness.core.skill_sync import sync_skills
from harness.core.validate_contract import sha256_file
from harness.plugins.verifiers.tla_tlc.trace_validator import validate_trace

REPO_ROOT = Path(__file__).resolve().parents[1]


def _setup_fsm_repo(tmp_path: Path, *, stage2_enabled: bool = True) -> tuple[Path, Path]:
    root = tmp_path / "repo"
    (root / "docs" / "05_workflows" / "agentic_arch").mkdir(parents=True)
    (root / "docs" / "02_specs" / "demo_u").mkdir(parents=True)
    (root / "src" / "demo_u").mkdir(parents=True)
    shutil.copytree(REPO_ROOT / "harness", root / "harness")
    shutil.copy2(REPO_ROOT / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd", root / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd")
    cfg = root / "harness" / "config.yaml"
    cfg_data = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
    cfg_data["enabled_plugins"] = ["verifiers", "dev-pipeline"]
    cfg.write_text(yaml.safe_dump(cfg_data, sort_keys=False), encoding="utf-8")
    if not stage2_enabled:
        (root / "docs" / "02_specs" / "demo_u" / "ac_contract.json").write_text(json.dumps({"target_unit": "demo_u", "ui_probe": {"mode": "single_ui"}}), encoding="utf-8")
    subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=root, check=True)
    (root / "src" / "demo_u" / "__init__.py").write_text("X = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=root, check=True, capture_output=True)
    return root, root / "docs" / "02_specs" / "demo_u"


def test_ac03_fsm_start_blocks_stage2_disabled_and_emits_tla_valid_trace(tmp_path: Path) -> None:
    """AADR-07:AC-03 & AADR-10:AC-08: Fail fast exit 2 when stage2 disabled for UI probe; project stage skills & emit valid P-TLA trace."""
    root_bad, _ = _setup_fsm_repo(tmp_path / "s2off", stage2_enabled=False)
    bad = fsm_start(root_bad, "T-800", FsmStartOpts(target_unit="demo_u", create_worktree=False))
    assert bad["exit_code"] == 2 and bad["status"] == "CONTRACT_ERROR"

    root, _ = _setup_fsm_repo(tmp_path / "ok", stage2_enabled=True)
    res = fsm_start(root, "T-801", FsmStartOpts(target_unit="demo_u", create_worktree=False))
    assert res["exit_code"] == 10 and res["state"] == "AADR01_WAIT_APPROVAL"

    proj_sha = project_stage_skills(root, root, "T-801", "AADR04_EXEC_LOOP")
    assert proj_sha.startswith("sha256:")
    projected = {d.name for d in (root / ".agents" / "skills").iterdir() if d.is_dir()}
    assert projected == {
        "diagnosing-bugs",
        "blast-radius",
        "empirical-research",
        "agentic-state-output",
        "ste80-humanizer",
        "tdd",
        "codebase-design",
        "domain-modeling",
    }
    assert "adversarial-review" not in projected

    # Walk happy pre-deploy edges and verify bidirectional P-TLA trace_validator passes
    fsm_transition(root, "T-801", Transition("AADR01_WAIT_APPROVAL", "AADR02_DESIGN_GATE", 0, {"hitl1_locked": True}))
    fsm_transition(root, "T-801", Transition("AADR02_DESIGN_GATE", "AADR03_DEP_GATE", 0, {"hitl1_locked": True}))
    fsm_transition(root, "T-801", Transition("AADR03_DEP_GATE", "AADR04_EXEC_LOOP", 0, {"hitl1_locked": True}))
    fsm_transition(root, "T-801", Transition("AADR04_EXEC_LOOP", "AADR05_KERNEL_PROOF", 0, {"hitl1_locked": True}))
    fsm_transition(root, "T-801", Transition("AADR05_KERNEL_PROOF", "AADR06_WAIT_REVIEW", 10, {"hitl1_locked": True, "proved": True}))
    trace = root / ".harness" / "runs" / "T-801" / "fsm_trace.jsonl"
    assert validate_trace(trace, root) == []


def test_aadr05_ac09_identical_fail_trips_circuit_and_aadr06_ac05_reject_rewinds(tmp_path: Path) -> None:
    """AADR-05:AC-09 & AADR-06:AC-05: 3 identical failures trip CIRCUIT_OPEN; REJECTED rewinds git reset --soft B."""
    root, _ = _setup_fsm_repo(tmp_path)
    fsm_start(root, "T-802", FsmStartOpts(target_unit="demo_u", create_worktree=False))
    b_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True).stdout.strip()
    store = StateStore.from_repo(root)
    store.update_task("T-802", pre_exec_base_sha=b_sha, ac_attempt=2, current_ac_id="AC-01", approved_worktree_sha="abcdef1")
    fsm_transition(root, "T-802", Transition("AADR01_WAIT_APPROVAL", "AADR02_DESIGN_GATE", 0, {"hitl1_locked": True}))
    fsm_transition(root, "T-802", Transition("AADR02_DESIGN_GATE", "AADR03_DEP_GATE", 0, {"hitl1_locked": True}))
    fsm_transition(root, "T-802", Transition("AADR03_DEP_GATE", "AADR04_EXEC_LOOP", 0, {"hitl1_locked": True}))
    fsm_transition(root, "T-802", Transition("AADR04_EXEC_LOOP", "AADR05_KERNEL_PROOF", 0, {"hitl1_locked": True}))
    fsm_transition(root, "T-802", Transition("AADR05_KERNEL_PROOF", "AADR06_WAIT_REVIEW", 10, {"hitl1_locked": True, "proved": True}))

    # Make extra commit W on branch, verify REJECTED resets soft back to B
    (root / "src" / "demo_u" / "__init__.py").write_text("X = 2\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "W"], cwd=root, check=True, capture_output=True)
    rej = apply_review_rejection(root, "T-802", feedback="Fix edge case")
    assert rej["state"] == "AADR04_EXEC_LOOP" and rej["exit_code"] == 10
    head_after = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True).stdout.strip()
    assert head_after == b_sha
    t_row = store.get_task("T-802")
    assert t_row["ac_attempt"] == 0 and t_row["approved_worktree_sha"] is None

    # 3 consecutive identical failures trip CIRCUIT_OPEN (exit 20)
    r1 = record_failure_and_check_circuit(root, "T-802", failed_stage="AADR04_EXEC_LOOP", fail_key="(AADR04_EXEC_LOOP, AC-01, R1, f.py)")
    r2 = record_failure_and_check_circuit(root, "T-802", failed_stage="AADR04_EXEC_LOOP", fail_key="(AADR04_EXEC_LOOP, AC-01, R1, f.py)")
    r3 = record_failure_and_check_circuit(root, "T-802", failed_stage="AADR04_EXEC_LOOP", fail_key="(AADR04_EXEC_LOOP, AC-01, R1, f.py)")
    assert r1["tripped"] is False and r2["tripped"] is False and r3["tripped"] is True and r3["exit_code"] == 20
    assert store.get_task("T-802")["state"] == "CIRCUIT_OPEN"
    assert fsm_status(root, "T-802")["task"]["state"] == "CIRCUIT_OPEN"


def test_aadr10_ac08_qa_review_rounds_and_ac15_skill_projection_idempotent(tmp_path: Path) -> None:
    """AADR-10:AC-08 & AC-15: Validate pre_tdd/post_code qa_review rounds and idempotent/plugin-removal skill sync."""
    root, _ = _setup_fsm_repo(tmp_path)
    run_dir = root / ".harness" / "runs" / "T-803"
    run_dir.mkdir(parents=True)
    zero = "sha256:" + "0" * 64
    qa_blk = {
        "schema_version": 1, "task_id": "T-803", "phase": "pre_tdd", "qa_round": 1, "isolation_mode": "cold_subagent",
        "blocking_count": 1, "qa_edge_cases_checked": False, "status": "BLOCKED", "findings": [{"id": "F1"}],
        "edge_cases_added": [], "ac_contract_sha256": zero, "spec_bundle_sha256": zero, "commit_sha": None, "proof_state_sha256": None,
    }
    (run_dir / "qa_review.pre_tdd.r1.json").write_text(json.dumps(qa_blk), encoding="utf-8")
    assert validate_qa_review_round(root, "T-803", "pre_tdd")["status"] == "BLOCKED"

    qa_ok = {**qa_blk, "qa_round": 2, "blocking_count": 0, "qa_edge_cases_checked": True, "status": "PASS", "findings": []}
    (run_dir / "qa_review.pre_tdd.r2.json").write_text(json.dumps(qa_ok), encoding="utf-8")
    ok = validate_qa_review_round(root, "T-803", "pre_tdd")
    assert ok["status"] == "PASS" and ok["qa_sha256"] == sha256_file(run_dir / "qa_review.pre_tdd.r2.json")

    sync1 = sync_skills(root)
    assert sync1["changed"] >= 0
    sync2 = sync_skills(root)
    assert sync2["changed"] == 0 and "tdd" in set(sync2["projected"])

    # Disabling dev-pipeline removes its projected skills cleanly
    cfg = root / "harness" / "config.yaml"
    cfg_data = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
    cfg_data["enabled_plugins"] = ["verifiers"]
    cfg.write_text(yaml.safe_dump(cfg_data, sort_keys=False), encoding="utf-8")
    sync3 = sync_skills(root)
    assert "tdd" in sync3["removed"] and not (root / ".agents" / "skills" / "tdd").exists()
