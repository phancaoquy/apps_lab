"""Tests for T-023 AADR-07 Atomic Merge-Train, Branch A/B deploy_receipts, Auto-Rollback, and ROLLBACK_FAILED."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import yaml

from harness.core.fsm.engine import FsmStartOpts, fsm_start, fsm_transition
from harness.core.fsm.merge_train import MergeOpts, execute_merge_train
from harness.core.fsm.store import StateStore, Transition
from harness.core.review.decide import ReviewDecisionInput, record_review_decision
from harness.plugins.verifiers.tla_tlc.trace_validator import validate_trace

REPO_ROOT = Path(__file__).resolve().parents[1]


def _setup_branch_a_worktree(tmp_path: Path) -> tuple[Path, Path, str]:
    root = tmp_path / "repo"
    (root / "docs" / "05_workflows" / "agentic_arch").mkdir(parents=True)
    (root / "docs" / "02_specs" / "u1").mkdir(parents=True)
    (root / "src" / "u1").mkdir(parents=True)
    shutil.copytree(REPO_ROOT / "harness", root / "harness")
    cfg_p = root / "harness" / "config.yaml"
    cfg_d = yaml.safe_load(cfg_p.read_text(encoding="utf-8")) or {}
    cfg_d["enabled_plugins"] = ["verifiers", "deploy-harden"]
    cfg_p.write_text(yaml.safe_dump(cfg_d, sort_keys=False), encoding="utf-8")
    shutil.copy2(REPO_ROOT / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd", root / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd")
    (root / ".gitignore").write_text(".harness/\n.worktrees/\n__pycache__/\n", encoding="utf-8")
    (root / "docs" / "02_specs" / "u1" / "ac_contract.json").write_text(json.dumps({"target_unit": "u1", "ui_probe": {"mode": "backend_only"}}), encoding="utf-8")
    (root / "src" / "u1" / "mod.py").write_text("X = 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "alice@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Alice"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "base"], cwd=root, check=True, capture_output=True)

    fsm_start(root, "T-820", FsmStartOpts(target_unit="u1", create_worktree=True))
    wt = root / ".worktrees" / "T-820"
    (wt / "src" / "u1" / "mod.py").write_text("X = 2\n", encoding="utf-8")
    subprocess.run(["git", "add", "src/u1/mod.py"], cwd=wt, check=True)
    subprocess.run(["git", "commit", "-m", "work W"], cwd=wt, check=True, capture_output=True)
    w_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=wt, check=True, capture_output=True, text=True).stdout.strip()

    zero = "sha256:" + "0" * 64
    run_dir = root / ".harness" / "runs" / "T-820"
    proof = {
        "schema_version": 1, "task_id": "T-820", "commit_sha": w_sha,
        "approval_lock_sha256": zero, "dep_manifest_sha256": None, "static_gate_sha256": zero,
        "precheck_passed": None, "evidence_dir": None, "media_sha256": None, "status": "PROVED",
        "idempotency": {"runs_executed": 2, "run_diff_empty": True, "orphaned_dbs": 0},
        "quantitative_proof": {"unit_ac": {"passed": 1, "failed": 0, "skipped": 0, "errors": 0}, "stack_unit": None, "passed_test_nodes": ["t::a"], "property_invariants": {"examples_tested": 0, "executed_property_ac_ids": [], "counterexamples": 0}, "golden_fixtures": {"datasets_checked": 0, "executed_golden_ac_ids": [], "cell_mismatches": 0}, "ui_ux_metrics": None},
        "stack_extensions": {},
    }
    (run_dir / "proof_state.json").write_text(json.dumps(proof), encoding="utf-8")
    rec = record_review_decision(root, ReviewDecisionInput(task_id="T-820", target_unit="u1", decision="APPROVED", release_approved=True, signer_fn=lambda p: hashlib.sha256(p.read_bytes()).digest()))
    assert rec["exit_code"] == 0, rec
    fsm_transition(root, "T-820", Transition("AADR01_WAIT_APPROVAL", "AADR02_DESIGN_GATE", 0, {"hitl1_locked": True}))
    fsm_transition(root, "T-820", Transition("AADR02_DESIGN_GATE", "AADR03_DEP_GATE", 0, {"hitl1_locked": True}))
    fsm_transition(root, "T-820", Transition("AADR03_DEP_GATE", "AADR04_EXEC_LOOP", 0, {"hitl1_locked": True}))
    fsm_transition(root, "T-820", Transition("AADR04_EXEC_LOOP", "AADR05_KERNEL_PROOF", 0, {"hitl1_locked": True}))
    fsm_transition(root, "T-820", Transition("AADR05_KERNEL_PROOF", "AADR06_WAIT_REVIEW", 10, {"hitl1_locked": True, "proved": True}))
    return root, wt, w_sha


def test_ac09_merge_train_init_to_done_and_p_tla_trace(tmp_path: Path) -> None:
    """AADR-07:AC-09/AC-13 & AADR-06:AC-08: Atomic merge_train merges W->M, deploys 2x idempotent, emits DONE + P-TLA trace."""
    root, _wt, w_sha = _setup_branch_a_worktree(tmp_path)
    out = execute_merge_train(root, "T-820", MergeOpts(target_unit_path="src/u1"))
    assert out["status"] == "DONE" and out["exit_code"] == 0
    assert out["receipt"]["idempotency_run2_changed"] == 0
    assert out["receipt"]["approved_worktree_sha"] == w_sha
    assert StateStore.from_repo(root).find_task_for_unit("u1") is None
    assert validate_trace(root / ".harness" / "runs" / "T-820" / "fsm_trace.jsonl", root) == []


def test_ac10_deploy_probe_fail_rollback_and_rollback_failed_receipt(tmp_path: Path) -> None:
    """AADR-07:AC-10: Probe fail runs Auto-Rollback cleanly; rollback crash synthesizes 18-field ROLLBACK_FAILED."""
    root, _wt, _w_sha = _setup_branch_a_worktree(tmp_path)

    def _bad_probe(_ctx: dict[str, Any], _run_idx: int) -> dict[str, Any]:
        return {"changed": 0, "smoke_probes": {"positive_passed": 0, "positive_total": 1, "negative_blocked": 1, "negative_total": 1}}

    res_rb = execute_merge_train(root, "T-820", MergeOpts(target_unit_path="src/u1", deploy_extra={"deploy_fn": _bad_probe}))
    assert res_rb["status"] == "CIRCUIT_OPEN" and res_rb["reason"] == "deploy_or_rollback_fail"
    assert res_rb["receipt"]["status"] == "ROLLED_BACK" and len(res_rb["receipt"]) == 18

    root2, _wt2, _w2 = _setup_branch_a_worktree(tmp_path / "rb_fail")
    res_rbf = execute_merge_train(
        root2,
        "T-820",
        MergeOpts(target_unit_path="src/u1", deploy_extra={"deploy_fn": _bad_probe, "rollback_fn": lambda _c, _p: {"ok": False, "error": "boom"}}),
    )
    assert res_rbf["status"] == "CIRCUIT_OPEN" and res_rbf["reason"] == "rollback_failed"
    assert res_rbf["receipt"]["status"] == "ROLLBACK_FAILED" and len(res_rbf["receipt"]) == 18
