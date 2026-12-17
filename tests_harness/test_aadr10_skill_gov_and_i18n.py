"""AADR-10 S2 verification tests: 2-Zone skill SSOT, gitignored projection, dev-pipeline QA, SKILL-GOV-006."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from harness.core.fsm.resume import TaskRun
from harness.core.plugin_loader import load_enabled_plugins, scan_core_imports
from harness.core.skill_governance import (
    audit_ssot_and_projection,
    validate_staging_candidate,
)
from harness.core.skill_sync import sync_skills, write_projected_manifest
from harness.hooks.pre_tool_guard import evaluate_pre_tool

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_qa_gate() -> Any:
    path = REPO_ROOT / "harness" / "plugins" / "dev-pipeline" / "scripts" / "qa_gate.py"
    spec = importlib.util.spec_from_file_location("qa_gate_mod", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_two_zone_ssot_and_idempotent_projection(tmp_path: Path) -> None:
    """AADR-10:AC-01/AC-16: Core SSOT stays Core-only, retired skills removed, sync is idempotent."""
    assert audit_ssot_and_projection(REPO_ROOT) == []
    assert scan_core_imports(REPO_ROOT) == []
    assert {"verifiers", "dev-pipeline"} <= {p.plugin_id for p in load_enabled_plugins(REPO_ROOT)}
    assert not (REPO_ROOT / ".agents" / "skills" / "create-verification-skill").exists()
    assert not (REPO_ROOT / ".agents" / "skills" / "create-formal-verification-skill").exists()
    assert not (REPO_ROOT / ".agents" / "skills" / "perfect-docs").exists()

    projected = tmp_path / "projected"
    sync_skills(REPO_ROOT, target_dir=projected)
    rep1 = sync_skills(REPO_ROOT, target_dir=projected)
    assert rep1["changed"] == 0
    skill = (projected / "adversarial-review" / "SKILL.md").read_text(encoding="utf-8")
    assert "portability: generic" in skill
    assert "agy --mode" not in skill

    proj_dir = tmp_path / "wt_skills"
    rep2 = sync_skills(REPO_ROOT, target_dir=proj_dir, allowed_skills=["agentic-state-output", "ste80-humanizer"])
    assert sorted(rep2["projected"]) == ["agentic-state-output", "ste80-humanizer"]
    digest = write_projected_manifest(proj_dir, tmp_path / "projected_skills.sha256")
    assert digest.startswith("sha256:")


def test_staging_intake_quarantine_and_worker_lock(tmp_path: Path) -> None:
    """AADR-10:AC-06/AC-16: Reject unported staging skill & block Worker writes/LoadSkill via Cedar."""
    bad_cand = tmp_path / "raw_cand"
    bad_cand.mkdir()
    (bad_cand / "SKILL.md").write_text("# Unported\nUses .claude/commands and ask user", encoding="utf-8")
    issues = validate_staging_candidate(bad_cand)
    assert any(i["rule_id"] in {"SKILL-GOV-004", "SKILL-GOV-005"} for i in issues)

    ctx = {
        "fsm_active": True,
        "state": "AADR04_EXEC_LOOP",
        "hitl1_locked": True,
        "locked_target_unit": "demo_mod",
        "task_id": "T-1",
        "debug_gate_state": "NONE",
        "active_stage": {"allowed_skills": ["agentic-state-output"]},
    }
    for write_path in (
        "harness/core/skills/agentic-state-output/SKILL.md",
        "harness/plugins/dev-pipeline/skills/tdd/SKILL.md",
        ".agents/skills/agentic-state-output/SKILL.md",
        ".harness/staging/skills/cand/SKILL.md",
    ):
        res = evaluate_pre_tool(
            {"toolCall": {"name": "write_file", "args": {"Path": write_path}}},
            repo_root=REPO_ROOT,
            enforce_cedar=True,
            fsm_context=ctx,
        )
        assert res["decision"] == "deny", write_path

    load_staging = evaluate_pre_tool(
        {"toolCall": {"name": "read_file", "args": {"Path": ".harness/staging/skills/cand/SKILL.md"}}},
        repo_root=REPO_ROOT,
        enforce_cedar=True,
        fsm_context=ctx,
    )
    assert load_staging["decision"] == "deny"


def test_dev_pipeline_qa_gate_and_work_kind_lenses(tmp_path: Path) -> None:
    """AADR-10:AC-07: work_kind lens dispatch & qa_review.{pre_tdd,post_code}.r<N>.json gate."""
    qa_gate = _load_qa_gate()
    assert qa_gate.lenses_for_work_kind("tinker") == ("Skeptic",)
    assert qa_gate.lenses_for_work_kind("workflow") == ("Skeptic", "Architect", "Minimalist")

    ac_file = tmp_path / "ac_contract.json"
    ac_file.write_text('{"ac": 1}\n', encoding="utf-8")
    ac_sha = "sha256:" + hashlib.sha256(ac_file.read_bytes()).hexdigest()

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    assert qa_gate.review_route({"native_isolated_review": True}) == "cold_subagent"
    assert qa_gate.review_route({"configured_isolated_runner": True}) == "configured_runner"
    pending = qa_gate.run_qa({"repo_root": str(REPO_ROOT), "run_dir": str(run_dir), "task_id": "T-16"})
    assert pending["status"] == "BLOCKED"
    assert pending["review_request"]["route"] == "review_packet"
    qa_pass = {
        "schema_version": 1,
        "task_id": "T-16",
        "phase": "pre_tdd",
        "qa_round": 1,
        "isolation_mode": "cold_subagent",
        "blocking_count": 0,
        "qa_edge_cases_checked": True,
        "status": "PASS",
        "findings": [],
        "edge_cases_added": ["AC-02"],
        "ac_contract_sha256": ac_sha,
        "spec_bundle_sha256": ac_sha,
        "commit_sha": None,
        "proof_state_sha256": None,
    }
    (run_dir / "qa_review.pre_tdd.r1.json").write_text(json.dumps(qa_pass), encoding="utf-8")
    res_ok = qa_gate.run_qa(
        {
            "repo_root": str(REPO_ROOT),
            "run_dir": str(run_dir),
            "phase": "pre_tdd",
            "work_kind": "workflow",
            "ac_contract_path": str(ac_file),
        }
    )
    assert res_ok["status"] == "PASS" and res_ok["errors"] == []
    (run_dir / "qa_review.pre_tdd.r3.json").write_text(
        json.dumps({**qa_pass, "qa_round": 3}), encoding="utf-8",
    )
    assert qa_gate.run_qa({
        "repo_root": str(REPO_ROOT), "run_dir": str(run_dir), "phase": "pre_tdd",
        "work_kind": "workflow", "ac_contract_path": str(ac_file),
    })["status"] == "BLOCKED"

    # Blocking post_code fails closed
    (run_dir / "qa_review.post_code.r1.json").write_text(
        json.dumps(
            {
                **qa_pass,
                "phase": "post_code",
                "qa_edge_cases_checked": None,
                "spec_bundle_sha256": None,
                "commit_sha": "abc1234",
                "proof_state_sha256": ac_sha,
                "blocking_count": 1,
                "status": "BLOCKED",
            }
        ),
        encoding="utf-8",
    )
    res_blk = qa_gate.run_qa(
        {
            "repo_root": str(REPO_ROOT),
            "run_dir": str(run_dir),
            "phase": "post_code",
            "work_kind": "tinker",
            "commit_sha": "abc1234",
        }
    )
    assert res_blk["status"] == "BLOCKED" and res_blk["lenses"] == ["Skeptic"]


@pytest.mark.parametrize("phase", ["pre_tdd", "post_code"])
@pytest.mark.parametrize(
    ("native", "configured", "route"),
    [
        ("1", "1", "cold_subagent"),
        ("", "1", "configured_runner"),
        ("0", "false", "review_packet"),
    ],
)
def test_fsm_qa_review_dispatches_using_trusted_host_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: str,
    native: str, configured: str, route: str,
) -> None:
    monkeypatch.setenv("ODOO_HARNESS_NATIVE_ISOLATED_REVIEW", native)
    monkeypatch.setenv("ODOO_HARNESS_CONFIGURED_ISOLATED_RUNNER", configured)
    run = TaskRun(REPO_ROOT, tmp_path, tmp_path, "sample", "T-18")

    code, failures = run.hook(
        "QAReview", phase=phase, work_kind="small_feature",
        # Task context is not authority to select its own reviewers.
        review_capabilities={"native_isolated_review": True},
    )

    assert code != 0
    [failure] = failures
    assert failure["plugin_id"] == "dev-pipeline"
    request = failure["review_request"]
    assert request["route"] == route
    assert request["phase"] == phase
    assert request["lenses"] == ["Skeptic", "Architect", "Minimalist"]
    assert request["fresh_context"] and request["read_only"]
    assert not list(tmp_path.glob("qa_review.*.json"))
