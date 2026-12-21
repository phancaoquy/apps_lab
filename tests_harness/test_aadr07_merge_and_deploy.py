"""Tests for T-023 AADR-07 Atomic Merge-Train, Branch A/B deploy_receipts, Auto-Rollback, and ROLLBACK_FAILED."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

from harness.core.fsm.engine import FsmStartOpts, fsm_start, fsm_transition
from harness.core.fsm.merge_train import MergeOpts, _invoke_plugin_event, execute_merge_train
from harness.core.fsm.store import StateStore, Transition
from harness.core.review.decide import ReviewDecisionInput, record_review_decision
from harness.core.outer_fence import seal_static_gate_post_commit
from harness.core.validate_contract import sha256_file
from harness.plugins.verifiers.tla_tlc.trace_validator import validate_trace

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_deploy_module() -> Any:
    path = REPO_ROOT / "harness" / "plugins" / "deploy-harden" / "scripts" / "deploy.py"
    spec = importlib.util.spec_from_file_location("_test_deploy_harden", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_deploy_handler_requires_measured_deploy_and_rollback(tmp_path: Path) -> None:
    run = _load_deploy_module().run_aadr07
    ctx = {
        "repo_root": str(tmp_path),
        "task_id": "T-no-backend",
        "target_unit": "unit",
        "target_env": "test",
        "approved_worktree_sha": "a" * 40,
        "merged_main_sha": "b" * 40,
        "deployed_commit_sha": "b" * 40,
        "review_decision_sha256": "sha256:" + "0" * 64,
        "deployed_baseline": "none",
    }
    deployed = run({**ctx, "operation": "deploy"})
    assert deployed["status"] == "FAIL"
    assert not list((tmp_path / ".harness" / "runs").glob("*/deploy_receipt.*.json"))
    rolled_back = run({**ctx, "operation": "rollback"})
    assert rolled_back["status"] == "ROLLBACK_FAILED"
    assert not list((tmp_path / ".harness" / "runs").glob("*/deploy_receipt.*.json"))


def test_unknown_baseline_blocks_deploy_and_rollback_without_calling_adapter(tmp_path: Path) -> None:
    run = _load_deploy_module().run_aadr07

    def unexpected_call(*_args: Any) -> dict[str, Any]:
        raise AssertionError("An unknown baseline must not reach the adapter")

    ctx = {
        "repo_root": str(tmp_path), "task_id": "T-unknown", "target_unit": "unit",
        "target_env": "test", "deploy_fn": unexpected_call, "rollback_fn": unexpected_call,
    }
    for history in ({}, {"prior_releases": 0}):
        deploy = run({**ctx, **history, "operation": "deploy"})
        assert deploy["status"] == "BLOCKED"
        rollback = run({**ctx, **history, "operation": "rollback"})
        assert rollback["status"] == "ROLLBACK_FAILED"
        assert rollback["message"] == "Rollback baseline resolution failed closed"


def test_deploy_adapter_selection_and_response_binding(tmp_path: Path, monkeypatch: Any) -> None:
    module = _load_deploy_module()
    config_path = tmp_path / "harness" / "config.yaml"
    config_path.parent.mkdir()
    config_path.write_text(
        yaml.safe_dump({"plugins": {"deploy_harden": {"targets": {"staging": {"executable": sys.executable, "timeout_seconds": 15}}}}}),
        encoding="utf-8",
    )
    assert module.validate_deploy_adapter(tmp_path, "staging") is None
    assert module.validate_deploy_adapter(tmp_path, "production") is not None

    expected = {"target_env": "staging", "target_unit": "demo", "revision": "a" * 40, "changed": 0,
                "smoke_probes": {"positive_passed": 1, "positive_total": 1, "negative_blocked": 1, "negative_total": 1}}

    class Result:
        returncode = 0
        stdout = json.dumps(expected)

    def fake_run(command: list[str], **kwargs: Any) -> Result:
        assert command == [sys.executable]
        assert kwargs["text"] is True
        assert kwargs["timeout"] == 15
        assert "shell" not in kwargs
        request = json.loads(kwargs["input"])
        assert request["operation"] == "deploy"
        assert set(request) == {"schema_version", "operation", "target_env", "target_unit", "revision", "run_index"}
        return Result()

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    ctx = {"repo_root": str(tmp_path), "target_env": "staging", "target_unit": "demo", "deployed_commit_sha": "a" * 40}
    assert module._deploy_callback(ctx, 1) == expected


def test_disposable_adapter_replays_and_restores_prior_version(tmp_path: Path) -> None:
    module = _load_deploy_module()
    adapter_script = tmp_path / "adapter.py"
    adapter_script.write_text(
        """import json
import sys
from pathlib import Path

request = json.load(sys.stdin)
state = Path(__file__).with_name("installed.txt")
result = {key: request[key] for key in ("target_env", "target_unit", "revision")}
if request["operation"] == "rollback":
    target = request["rollback_target"]
    state.write_text(target, encoding="utf-8")
    result.update(restored=True, rollback_target=target)
else:
    version = "1.0.0" if request["revision"] == "a" * 40 else "1.1.0"
    changed = not state.exists() or state.read_text(encoding="utf-8") != version
    state.write_text(version, encoding="utf-8")
    result.update(
        changed=int(changed),
        smoke_probes={
            "positive_total": 1, "positive_passed": int(version == "1.0.0"),
            "negative_total": 1, "negative_blocked": 1,
        },
    )
print(json.dumps(result))
""",
        encoding="utf-8",
    )
    if os.name == "nt":
        executable = tmp_path / "adapter.cmd"
        executable.write_text(f'@"{sys.executable}" "%~dp0adapter.py"\n', encoding="utf-8")
    else:
        executable = adapter_script
        script_body = executable.read_text(encoding="utf-8")
        executable.write_text(f"#!{sys.executable}\n{script_body}", encoding="utf-8")
        executable.chmod(0o700)
    config_path = tmp_path / "harness" / "config.yaml"
    config_path.parent.mkdir()
    config_path.write_text(
        yaml.safe_dump({"plugins": {"deploy_harden": {"targets": {
            "local-fixture": {"executable": str(executable.resolve())},
        }}}}),
        encoding="utf-8",
    )
    ctx = {
        "repo_root": str(tmp_path), "target_env": "local-fixture", "target_unit": "demo",
        "task_id": "T-good", "deployed_baseline": "none", "deployed_version": "1.0.0",
        "deployed_commit_sha": "a" * 40, "approved_worktree_sha": "a" * 40,
        "merged_main_sha": "a" * 40, "review_decision_sha256": "sha256:" + "0" * 64,
    }
    assert module.run_aadr07_preflight(ctx) is None
    good = module.run_aadr07({**ctx, "operation": "deploy"})
    assert good["receipt"]["idempotency_run2_changed"] == 0
    next_ctx = {
        **ctx, "task_id": "T-bad", "deployed_baseline": None, "deployed_version": "1.1.0",
        "deployed_commit_sha": "b" * 40,
    }
    assert module.run_aadr07_preflight(next_ctx) is None
    assert module.run_aadr07({**next_ctx, "operation": "deploy"})["status"] == "FAIL"
    state = tmp_path / "installed.txt"
    assert state.read_text(encoding="utf-8") == "1.1.0"
    restored = module.run_aadr07({**next_ctx, "operation": "rollback"})
    assert restored["status"] == "ROLLED_BACK"
    assert restored["receipt"]["rollback_target_version"] == "1.0.0"
    assert state.read_text(encoding="utf-8") == "1.0.0"


def test_preflight_dispatches_to_registered_provider_only(tmp_path: Path) -> None:
    harness = tmp_path / "harness"
    plugin = harness / "plugins" / "local-deployment"
    plugin.mkdir(parents=True)
    (harness / "config.yaml").write_text("enabled_plugins: [local-deployment]\n", encoding="utf-8")
    (plugin / "plugin.json").write_text(
        json.dumps({
            "schema_version": 1, "id": "local-deployment", "version": "1.0.0",
            "kind": "deployment", "hook_handlers": [{
                "event": "AADR-07", "entrypoint": "local.py:deploy",
                "priority": 10, "timeout_ms": 1000,
            }],
        }),
        encoding="utf-8",
    )
    (plugin / "local.py").write_text(
        'def deploy(ctx):\n    raise AssertionError("should not run in preflight")\n\n'
        'def deploy_preflight(ctx):\n    return f"Unready target: {ctx[\'target_env\']}"\n',
        encoding="utf-8",
    )
    result = _invoke_plugin_event(tmp_path, "AADR-07", {"target_env": "sandbox"}, preflight=True)
    assert result == [{"plugin_id": "local-deployment", "errors": ["Unready target: sandbox"]}]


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
    (root / ".github").mkdir()
    key_path = root / ".harness" / "test_review_key"
    key_path.parent.mkdir()
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key_path)], check=True, capture_output=True)
    public_key = key_path.with_suffix(".pub").read_text(encoding="utf-8").strip()
    (root / ".github" / "allowed_signers").write_text(f'alice namespaces="odoo-harness-review" {public_key}\n', encoding="utf-8")
    from harness.checks.freeze_lock import collect_frozen_hashes

    (root / "HARNESS_LOCK.sha256").write_text(
        "# disposable test seal\n"
        + "".join(f"{digest}  {rel}\n" for rel, digest in collect_frozen_hashes(root).items()),
        encoding="utf-8",
        newline="\n",
    )
    subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "alice@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Alice"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "base"], cwd=root, check=True, capture_output=True)

    started = fsm_start(root, "T-820", FsmStartOpts(target_unit="u1", create_worktree=True))
    assert started.get("state") == "AADR01_WAIT_APPROVAL", started
    wt = (root / str(started["worktree_path"])).resolve()
    assert wt.is_dir(), started
    (wt / "src" / "u1" / "mod.py").write_text("X = 2\n", encoding="utf-8")
    subprocess.run(["git", "add", "src/u1/mod.py"], cwd=wt, check=True)
    subprocess.run(["git", "commit", "-m", "work W"], cwd=wt, check=True, capture_output=True)
    w_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=wt, check=True, capture_output=True, text=True).stdout.strip()

    run_dir = root / ".harness" / "runs" / "T-820"
    lock_path = wt / "docs" / "02_specs" / "u1" / "approval_lock.json"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text("{}", encoding="utf-8")
    static_path = seal_static_gate_post_commit(wt, "T-820", w_sha, None)
    proof = {
        "schema_version": 1, "task_id": "T-820", "commit_sha": w_sha,
        "approval_lock_sha256": sha256_file(lock_path), "dep_manifest_sha256": None, "static_gate_sha256": sha256_file(static_path),
        "precheck_passed": None, "evidence_dir": None, "media_sha256": None, "status": "PROVED",
        "idempotency": {"runs_executed": 2, "run_diff_empty": True, "orphaned_dbs": 0},
        "quantitative_proof": {"unit_ac": {"passed": 1, "failed": 0, "skipped": 0, "errors": 0}, "stack_unit": None, "passed_test_nodes": ["t::a"], "property_invariants": {"examples_tested": 0, "executed_property_ac_ids": [], "counterexamples": 0}, "golden_fixtures": {"datasets_checked": 0, "executed_golden_ac_ids": [], "cell_mismatches": 0}, "ui_ux_metrics": None},
        "stack_extensions": {},
    }
    (run_dir / "proof_state.json").write_text(json.dumps(proof), encoding="utf-8")
    rec = record_review_decision(root, ReviewDecisionInput(task_id="T-820", target_unit="u1", decision="APPROVED", release_approved=True, decided_by="alice", sign_key_path=key_path))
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
    def deploy(_ctx: dict[str, Any], _run: int) -> dict[str, Any]:
        return {"changed": 0, "smoke_probes": {"positive_passed": 1, "positive_total": 1, "negative_blocked": 1, "negative_total": 1}}

    out = execute_merge_train(root, "T-820", MergeOpts(target_unit_path="src/u1", deploy_extra={"deploy_fn": deploy, "deployed_baseline": "none"}))
    assert out["status"] == "DONE" and out["exit_code"] == 0, out
    assert out["receipt"]["idempotency_run2_changed"] == 0
    assert out["receipt"]["approved_worktree_sha"] == w_sha
    assert StateStore.from_repo(root).find_task_for_unit("u1") is None
    assert validate_trace(root / ".harness" / "runs" / "T-820" / "fsm_trace.jsonl", root) == []


def test_merge_train_rejects_invalid_signature_before_git_mutation(tmp_path: Path) -> None:
    root, _wt, _w_sha = _setup_branch_a_worktree(tmp_path)
    sig_path = root / ".harness" / "runs" / "T-820" / "review_decision.r1.json.sig"
    sig_path.write_bytes(b"invalid signature")
    before = subprocess.run(["git", "rev-parse", "main"], cwd=root, check=True, capture_output=True, text=True).stdout.strip()

    out = execute_merge_train(root, "T-820", MergeOpts(target_unit_path="src/u1"))

    after = subprocess.run(["git", "rev-parse", "main"], cwd=root, check=True, capture_output=True, text=True).stdout.strip()
    assert out["status"] == "PAUSED_HITL"
    assert before == after


def test_signed_rejection_and_stale_proof_leave_main_unchanged(tmp_path: Path) -> None:
    root, worktree, _ = _setup_branch_a_worktree(tmp_path)
    task_id = "T-820"
    key = root / ".harness" / "test_review_key"
    before = subprocess.check_output(["git", "rev-parse", "main"], cwd=root, text=True)
    result = record_review_decision(root, ReviewDecisionInput(
        task_id=task_id, target_unit="u1", decision="REJECTED", release_approved=False,
        decided_by="alice", sign_key_path=key, rejection_feedback="Revise the unit",
    ))
    assert result["exit_code"] == 0, result
    opts = MergeOpts(target_unit_path="src/u1", deploy_extra={"deploy_fn": lambda _ctx, _run: {}})
    assert execute_merge_train(root, task_id, opts)["status"] == "PAUSED_HITL"
    result = record_review_decision(root, ReviewDecisionInput(
        task_id=task_id, target_unit="u1", decision="APPROVED", release_approved=True,
        decided_by="alice", sign_key_path=key,
    ))
    assert result["exit_code"] == 0, result
    (worktree / "docs" / "02_specs" / "u1" / "approval_lock.json").write_text('{"changed":true}', encoding="utf-8")
    assert execute_merge_train(root, task_id, opts)["status"] == "PAUSED_HITL"
    assert subprocess.check_output(["git", "rev-parse", "main"], cwd=root, text=True) == before
    assert StateStore.from_repo(root).get_task(task_id)["state"] == "AADR06_WAIT_REVIEW"


def test_ac10_deploy_probe_fail_rollback_and_rollback_failed_receipt(tmp_path: Path) -> None:
    """AADR-07:AC-10: Probe fail runs Auto-Rollback cleanly; rollback crash synthesizes 18-field ROLLBACK_FAILED."""
    root, _wt, _w_sha = _setup_branch_a_worktree(tmp_path)

    def _bad_probe(_ctx: dict[str, Any], _run_idx: int) -> dict[str, Any]:
        return {"changed": 0, "smoke_probes": {"positive_passed": 0, "positive_total": 1, "negative_blocked": 1, "negative_total": 1}}

    rollback_targets = []

    def restore(_ctx: dict[str, Any], target: str | None) -> dict[str, Any]:
        rollback_targets.append(target)
        return {"ok": True}

    res_rb = execute_merge_train(root, "T-820", MergeOpts(target_unit_path="src/u1", deploy_extra={"deploy_fn": _bad_probe, "rollback_fn": restore, "deployed_baseline": "u1-1.0.0"}))
    assert res_rb["status"] == "CIRCUIT_OPEN" and res_rb["reason"] == "deploy_or_rollback_fail"
    assert res_rb["receipt"]["status"] == "ROLLED_BACK" and len(res_rb["receipt"]) == 18
    assert rollback_targets == ["u1-1.0.0"]

    root2, _wt2, _w2 = _setup_branch_a_worktree(tmp_path / "rb_fail")
    res_rbf = execute_merge_train(
        root2,
        "T-820",
        MergeOpts(target_unit_path="src/u1", deploy_extra={"deploy_fn": _bad_probe, "rollback_fn": lambda _c, _p: {"ok": False, "error": "boom"}, "deployed_baseline": "none"}),
    )
    assert res_rbf["status"] == "CIRCUIT_OPEN" and res_rbf["reason"] == "rollback_failed"
    assert res_rbf["receipt"]["status"] == "ROLLBACK_FAILED" and len(res_rbf["receipt"]) == 18
