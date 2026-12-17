"""Atomic Merge-Train (OS merge_train.lock + Branch A/B + Bridge + Deploy/Rollback)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness.core.fsm.engine import fsm_transition
from harness.core.fsm.store import StateStore, Transition, resolve_harness_dir
from harness.core.plugin_loader import load_enabled_plugins, ordered_handlers
from harness.core.validate_contract import (
    BridgeInput,
    validate_dual_sha_bridge,
    validate_post_deploy,
)
from harness.core.validate_contract.stage_chain import (
    latest_review_decision,
    sha256_file,
)


@dataclass(frozen=True)
class MergeOpts:
    """Options for execute_merge_train."""

    default_branch: str = "main"
    target_env: str | None = None
    target_unit_path: str = ""
    deploy_extra: dict[str, Any] | None = None


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=str(cwd), check=False, capture_output=True, text=True, encoding="utf-8", errors="replace")


def _lock_fd_nb(fd: int, *, acquire: bool) -> None:
    if os.name == "nt":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK if acquire else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, (fcntl.LOCK_EX | fcntl.LOCK_NB) if acquire else fcntl.LOCK_UN)


@contextmanager
def merge_train_lock(repo_root: Path, timeout_sec: float = 30.0) -> Iterator[Path]:
    """Acquire primary-repo OS file lock <git-common-dir>/.harness/merge_train.lock (rejecting UNC)."""
    h_dir = resolve_harness_dir(repo_root)
    if str(h_dir).startswith(("\\\\", "//")):
        raise RuntimeError(f"CONTRACT_ERROR: UNC path unsupported for merge_train.lock: {h_dir}")
    h_dir.mkdir(parents=True, exist_ok=True)
    lock_file = h_dir / "merge_train.lock"
    if not lock_file.exists():
        lock_file.write_bytes(b"\x00")
    fh = lock_file.open("r+b")
    waiter = threading.Event()
    deadline = time.monotonic() + timeout_sec
    acquired = False
    try:
        while not acquired:
            try:
                _lock_fd_nb(fh.fileno(), acquire=True)
                acquired = True
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise TimeoutError("LOCK_CONFLICT: merge_train.lock timeout") from exc
                waiter.wait(0.05)
        yield lock_file
    finally:
        if acquired:
            try:
                _lock_fd_nb(fh.fileno(), acquire=False)
            except OSError:
                pass
        fh.close()


def _invoke_plugin_event(
    root: Path, event: str, ctx: dict[str, Any], *, preflight: bool = False
) -> list[dict[str, Any]]:
    if not ((root / "harness" / "config.yaml").is_file() and (root / "harness" / "plugins").is_dir()):
        return []
    plugins = load_enabled_plugins(root)
    pmap = {p.plugin_id: p for p in plugins}
    out: list[dict[str, Any]] = []
    for h in ordered_handlers(plugins, event):
        rel_py, fn_name = h.entrypoint.split(":", 1)
        target = (pmap[h.plugin_id].plugin_dir / rel_py).resolve()
        key = f"_aadr07_mt_{hashlib.sha256(str(target).encode('utf-8')).hexdigest()[:10]}"
        mod = sys.modules.get(key)
        if mod is None:
            spec = importlib.util.spec_from_file_location(key, str(target))
            if spec is None or spec.loader is None:
                continue
            mod = importlib.util.module_from_spec(spec)
            sys.modules[key] = mod
            spec.loader.exec_module(mod)
        if preflight:
            # An event handler may expose a side-effect-free companion check.
            check = getattr(mod, f"{fn_name}_preflight", None)
            if callable(check):
                error = check(ctx)
                if error:
                    out.append({"plugin_id": h.plugin_id, "errors": [str(error)]})
            continue
        res = getattr(mod, fn_name)(ctx)
        if isinstance(res, dict):
            out.append({"plugin_id": h.plugin_id, **res})
        elif event == "ReleaseValidate" and isinstance(res, list):
            out.append({"plugin_id": h.plugin_id, "errors": res})
    return out


def _release_errors(root: Path, context: dict[str, Any]) -> list[str]:
    return [
        str(error)
        for result in _invoke_plugin_event(root, "ReleaseValidate", context)
        for error in (result.get("errors") or [])
    ]


def _release_proof_errors(root: Path, run_dir: Path, task: dict[str, Any], commit_sha: str) -> list[str]:
    from harness.core.verify.runner import validate_aadr05_proved

    worktree = (root / str(task["worktree_path"])).resolve()
    unit = str(task["target_unit"])
    proof_path = run_dir / "proof_state.json"
    spec_dir = worktree / "docs" / "02_specs" / unit
    paths = {
        "approval_lock_sha256": spec_dir / "approval_lock.json",
        "static_gate_sha256": run_dir / "static_gate.json",
        "dep_manifest_sha256": run_dir / "dep_manifest.json",
    }
    if not proof_path.is_file() or not all(path.is_file() for key, path in paths.items() if key != "dep_manifest_sha256"):
        return ["Release proof is missing a required artifact"]
    proof = json.loads(proof_path.read_text(encoding="utf-8"))
    gate = json.loads(paths["static_gate_sha256"].read_text(encoding="utf-8"))
    if proof.get("commit_sha") != commit_sha or proof.get("task_id") != task["task_id"]:
        return ["Kernel proof does not match the approved task and commit"]
    if gate.get("status") != "PASS" or gate.get("commit_sha") != commit_sha or gate.get("task_id") != task["task_id"]:
        return ["Static gate does not match the approved task and commit"]
    expected = {key: sha256_file(path) if path.is_file() else None for key, path in paths.items()}
    if any(proof.get(key) != digest for key, digest in expected.items()) or gate.get("dep_manifest_sha256") != expected["dep_manifest_sha256"]:
        return ["Kernel proof does not bind the current approval, static gate, and dependency evidence"]
    return validate_aadr05_proved(worktree, unit, proof)


def _rollback_crashed_prior(root: Path, store: StateStore, default_branch: str) -> dict[str, Any] | None:
    old = store.find_crashed_merge_task()
    if old is None:
        return None
    old_id = str(old["task_id"])
    reason = str(old.get("circuit_trip_reason") or "")
    if old["state"] == "TAMPER_ABORT" or reason == "merge_crash_dirty_main":
        return {"status": "LOCK_CONFLICT", "exit_code": 2, "reason": "stale_crash_main_dirty"}
    pre_m = str(old["pre_merge_main_sha"])
    sym = _git(root, "symbolic-ref", "--short", "HEAD").stdout.strip()
    head = _git(root, "rev-parse", "HEAD").stdout.strip()
    p1 = _git(root, "rev-parse", "HEAD^1").stdout.strip()
    if sym != default_branch or (head != pre_m and p1 != pre_m):
        store.update_task(old_id, circuit_trip_reason="merge_crash_dirty_main")
        fsm_transition(root, old_id, Transition(str(old["state"]), "CIRCUIT_OPEN", 2, {"reason": "merge_crash_dirty_main"}))
        return {"status": "LOCK_CONFLICT", "exit_code": 2, "reason": "stale_crash_main_dirty"}
    _git(root, "merge", "--abort")
    _git(root, "reset", "--hard", pre_m)
    if old.get("expected_git_tag"):
        _git(root, "tag", "-d", str(old["expected_git_tag"]))
    store.update_task(old_id, pre_merge_main_sha=None, expected_git_tag=None, merged_main_sha=None, circuit_trip_reason="merge_crash_recovered")
    fsm_transition(root, old_id, Transition(str(old["state"]), "CIRCUIT_OPEN", 20, {"reason": "merge_crash_recovered"}))
    return None


def _rollback_merge_and_trip(root: Path, store: StateStore, task_id: str, reason: str) -> dict[str, Any]:
    task = store.get_task(task_id) or {}
    pre_m = task.get("pre_merge_main_sha")
    if pre_m:
        _git(root, "merge", "--abort")
        _git(root, "reset", "--hard", str(pre_m))
    if task.get("expected_git_tag"):
        _git(root, "tag", "-d", str(task["expected_git_tag"]))
    store.update_task(task_id, pre_merge_main_sha=None, expected_git_tag=None, merged_main_sha=None, release_commit_sha=None, circuit_trip_reason=reason)
    fsm_transition(root, task_id, Transition(str(task.get("state") or "AADR08_MERGE_RELEASE"), "CIRCUIT_OPEN", 20, {"reason": reason}))
    return {"status": "CIRCUIT_OPEN", "exit_code": 20, "reason": reason}


def _run_merge_step(root: Path, task_id: str, dec: dict[str, Any], opts: MergeOpts) -> tuple[str | None, str | None, str | None, dict[str, Any] | None]:
    store = StateStore.from_repo(root)
    if (err := _rollback_crashed_prior(root, store, opts.default_branch)) is not None:
        return None, None, None, err
    if _git(root, "symbolic-ref", "--short", "HEAD").stdout.strip() != opts.default_branch or _git(root, "status", "--porcelain").stdout.strip():
        return None, None, None, _rollback_merge_and_trip(root, store, task_id, "main_dirty_or_wrong_branch")

    w_sha = str(dec["approved_worktree_sha"])
    pre_m = _git(root, "rev-parse", opts.default_branch).stdout.strip()
    mb = _git(root, "merge-base", opts.default_branch, w_sha).stdout.strip()
    unit_p = opts.target_unit_path.strip("/")
    if mb and _git(root, "diff", "--name-only", mb, opts.default_branch, "--", unit_p).stdout.strip():
        return None, None, None, _rollback_merge_and_trip(root, store, task_id, "merge_conflict_or_drift")

    cand_tag = f"{(store.get_task(task_id) or {})['target_unit']}-{dec['approved_target_version']}" if dec.get("approved_target_version") else None
    if cand_tag and _git(root, "rev-parse", "--verify", f"refs/tags/{cand_tag}").returncode == 0:
        return None, None, None, _rollback_merge_and_trip(root, store, task_id, "merge_conflict_or_drift")

    store.update_task(task_id, pre_merge_main_sha=pre_m, expected_git_tag=cand_tag)
    if _git(root, "merge", "--no-ff", "-m", f"merge({task_id}): merge {w_sha[:8]}", w_sha).returncode != 0:
        return None, None, None, _rollback_merge_and_trip(root, store, task_id, "merge_conflict_or_drift")
    m_sha = _git(root, "rev-parse", "HEAD").stdout.strip()
    if _git(root, "diff", "--name-only", w_sha, m_sha, "--", unit_p).stdout.strip():
        return None, None, None, _rollback_merge_and_trip(root, store, task_id, "merge_conflict_or_drift")

    r_sha = None
    rel_hash = None
    if dec.get("approved_target_version"):
        rel_out = _invoke_plugin_event(root, "AADR-08", {"repo_root": str(root), "task_id": task_id, "target_unit": (store.get_task(task_id) or {})["target_unit"], "approved_target_version": dec["approved_target_version"], "approved_worktree_sha": w_sha, "merged_main_sha": m_sha})
        if rel_out and int(rel_out[-1].get("exit_code", 0)) != 0:
            return None, None, None, _rollback_merge_and_trip(root, store, task_id, "merge_conflict_or_drift")
        if rel_out and rel_out[-1].get("release_commit_sha"):
            r_sha = str(rel_out[-1]["release_commit_sha"])
            rel_hash = rel_out[-1].get("release_entry_hash")
    task = store.get_task(task_id) or {}
    bridge = BridgeInput(
        task_id=task_id, target_unit=str(task["target_unit"]), target_unit_path=unit_p,
        target_env=opts.target_env or str(task["target_env"]), merged_main_sha=m_sha, release_commit_sha=r_sha,
    )
    run_dir = resolve_harness_dir(root) / "runs" / task_id
    if validate_dual_sha_bridge(root, run_dir, bridge, release_validator=lambda ctx: _release_errors(root, ctx)):
        return None, None, None, _rollback_merge_and_trip(root, store, task_id, "bridge_validation_fail")
    store.update_task(task_id, merged_main_sha=m_sha, release_commit_sha=r_sha, pre_merge_main_sha=None, expected_git_tag=None)
    return m_sha, r_sha, rel_hash, None


def _synthesize_rollback_failed(root: Path, store: StateStore, base_ctx: dict[str, Any], tid: str) -> dict[str, Any]:
    env = str(base_ctx["target_env"])
    rec = {
        "schema_version": 1, "receipt_seq": store.next_receipt_seq(), "task_id": tid, "target_unit": str(base_ctx["target_unit"]),
        "target_env": env, "deployed_version": base_ctx.get("deployed_version"), "approved_worktree_sha": str(base_ctx["approved_worktree_sha"]),
        "merged_main_sha": str(base_ctx["merged_main_sha"]), "deployed_commit_sha": str(base_ctx["deployed_commit_sha"]),
        "review_decision_sha256": str(base_ctx["review_decision_sha256"]), "release_entry_hash": base_ctx.get("release_entry_hash"),
        "git_tag": base_ctx.get("git_tag"), "idempotency_run2_changed": None, "rollback_target_version": None, "rollback_target_commit_sha": None,
        "status": "ROLLBACK_FAILED", "completed_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"), "stack_extensions": {},
    }
    p = resolve_harness_dir(root) / "runs" / tid / f"deploy_receipt.{env}.json"
    p.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8", newline="\n")
    store.update_task(tid, circuit_trip_reason="rollback_failed")
    fsm_transition(root, tid, Transition("AADR07_DEPLOY", "CIRCUIT_OPEN", 20, {"reason": "rollback_failed"}))
    return {"status": "CIRCUIT_OPEN", "exit_code": 20, "reason": "rollback_failed", "receipt": rec}


def _passthrough_branch_a(root: Path, store: StateStore, ctx: dict[str, Any]) -> dict[str, Any]:
    env = str(ctx["target_env"])
    rec = {
        "schema_version": 1, "receipt_seq": store.next_receipt_seq(), "task_id": str(ctx["task_id"]), "target_unit": str(ctx["target_unit"]),
        "target_env": env, "deployed_version": None, "approved_worktree_sha": str(ctx["approved_worktree_sha"]),
        "merged_main_sha": str(ctx["merged_main_sha"]), "deployed_commit_sha": str(ctx["deployed_commit_sha"]),
        "review_decision_sha256": str(ctx["review_decision_sha256"]), "release_entry_hash": None, "git_tag": None,
        "idempotency_run2_changed": 0, "rollback_target_version": None, "rollback_target_commit_sha": None,
        "status": "DEPLOYED", "completed_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"), "stack_extensions": {},
    }
    p = resolve_harness_dir(root) / "runs" / str(ctx["task_id"]) / f"deploy_receipt.{env}.json"
    p.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"status": "DEPLOYED", "exit_code": 0, "receipt": rec}


def execute_merge_train(repo_root: Path, task_id: str, opts: MergeOpts) -> dict[str, Any]:
    """Execute AADR06_WAIT_REVIEW -> AADR08_MERGE_RELEASE -> AADR07_DEPLOY -> DONE atomically."""
    root = repo_root.resolve()
    store = StateStore.from_repo(root)
    task = store.get_task(task_id)
    if task is None:
        raise KeyError(f"Unknown task_id: {task_id}")
    resumable_merge = task["state"] == "AADR08_MERGE_RELEASE" and not task.get("merged_main_sha")
    if task["state"] != "AADR06_WAIT_REVIEW" and not resumable_merge:
        return {
            "status": "BLOCKED",
            "exit_code": 2,
            "message": f"Merge-Train requires AADR06_WAIT_REVIEW, found {task.get('state')!r}",
        }
    run_dir = resolve_harness_dir(root) / "runs" / task_id
    dec_p = latest_review_decision(run_dir)
    if dec_p is None:
        return {"status": "PAUSED_HITL", "exit_code": 10, "message": "Missing review_decision"}
    env = opts.target_env or str(task.get("target_env") or "staging")
    injected_deploy = callable((opts.deploy_extra or {}).get("deploy_fn"))
    if not injected_deploy:
        preflight_ctx = {
            "repo_root": str(root), "task_id": task_id, "target_unit": task["target_unit"],
            "target_env": env, "deployed_baseline": task.get("deployed_baseline"),
        }
        capability_errors = [
            error
            for result in _invoke_plugin_event(root, "AADR-07", preflight_ctx, preflight=True)
            for error in result["errors"]
        ]
        if capability_errors:
            return {"status": "PAUSED_HITL", "exit_code": 10, "errors": capability_errors}
    with merge_train_lock(root):
        from harness.core.review.decide import validate_aadr06

        approval = validate_aadr06(root, task_id, str(task["target_unit"]))
        if approval.get("status") != "PASS":
            return {"status": "PAUSED_HITL", "exit_code": 10, "errors": approval.get("errors", [])}
        dec = approval["decision"]
        if dec.get("decision") != "APPROVED" or dec.get("release_approved") is not True:
            return {"status": "PAUSED_HITL", "exit_code": 10, "errors": ["Signed release approval is required before merge"]}
        w_sha = str(dec["approved_worktree_sha"])
        proof_errors = _release_proof_errors(root, run_dir, task, w_sha)
        if proof_errors:
            return {"status": "PAUSED_HITL", "exit_code": 10, "errors": proof_errors}
        if not resumable_merge:
            fsm_transition(root, task_id, Transition("AADR06_WAIT_REVIEW", "AADR08_MERGE_RELEASE", 0, {"hitl1_locked": True, "hitl4_w": w_sha, "proved": True}))
        m_sha, r_sha, rel_hash, err = _run_merge_step(root, task_id, dec, opts)
        if err is not None or m_sha is None:
            return err or {"status": "CIRCUIT_OPEN", "exit_code": 20}

    snap = {"hitl1_locked": True, "proved": True, "hitl4_w": w_sha, "merged_m": m_sha, "second_parent_m": w_sha, "unit_diff_wm_empty": True}
    fsm_transition(root, task_id, Transition("AADR08_MERGE_RELEASE", "AADR07_DEPLOY", 0, snap))

    unit = str(task["target_unit"])
    bridge = BridgeInput(task_id=task_id, target_unit=unit, target_unit_path=opts.target_unit_path, target_env=env, merged_main_sha=m_sha, release_commit_sha=r_sha)
    if validate_dual_sha_bridge(root, run_dir, bridge):
        store.update_task(task_id, circuit_trip_reason="bridge_validation_fail")
        fsm_transition(root, task_id, Transition("AADR07_DEPLOY", "CIRCUIT_OPEN", 20, {"reason": "bridge_validation_fail"}))
        return {"status": "CIRCUIT_OPEN", "exit_code": 20, "reason": "bridge_validation_fail"}

    d_ctx = {
        "repo_root": str(root), "task_id": task_id, "target_unit": unit, "target_env": env,
        "deployed_version": dec.get("approved_target_version"), "approved_worktree_sha": w_sha,
        "merged_main_sha": m_sha, "deployed_commit_sha": r_sha or m_sha,
        "review_decision_sha256": sha256_file(dec_p), "release_entry_hash": rel_hash,
        "git_tag": f"{unit}-{dec['approved_target_version']}" if dec.get("approved_target_version") else None,
        "deployed_baseline": task.get("deployed_baseline"), **(opts.deploy_extra or {}),
    }
    res = _invoke_plugin_event(root, "AADR-07", {**d_ctx, "operation": "deploy"})
    dep_out = res[-1] if res else _passthrough_branch_a(root, store, d_ctx)
    if dep_out.get("status") != "DEPLOYED" or validate_post_deploy(root, run_dir, bridge):
        rb_res = _invoke_plugin_event(root, "AADR-07", {**d_ctx, "operation": "rollback"})
        rb_out = rb_res[-1] if rb_res else {"status": "ROLLBACK_FAILED"}
        if rb_out.get("status") != "ROLLED_BACK":
            return _synthesize_rollback_failed(root, store, d_ctx, task_id)
        store.update_task(task_id, circuit_trip_reason="deploy_or_rollback_fail")
        fsm_transition(root, task_id, Transition("AADR07_DEPLOY", "CIRCUIT_OPEN", 20, {"reason": "deploy_or_rollback_fail"}))
        return {"status": "CIRCUIT_OPEN", "exit_code": 20, "reason": "deploy_or_rollback_fail", "receipt": rb_out.get("receipt")}

    fsm_transition(root, task_id, Transition("AADR07_DEPLOY", "DONE", 0, snap))
    store.release_unit_lock(task_id, unit)
    return {"status": "DONE", "exit_code": 0, "merged_main_sha": m_sha, "release_commit_sha": r_sha, "receipt": dep_out.get("receipt")}
