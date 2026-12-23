"""AADR-07 Part A2: Stage-aware fsm unlock (RESUME_ROUTER) and crash-safe fsm abort."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from harness.checks.freeze_lock import (
    check_harness_write_lock,
    verify_harness_lock_file,
)
from harness.core.fsm.engine import fsm_transition
from harness.core.fsm.merge_train import merge_train_lock
from harness.core.fsm.rebase_helpers import rebase_worktree_for_retry
from harness.core.fsm.store import StateStore, Transition

NON_UNLOCKABLE_REASONS = frozenset({"bridge_validation_fail", "merge_crash_dirty_main", "rollback_failed"})
TIMEOUT_OR_CONTRACT = frozenset({"verifier_timeout", "baseline_or_contract_error"})
CONFLICT_REASONS = frozenset({"merge_conflict_or_drift", "merge_crash_recovered"})


@dataclass(frozen=True)
class UnlockOpts:
    """Parameters for HITL-3 fsm unlock."""

    by_user: str
    deployed_baseline: str | None = None
    default_branch: str = "main"


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=str(cwd), check=False, capture_output=True, text=True, encoding="utf-8", errors="replace")


def _config_default_branch(root: Path) -> str:
    """Read `git.default_branch` from harness/config.yaml (fallback `main`)."""
    cfg = root / "harness" / "config.yaml"
    try:
        raw = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
        branch = (raw.get("git") or {}).get("default_branch")
    except (OSError, ValueError, AttributeError, yaml.YAMLError):
        return "main"
    return str(branch) if isinstance(branch, str) and branch.strip() else "main"


def _route_resume_target(repo_root: Path, wt: Path, task: dict[str, Any], default_branch: str) -> str:
    last = str(task.get("last_active_state") or "INIT")
    reason = str(task.get("circuit_trip_reason") or "")
    if task.get("merged_main_sha") is not None:
        return "AADR07_DEPLOY" if last == "AADR07_DEPLOY" or task.get("release_commit_sha") is not None else "AADR08_MERGE_RELEASE"
    if last == "AADR08_MERGE_RELEASE":
        if reason in {"main_dirty_or_wrong_branch", *TIMEOUT_OR_CONTRACT}:
            return "AADR08_MERGE_RELEASE"
        if reason in CONFLICT_REASONS:
            return rebase_worktree_for_retry(repo_root, wt, task, default_branch=default_branch)
    if last == "AADR05_KERNEL_PROOF" and reason in TIMEOUT_OR_CONTRACT:
        return "AADR05_KERNEL_PROOF"
    if last in {"AADR05_KERNEL_PROOF", "AADR06_WAIT_REVIEW"}:
        base_sha = task.get("pre_exec_base_sha")
        if base_sha and (wt / ".git").exists():
            _git(wt, "reset", "--soft", str(base_sha))
        StateStore.from_repo(repo_root).update_task(str(task["task_id"]), approved_worktree_sha=None)
        return "AADR04_EXEC_LOOP"
    return last


def fsm_unlock(repo_root: Path, task_id: str, opts: UnlockOpts) -> dict[str, Any]:
    """HITL-3 unlock from CIRCUIT_OPEN via stage-aware RESUME_ROUTER (forbidden for agents)."""
    if os.environ.get("ODOO_HARNESS_AGENT") == "1":
        return {"status": "DENIED", "exit_code": 1, "message": "fsm unlock is forbidden for workers"}
    root = repo_root.resolve()
    if (root / "HARNESS_LOCK.sha256").is_file() and (verify_harness_lock_file(root) or check_harness_write_lock(root)):
        return {"status": "TAMPER_ABORT", "exit_code": 30, "message": "guard-freeze failed before unlock"}

    store = StateStore.from_repo(root)
    task = store.get_task(task_id)
    if task is None:
        raise KeyError(f"Unknown task_id: {task_id}")
    if task["state"] != "CIRCUIT_OPEN":
        return {"status": "CONTRACT_ERROR", "exit_code": 2, "message": f"Task state {task['state']} is not CIRCUIT_OPEN"}
    if task.get("pre_merge_main_sha") is not None or str(task.get("circuit_trip_reason") or "") in NON_UNLOCKABLE_REASONS:
        return {"status": "CONTRACT_ERROR", "exit_code": 2, "message": "Circuit trip is non-unlockable (abort required)"}
    if int(task.get("unlock_count") or 0) >= 3:
        return {"status": "CONTRACT_ERROR", "exit_code": 2, "message": "Max unlock_count (3) exhausted"}

    if opts.deployed_baseline is not None:
        store.update_task(task_id, deployed_baseline=opts.deployed_baseline)
        task = store.get_task(task_id) or task

    wt = (root / str(task["worktree_path"])).resolve() if task.get("worktree_path") else root
    target = _route_resume_target(root, wt, task, opts.default_branch)
    next_unlock = int(task.get("unlock_count") or 0) + 1
    store.update_task(
        task_id,
        unlock_count=next_unlock,
        last_fail_key=None,
        ac_attempt=0,
        pre_exec_stage_attempts=0,
        qa_post_code_epoch_failures=0,
        review_epoch_rejections=0,
        epoch_failed_attempts=0,
        consecutive_identical_fail=0,
        circuit_trip_reason=None,
    )
    hitl1 = target not in {"INIT", "AADR01_WAIT_APPROVAL"}
    snap = {
        "hitl1_locked": hitl1,
        "unlocked_by": opts.by_user,
        "proved": target in {"AADR06_WAIT_REVIEW", "AADR08_MERGE_RELEASE", "AADR07_DEPLOY"},
        "hitl4_w": task.get("approved_worktree_sha"),
        "merged_m": task.get("merged_main_sha"),
        "second_parent_m": task.get("approved_worktree_sha") if task.get("merged_main_sha") else None,
        "unit_diff_wm_empty": True if task.get("merged_main_sha") else None,
    }
    fsm_transition(root, task_id, Transition("CIRCUIT_OPEN", target, 0, snap))
    return {"status": "UNLOCKED", "exit_code": 0, "state": target, "unlock_count": next_unlock}


def _reconcile_main_on_abort(root: Path, task: dict[str, Any], *, keep_main: bool, default_branch: str) -> int:
    pre_m = task.get("pre_merge_main_sha")
    if pre_m is None:
        return 0
    with merge_train_lock(root):
        return _reconcile_locked(root, task, str(pre_m), keep_main=keep_main, default_branch=default_branch)


def _reconcile_locked(root: Path, task: dict[str, Any], pre_m: str, *, keep_main: bool, default_branch: str) -> int:
    tid = str(task["task_id"])
    if keep_main:
        StateStore.from_repo(root).update_task(tid, pre_merge_main_sha=None, expected_git_tag=None, merged_main_sha=None)
        return 0
    sym = _git(root, "symbolic-ref", "--short", "HEAD").stdout.strip()
    head_sha = _git(root, "rev-parse", "HEAD").stdout.strip()
    p1_proc = _git(root, "rev-parse", "HEAD^1")
    p1 = p1_proc.stdout.strip() if p1_proc.returncode == 0 else ""
    if sym != default_branch or (head_sha != pre_m and p1 != pre_m):
        return 2
    _git(root, "merge", "--abort")
    if _git(root, "reset", "--hard", pre_m).returncode != 0:
        return 2
    tag = task.get("expected_git_tag")
    if tag and _git(root, "rev-parse", "-q", "--verify", f"refs/tags/{tag}").returncode == 0:
        _git(root, "tag", "-d", str(tag))
    StateStore.from_repo(root).update_task(tid, pre_merge_main_sha=None, expected_git_tag=None, merged_main_sha=None)
    return 0


def fsm_abort(
    repo_root: Path,
    task_id: str,
    *,
    keep_main: bool = False,
    by_user: str | None = None,
) -> dict[str, Any]:
    """Crash-safe abort from any non-terminal state, reclaiming locks and optional worktree."""
    if keep_main and os.environ.get("ODOO_HARNESS_AGENT") == "1":
        return {"status": "DENIED", "exit_code": 1, "message": "fsm abort --keep-main is human-only"}
    root = repo_root.resolve()
    store = StateStore.from_repo(root)
    task = store.get_task(task_id)
    if task is None:
        raise KeyError(f"Unknown task_id: {task_id}")
    if task["state"] in {"DONE", "ABORTED"}:
        return {"status": "CONTRACT_ERROR", "exit_code": 2, "message": f"Task already terminal: {task['state']}"}

    rc = _reconcile_main_on_abort(root, task, keep_main=keep_main, default_branch=_config_default_branch(root))
    if rc != 0:
        return {"status": "GUARD_MISMATCH", "exit_code": 2, "message": "HEAD/ancestry mismatch; verify main and re-run with --keep-main --by <user>"}

    wt_rel = str(task.get("worktree_path") or "")
    if wt_rel and wt_rel != ".":
        wt = (root / wt_rel).resolve()
        if wt.exists():
            _git(root, "worktree", "remove", "--force", str(wt))
            if wt.exists():
                shutil.rmtree(wt, ignore_errors=True)
    store.release_unit_lock(task_id, str(task["target_unit"]))
    store.update_task(task_id, debug_gate_state=None)
    fsm_transition(root, task_id, Transition(str(task["state"]), "ABORTED", 0, {"aborted_by": by_user or "human"}))
    return {"status": "ABORTED", "exit_code": 0, "state": "ABORTED"}
