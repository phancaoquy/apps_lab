"""AADR-09b & AADR-10:AC-05 E2E tests: plugin-filtered install, active schema parity, non-Odoo Branch A."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

from harness.cli import build_parser
from harness.core.fsm.engine import FsmStartOpts, fsm_start, fsm_transition
from harness.core.fsm.merge_train import MergeOpts, execute_merge_train
from harness.core.fsm.store import StateStore, Transition
from harness.core.plugin_loader import load_enabled_plugins, scan_core_imports
from harness.core.review.decide import ReviewDecisionInput, record_review_decision
from harness.core.review.render import render_review_report
from harness.core.skill_governance import audit_ssot_and_projection
from harness.core.validate_contract import load_schema_registry
from harness.core.verify.full_tier import FullOptions
from harness.core.verify.runner import run_verify_full
from harness.installer import InstallOptions, install_or_update

REPO_ROOT = Path(__file__).resolve().parents[1]


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return proc.stdout.strip()


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "ci@example.com")
    _git(repo, "config", "user.name", "CI")


def _write_json(path: Path, payload: dict[str, Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    path.write_text(data, encoding="utf-8", newline="\n")
    return "sha256:" + hashlib.sha256(data.encode("utf-8")).hexdigest()


def test_active_plugins_and_schema_ssot() -> None:
    """AADR-09:AC-01/02/12 & AADR-10:AC-01: active plugins, PLUG-001/002 clean, zero skill drift."""
    assert scan_core_imports(REPO_ROOT) == []
    plugins = load_enabled_plugins(REPO_ROOT)
    assert {p.plugin_id for p in plugins} == {"verifiers", "dev-pipeline", "ba-pipeline", "odoo-stack", "deploy-harden", "paseo-slp", "doc-pipeline"}
    registry = load_schema_registry(REPO_ROOT, plugins)
    assert len(registry) == 18
    assert audit_ssot_and_projection(REPO_ROOT) == []


def test_install_plugins_isolation_non_odoo_then_add_odoo_stack(tmp_path: Path) -> None:
    """AADR-10:AC-05 & AADR-09:AC-07: --plugins filters Odoo code/skills out, then adds cleanly."""
    parser = build_parser()
    ns = parser.parse_args(["install", str(tmp_path), "--plugins", "ba-pipeline,dev-pipeline", "--dry-run"])
    assert ns.plugins == "ba-pipeline,dev-pipeline"

    dst = tmp_path / "generic_app"
    rep1 = install_or_update(
        REPO_ROOT,
        dst,
        opts=InstallOptions(plugins=("ba-pipeline", "dev-pipeline")),
    )
    assert rep1.ok is True
    assert not (dst / "01_base").exists()
    assert not (dst / "02_modules").exists()
    assert not (dst / "harness" / "standards").exists()
    assert not (dst / "harness" / "plugins" / "odoo-stack").exists()
    assert (dst / "harness" / "plugins" / "ba-pipeline" / "plugin.json").is_file()
    assert (dst / "harness" / "plugins" / "dev-pipeline" / "plugin.json").is_file()

    cfg1 = yaml.safe_load((dst / "harness" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg1["enabled_plugins"] == ["ba-pipeline", "dev-pipeline"]
    projected1 = {d.name for d in (dst / ".agents" / "skills").iterdir() if d.is_dir()}
    assert "ba-brd" in projected1 and "tdd" in projected1
    assert not any(name.startswith("odoo-") for name in projected1)

    rep2 = install_or_update(
        REPO_ROOT,
        dst,
        opts=InstallOptions(is_update=True, plugins=("ba-pipeline", "dev-pipeline", "odoo-stack")),
    )
    assert rep2.ok is True
    assert (dst / "harness" / "plugins" / "odoo-stack" / "plugin.json").is_file()
    projected2 = {d.name for d in (dst / ".agents" / "skills").iterdir() if d.is_dir()}
    assert "odoo-auto-develop" in projected2


def test_non_odoo_branch_a_e2e_zero_odoo_imports(tmp_path: Path) -> None:
    """AADR-09:AC-07: Non-Odoo repo completes INIT -> DONE (Branch A) without importing Odoo."""
    repo = tmp_path / "non_odoo_repo"
    _init_repo(repo)
    install_or_update(REPO_ROOT, repo, opts=InstallOptions(plugins=("dev-pipeline",)))
    (repo / ".gitignore").write_text(".agents/skills/\n.worktrees/\n.harness/\n.harness-core/\n__pycache__/\n.pytest_cache/\n", encoding="utf-8")

    (repo / "src").mkdir()
    (repo / "src" / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_calc.py").write_text(
        "from src.calc import add\ndef test_add() -> None:\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )

    spec_dir = repo / "docs" / "02_specs" / "calc"
    ac_sha = _write_json(
        spec_dir / "ac_contract.json",
        {
            "schema_version": 1,
            "target_unit": "calc",
            "work_kind": "tinker",
            "tinker_eligible": True,
            "risk_tier": "low",
            "ui_tier": "none",
            "execution_mode": "sequential",
            "ui_probe": {"mode": "backend_only"},
            "acceptance_criteria": [{"id": "AC-01", "test_node": "tests/test_calc.py::test_add", "tier": "fast"}],
        },
    )
    _write_json(
        spec_dir / "approval_lock.json",
        {
            "schema_version": 1,
            "target_unit": "calc",
            "hitl_node": "HITL-1:spec",
            "approved_by": "@reviewer",
            "approved_at_utc": "2026-12-16T00:00:00Z",
            "artifact_hashes": {"ac_contract.json": ac_sha},
            "qa_pre_tdd_sha256": None,
        },
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore: bootstrap non-odoo repo")

    task = fsm_start(repo, "T-GEN-1", FsmStartOpts(target_unit="calc", feature_id="F-1"))
    wt = repo / str(task["worktree_path"])
    run_dir = repo / ".harness" / "runs" / "T-GEN-1"

    _write_json(
        run_dir / "qa_review.pre_tdd.r1.json",
        {
            "schema_version": 1,
            "task_id": "T-GEN-1",
            "phase": "pre_tdd",
            "qa_round": 1,
            "reviewer_skill": "adversarial-review",
            "ac_contract_sha256": ac_sha,
            "spec_bundle_sha256": ac_sha,
            "commit_sha": None,
            "proof_state_sha256": None,
            "edge_cases_added": [],
            "findings": [],
            "blocking_count": 0,
            "qa_edge_cases_checked": True,
            "status": "PASS",
        },
    )
    fsm_transition(repo, "T-GEN-1", Transition("AADR01_WAIT_APPROVAL", "AADR02_DESIGN_GATE", 0, {"hitl1_locked": True}))
    fsm_transition(repo, "T-GEN-1", Transition("AADR02_DESIGN_GATE", "AADR03_DEP_GATE", 0, {"hitl1_locked": True}))
    fsm_transition(repo, "T-GEN-1", Transition("AADR03_DEP_GATE", "AADR04_EXEC_LOOP", 0, {"hitl1_locked": True}))

    (wt / "src" / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b + 0\n", encoding="utf-8")
    _git(wt, "add", "-A")
    _git(wt, "commit", "-m", "feat(calc): AC-01 verified")
    w_sha = _git(wt, "rev-parse", "HEAD")

    _write_json(
        run_dir / "static_gate.json",
        {
            "schema_version": 1,
            "task_id": "T-GEN-1",
            "stage": "post_commit",
            "commit_sha": w_sha,
            "dep_manifest_sha256": "sha256:" + "0" * 64,
            "harness_lock_valid": True,
            "outer_fence_valid": True,
            "status": "PASS",
            "tiers": {},
            "violations": [],
            "suppression_directives_found": 0,
        },
    )
    fsm_transition(repo, "T-GEN-1", Transition("AADR04_EXEC_LOOP", "AADR05_KERNEL_PROOF", 0, {"hitl1_locked": True}))
    proof = run_verify_full(wt, "calc", FullOptions(target_unit_path=str(wt / "src"), task_id="T-GEN-1", commit_sha=w_sha))
    assert proof["status"] == "PROVED"

    proof_sha = "sha256:" + hashlib.sha256((run_dir / "proof_state.json").read_bytes()).hexdigest()
    _write_json(
        run_dir / "qa_review.post_code.r1.json",
        {
            "schema_version": 1,
            "task_id": "T-GEN-1",
            "phase": "post_code",
            "qa_round": 1,
            "reviewer_skill": "adversarial-review",
            "ac_contract_sha256": ac_sha,
            "spec_bundle_sha256": None,
            "commit_sha": w_sha,
            "proof_state_sha256": proof_sha,
            "edge_cases_added": [],
            "findings": [],
            "blocking_count": 0,
            "qa_edge_cases_checked": None,
            "status": "PASS",
        },
    )
    fsm_transition(repo, "T-GEN-1", Transition("AADR05_KERNEL_PROOF", "AADR06_WAIT_REVIEW", 0, {"hitl1_locked": True, "proved": True}))
    render_review_report(repo, "T-GEN-1", "calc")
    record_review_decision(
        repo,
        ReviewDecisionInput(
            task_id="T-GEN-1",
            target_unit="calc",
            decision="APPROVED",
            release_approved=True,
            approved_target_version="0.0.0",
            decided_by="@human",
            signer_fn=lambda _p: b"sig",
        ),
    )

    res = execute_merge_train(repo, "T-GEN-1", MergeOpts(default_branch="main", target_env="staging", target_unit_path="src"))
    assert res["status"] == "DONE"
    assert res["merged_main_sha"] is not None
    assert res["release_commit_sha"] is None
    assert StateStore.from_repo(repo).get_task("T-GEN-1")["state"] == "DONE"
    assert not any(m.startswith("odoo") or "odoo_stack" in m for m in sys.modules)
