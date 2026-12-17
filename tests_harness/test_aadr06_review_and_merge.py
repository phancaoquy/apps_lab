"""Tests for T-007 AADR-06 one-way REVIEW_REPORT.md, folded HITL-4/5 review_decision, SSH .sig & ReviewValidate."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from harness.core.plugin_loader import scan_core_imports
from harness.core.review.decide import (
    ReviewDecisionInput,
    record_review_decision,
    validate_aadr06,
)
from harness.core.review.render import render_review_report
from harness.core.validate_contract import load_schema_registry, validate_artifact
from harness.hooks.pre_tool_guard import evaluate_pre_tool

REPO_ROOT = Path(__file__).resolve().parents[1]


def _setup_review_repo(tmp_path: Path, *, mode: str = "single_ui", status: str = "PROVED") -> tuple[Path, str]:
    root = tmp_path / "repo"
    (root / "docs" / "02_specs" / "demo_mod").mkdir(parents=True)
    (root / "harness" / "core" / "schemas").mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "alice@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Alice"], cwd=root, check=True)
    (root / "src.py").write_text("X = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "work"], cwd=root, check=True, capture_output=True)
    w_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True).stdout.strip()

    (root / "docs" / "02_specs" / "demo_mod" / "ac_contract.json").write_text(
        json.dumps({"target_unit": "demo_mod", "ui_probe": {"mode": mode}}),
        encoding="utf-8",
    )
    zero = "sha256:" + "0" * 64
    run_dir = root / ".harness" / "runs" / "T-701"
    run_dir.mkdir(parents=True)
    if status == "PROVED":
        proof = {
            "schema_version": 1, "task_id": "T-701", "commit_sha": w_sha,
            "approval_lock_sha256": zero, "dep_manifest_sha256": None, "static_gate_sha256": zero,
            "precheck_passed": True if mode != "backend_only" else None,
            "evidence_dir": ".harness/evidence/T-701" if mode != "backend_only" else None,
            "media_sha256": zero if mode != "backend_only" else None, "status": "PROVED",
            "idempotency": {"runs_executed": 2, "run_diff_empty": True, "orphaned_dbs": 0},
            "quantitative_proof": {
                "unit_ac": {"passed": 1, "failed": 0, "skipped": 0, "errors": 0}, "stack_unit": None,
                "passed_test_nodes": ["tests/test_a.py::test_ok"],
                "property_invariants": {"examples_tested": 0, "executed_property_ac_ids": [], "counterexamples": 0},
                "golden_fixtures": {"datasets_checked": 0, "executed_golden_ac_ids": [], "cell_mismatches": 0},
                "ui_ux_metrics": None if mode == "backend_only" else {
                    "probe_profile": "smoke", "console_errors": 0, "rpc_tracebacks": 0, "zero_horizontal_overflow": True,
                    "wcag_violations_serious_critical": None, "token_mismatches": None, "measured_cls": None,
                    "telemetry_warn_only": {"p95_scroll_frame_ms": None, "pixel_diff_pct": None},
                    "screenshots": [".harness/evidence/T-701/AC-01.png"],
                },
            },
            "stack_extensions": {},
        }
    else:
        proof = {"schema_version": 1, "task_id": "T-701", "commit_sha": w_sha, "failed_tier": "full", "status": "FAIL", "active_goal": {"rule_id": "X", "location": "x", "message": "m", "hint": "h"}}
    (run_dir / "proof_state.json").write_text(json.dumps(proof), encoding="utf-8")
    return root, w_sha


def test_ac01_and_ac03_review_report_blocks_fail_and_missing_media(tmp_path: Path) -> None:
    """AADR-06:AC-01 & AC-03: Refuse review report when status != PROVED or required PNG/WebM missing."""
    root_fail, _ = _setup_review_repo(tmp_path / "f", status="FAIL")
    assert render_review_report(root_fail, "T-701", "demo_mod")["exit_code"] == 1

    root_no_png, _ = _setup_review_repo(tmp_path / "m", mode="full_flow", status="PROVED")
    r_miss = render_review_report(root_no_png, "T-701", "demo_mod")
    assert r_miss["exit_code"] == 1 and r_miss["required_artifacts_present"] is False

    ev = root_no_png / ".harness" / "evidence" / "T-701"
    ev.mkdir(parents=True)
    (ev / "AC-01.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    r_no_webm = render_review_report(root_no_png, "T-701", "demo_mod")
    assert r_no_webm["exit_code"] == 1

    (ev / "AC-01.webm").write_bytes(b"WEBM")
    run_dir = root_no_png / ".harness" / "runs" / "T-701"
    ps = json.loads((run_dir / "proof_state.json").read_text(encoding="utf-8"))
    ps["quantitative_proof"]["ui_ux_metrics"]["screenshots"].append(".harness/evidence/T-701/AC-01.webm")
    (run_dir / "proof_state.json").write_text(json.dumps(ps), encoding="utf-8")
    ok = render_review_report(root_no_png, "T-701", "demo_mod")
    assert ok["exit_code"] == 0 and (run_dir / "REVIEW_REPORT.md").is_file()


def test_ac04_agent_review_decide_denied_and_ac05_ac06_schema_invariants() -> None:
    """AADR-06:AC-04/05/06: pre_tool_guard denies review decide CLI; REJECTED/APPROVED schema constraints hold."""
    res = evaluate_pre_tool({"toolCall": {"name": "run_command", "args": {"CommandLine": "uv run odoo-harness review decide demo_mod --tid T-701"}}}, repo_root=REPO_ROOT)
    assert res["decision"] == "deny"
    res_cedar = evaluate_pre_tool({"toolCall": {"name": "run_command", "args": {"CommandLine": "uv run odoo-harness review decide demo_mod --tid T-701"}}}, repo_root=REPO_ROOT, enforce_cedar=True)
    assert res_cedar["decision"] == "deny"

    reg = load_schema_registry(REPO_ROOT)
    zero = "sha256:" + "0" * 64
    base = {
        "schema_version": 1, "task_id": "T-1", "review_round": 1,
        "approved_worktree_sha": "abcdef1", "proof_state_sha256": zero, "qa_post_code_sha256": None,
        "required_artifacts_present": True, "manual_test_completed": True, "rejection_feedback": None,
        "decided_by": "alice", "decided_at": "2026-12-16T00:00:00Z", "stack_extensions": {},
    }
    bad_rej = {**base, "decision": "REJECTED", "release_approved": True, "approved_target_version": None, "rejection_feedback": ""}
    assert validate_artifact(reg["review_decision"], bad_rej)
    bad_app = {**base, "decision": "APPROVED", "release_approved": True, "approved_target_version": None, "manual_test_completed": False}
    assert validate_artifact(reg["review_decision"], bad_app)
    assert scan_core_imports(REPO_ROOT) == []


def test_ac07_decide_ssh_sig_and_commit_tamper_invalidation(tmp_path: Path) -> None:
    """AADR-06:AC-07 & AC-06: Record monotonic r<N> decision, pause when release_approved=false, invalidate on 1-byte tamper or new commit."""
    root, _w_sha = _setup_review_repo(tmp_path, mode="backend_only", status="PROVED")
    assert render_review_report(root, "T-701", "demo_mod")["exit_code"] == 0

    key = root / ".harness" / "review-key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True, capture_output=True)
    allowed = root / ".github" / "allowed_signers"
    allowed.parent.mkdir(parents=True, exist_ok=True)
    allowed.write_text(
        'alice namespaces="odoo-harness-review" ' + key.with_suffix(".pub").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    paused = record_review_decision(
        root,
        ReviewDecisionInput(task_id="T-701", target_unit="demo_mod", decision="APPROVED", release_approved=False, decided_by="alice", sign_key_path=key),
    )
    assert paused["exit_code"] == 0 and paused["review_round"] == 1
    assert validate_aadr06(root, "T-701", "demo_mod")["exit_code"] == 10

    rec = record_review_decision(
        root,
        ReviewDecisionInput(task_id="T-701", target_unit="demo_mod", decision="APPROVED", release_approved=True, decided_by="alice", sign_key_path=key),
    )
    assert rec["exit_code"] == 0 and rec["review_round"] == 2
    assert validate_aadr06(root, "T-701", "demo_mod")["exit_code"] == 0

    # Missing .sig -> exit 10
    sig_p = Path(f"{rec['decision_path']}.sig")
    signature = sig_p.read_bytes()
    sig_p.unlink()
    assert validate_aadr06(root, "T-701", "demo_mod")["exit_code"] == 10
    sig_p.write_bytes(signature)

    # 1-byte code edit & commit -> W mismatch -> exit 10
    (root / "src.py").write_text("X = 2\n", encoding="utf-8")
    subprocess.run(["git", "add", "src.py"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "post-review edit"], cwd=root, check=True, capture_output=True)
    assert validate_aadr06(root, "T-701", "demo_mod")["exit_code"] == 10
