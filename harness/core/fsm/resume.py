"""Trusted continuation of the persisted single-agent lifecycle."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from harness.checks.freeze_lock import verify_harness_lock_file
from harness.core.fsm.engine import (
    _check_stage2_ready,
    _is_harness_unsealed,
    _load_config,
    apply_review_rejection,
    fsm_transition,
    project_stage_skills,
    validate_qa_review_round,
)
from harness.core.fsm.merge_train import (
    MergeOpts,
    _invoke_plugin_event,
    _lock_fd_nb,
    execute_merge_train,
)
from harness.core.fsm.store import (
    ScopeLockConflictError,
    StateStore,
    Transition,
    resolve_harness_dir,
)
from harness.core.outer_fence import run_outer_fence, seal_static_gate_post_commit
from harness.core.plugin_loader import has_hook, load_enabled_plugins
from harness.core.review.decide import validate_aadr06
from harness.core.review.render import render_review_report
from harness.core.validate_contract import (
    BridgeInput,
    load_schema_registry,
    sha256_file,
    validate_artifact,
    validate_dual_sha_bridge,
    validate_post_deploy,
)
from harness.core.verify.fast_tier import resolve_unit_dir
from harness.core.verify.runner import (
    FullOptions,
    run_verify_fast,
    run_verify_full,
    validate_aadr05_proved,
)


def _result(state: str, code: int, message: str = "", **fields: Any) -> dict[str, Any]:
    statuses = {0: "DONE", 1: "BLOCKED", 2: "CONTRACT_ERROR", 10: "PAUSED", 20: "CIRCUIT_OPEN", 30: "TAMPER_ABORT"}
    return {"state": state, "status": statuses.get(code, "BLOCKED"), "exit_code": code, "message": message, **fields}


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, encoding="utf-8").stdout.strip()


def _host_review_capabilities() -> dict[str, bool]:
    """Read the trusted resume host's explicit isolated-review configuration."""
    return {
        "native_isolated_review": os.environ.get("ODOO_HARNESS_NATIVE_ISOLATED_REVIEW") == "1",
        "configured_isolated_runner": os.environ.get("ODOO_HARNESS_CONFIGURED_ISOLATED_RUNNER") == "1",
    }


class TaskRun:
    def __init__(self, root: Path, worktree: Path, run_dir: Path, unit: str, tid: str) -> None:
        self.root, self.worktree, self.run_dir, self.unit, self.tid = root, worktree, run_dir, unit, tid
        self.ac_path = worktree / "docs" / "02_specs" / unit / "ac_contract.json"

    def hook(self, event: str, **extra: Any) -> tuple[int, list[dict[str, Any]]]:
        if event == "QAReview":
            extra["review_capabilities"] = _host_review_capabilities()
        results = _invoke_plugin_event(self.root, event, {
            "repo_root": str(self.worktree), "target_unit": self.unit, "unit": self.unit,
            "run_dir": str(self.run_dir), "task_id": self.tid, "active_task_id": self.tid, **extra,
        })
        failures = [item for item in results if int(item.get("exit_code", 0)) or item.get("status") in {"FAIL", "BLOCKED"}]
        ba_ids = {p.plugin_id for p in load_enabled_plugins(self.root) if p.manifest.get("kind") == "ba"}
        if event == "AADR-01" and not any(item.get("plugin_id") in ba_ids for item in results):
            return 2, [{"message": "Spec approval requires an enabled BA validation provider"}]
        return max((int(item.get("exit_code") or 1) for item in failures), default=0), failures

    def move(self, state: str, destination: str, **guard: Any) -> None:
        code = 30 if destination == "TAMPER_ABORT" else 0
        if code == 0:
            project_stage_skills(self.root, self.worktree, self.tid, destination)
        fsm_transition(self.root, self.tid, Transition(state, destination, code, guard))


def _approve_spec(run: TaskRun, state: str, ac: dict[str, Any]) -> dict[str, Any] | None:
    lock_path = run.ac_path.with_name("approval_lock.json")
    qa: dict[str, Any] = {}
    if has_hook(load_enabled_plugins(run.root), "QAReview"):
        qa = validate_qa_review_round(run.root, run.tid, "pre_tdd", ac_path=run.ac_path)
        if qa["status"] != "PASS":
            _, requests = run.hook("QAReview", phase="pre_tdd", work_kind=ac["work_kind"], ac_contract_path=str(run.ac_path))
            return _result(state, int(qa["exit_code"]), "Independent pre-TDD review is pending", errors=qa["errors"], review_requests=requests)
    if not lock_path.is_file():
        return _result(state, 10, "HITL-1 spec approval is pending")
    code, errors = run.hook("AADR-01", require_lock=True)
    if code:
        return _result(state, code, "Spec approval checks failed", violations=errors)
    if qa and json.loads(lock_path.read_text(encoding="utf-8")).get("qa_pre_tdd_sha256") != qa["qa_sha256"]:
        return _result(state, 1, "Spec approval does not bind the current pre-TDD review")
    if not _check_stage2_ready(run.root, run.unit):
        return _result(state, 2, "Stage 2 is required by the enabled configuration")
    run.move(state, "AADR02_DESIGN_GATE", hitl1_locked=True, work_kind=ac["work_kind"])
    return None


def _prepare(run: TaskRun, state: str, ac: dict[str, Any], store: StateStore) -> dict[str, Any] | None:
    if state == "AADR02_DESIGN_GATE":
        code, errors = run.hook("AADR-02", repo_root=str(run.root), tid=run.tid)
        if not code:
            code, errors = run.hook("DesignValidate", repo_root=str(run.root))
        if code:
            return _result(state, code, "Design gate pending or failed", violations=errors)
        run.move(state, "AADR03_DEP_GATE", hitl1_locked=True)
        return None
    code, errors = run.hook("AADR-03", write_artifact=True)
    if code:
        return _result(state, code, "Dependency gate failed", violations=errors)
    if _git(run.worktree, "status", "--porcelain"):
        return _result(state, 10, "Commit the approved baseline in the task worktree before worker execution")
    base = _git(run.worktree, "rev-parse", "HEAD")
    bugfix = ac["work_kind"] == "bugfix"
    destination = "AADR04_DEBUG_GATE" if bugfix else "AADR04_EXEC_LOOP"
    store.update_task(run.tid, pre_exec_base_sha=base, debug_gate_state="OPEN" if bugfix else None)
    run.move(state, destination, hitl1_locked=True, work_kind=ac["work_kind"], pre_exec_base_sha=base)
    return _result(destination, 10, "Worker pass required", worktree_path=str(run.worktree))


def _verify_execution(run: TaskRun, task: dict[str, Any], unit_path: str) -> dict[str, Any] | None:
    state = str(task["state"])
    base = str(task.get("pre_exec_base_sha") or "")
    commit = _git(run.worktree, "rev-parse", "HEAD")
    if not base:
        return _result(state, 2, "The approved execution baseline is missing")
    dirty = bool(_git(run.worktree, "status", "--porcelain"))
    if base == commit and not dirty:
        return _result(state, 10, "Worker changes are pending")
    _git(run.worktree, "merge-base", "--is-ancestor", base, commit)
    fence = run_outer_fence(run.worktree, run.tid, base, unit_path, target_unit=run.unit, reset_on_violation=False)
    if fence["exit_code"] == 30:
        run.move(state, "TAMPER_ABORT", reason="outer_fence")
        return _result("TAMPER_ABORT", 30, "Worktree scope validation failed", violations=fence["violations"])
    if fence["exit_code"]:
        return _result(state, 1, "Outer fence failed", violations=fence["violations"])
    fast = run_verify_fast(run.worktree, run.unit, target_unit_path=unit_path, task_id=run.tid)
    if fast["status"] != "PASS":
        return _result(state, 1, "Fast Tier failed", active_goal=fast.get("active_goal"))
    dep_path = run.run_dir / "dep_manifest.json"
    if has_hook(load_enabled_plugins(run.root), "AADR-03") and not dep_path.is_file():
        return _result(state, 1, "Dependency gate did not produce its manifest in the shared run directory")
    if dirty:
        _git(run.worktree, "add", "-A", "--", unit_path)
        staged = _git(run.worktree, "diff", "--cached", "--name-only", "-z").rstrip("\x00").split("\x00")
        if any(not (name == unit_path or name.startswith(unit_path + "/")) for name in staged):
            return _result(state, 1, "Staged files do not match the verified unit scope")
        tree = _git(run.worktree, "write-tree")
        _git(run.worktree, "commit", "-m", f"build(harness): verify {run.tid}")
        commit = _git(run.worktree, "rev-parse", "HEAD")
        if _git(run.worktree, "rev-parse", "HEAD^{tree}") != tree or _git(run.worktree, "status", "--porcelain"):
            run.move(state, "TAMPER_ABORT", reason="commit_tree_changed")
            return _result("TAMPER_ABORT", 30, "The verified commit tree changed")
    seal_static_gate_post_commit(
        run.worktree, run.tid, commit, sha256_file(dep_path) if dep_path.is_file() else None,
    )
    run.move(state, "AADR05_KERNEL_PROOF", hitl1_locked=True, commit_w=commit)
    return None


def _prove(run: TaskRun, task: dict[str, Any], ac: dict[str, Any], unit_path: str) -> dict[str, Any] | None:
    state = str(task["state"])
    commit = _git(run.worktree, "rev-parse", "HEAD")
    gate = json.loads((run.run_dir / "static_gate.json").read_text(encoding="utf-8"))
    if gate.get("status") != "PASS" or gate.get("commit_sha") != commit:
        return _result(state, 1, "Static proof does not bind the current commit")
    path = run.run_dir / "proof_state.json"
    proof = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if proof.get("status") != "PROVED" or proof.get("commit_sha") != commit:
        proof = run_verify_full(run.worktree, run.unit, FullOptions(
            target_unit_path=unit_path, task_id=run.tid, commit_sha=commit,
            deployed_baseline=task["deployed_baseline"], target_env=task["target_env"],
        ))
    if proof.get("status") != "PROVED":
        if proof.get("status") == "TAMPER_ABORT":
            run.move(state, "TAMPER_ABORT", reason="proof_integrity")
            return _result("TAMPER_ABORT", 30, "Kernel proof integrity check failed")
        return _result(state, 1, "Kernel proof did not pass", active_goal=proof.get("active_goal"))
    dep_path = run.run_dir / "dep_manifest.json"
    dep_hash = sha256_file(dep_path) if dep_path.is_file() else None
    lock_path = run.ac_path.with_name("approval_lock.json")
    if not lock_path.is_file() or proof.get("approval_lock_sha256") != sha256_file(lock_path):
        return _result(state, 1, "Proof does not bind the spec approval")
    if proof.get("dep_manifest_sha256") != dep_hash or gate.get("dep_manifest_sha256") != dep_hash:
        return _result(state, 1, "Proof does not bind the current dependency manifest")
    if proof.get("static_gate_sha256") != sha256_file(run.run_dir / "static_gate.json"):
        return _result(state, 1, "Proof does not bind the current static gate")
    errors = validate_aadr05_proved(run.worktree, run.unit, proof, ac)
    if errors:
        return _result(state, 1, "Kernel proof did not pass validation", errors=errors)
    if has_hook(load_enabled_plugins(run.root), "QAReview"):
        qa = validate_qa_review_round(run.root, run.tid, "post_code", ac_path=run.ac_path, commit_sha=commit)
        if qa["status"] != "PASS":
            _, requests = run.hook(
                "QAReview", phase="post_code", work_kind=ac["work_kind"],
                ac_contract_path=str(run.ac_path), commit_sha=commit,
            )
            return _result(state, int(qa["exit_code"]), "Independent post-code review is pending", errors=qa["errors"], review_requests=requests)
    report = render_review_report(run.worktree, run.tid, run.unit)
    if int(report.get("exit_code", 1)):
        return _result(state, 1, "Review report requirements did not pass", errors=report.get("errors", []))
    run.move(state, "AADR06_WAIT_REVIEW", hitl1_locked=True, proved=True)
    return None


_TERMINAL = {"DONE": 0, "ABORTED": 2, "CIRCUIT_OPEN": 20, "TAMPER_ABORT": 30}


def _reconcile_release(run: TaskRun, task: dict[str, Any], unit_path: str, store: StateStore) -> dict[str, Any]:
    state = str(task["state"])
    review = validate_aadr06(run.root, run.tid, run.unit)
    decision = review.get("decision") or {}
    if review.get("status") != "PASS" or decision.get("decision") != "APPROVED":
        return _result(state, 10, "The persisted release needs a valid signed approval")
    merged = task.get("merged_main_sha")
    if not merged:
        return _result(state, 2, "The persisted release has no merge revision")
    bridge = BridgeInput(
        task_id=run.tid, target_unit=run.unit, target_unit_path=unit_path, target_env=str(task["target_env"]),
        merged_main_sha=merged, release_commit_sha=task["release_commit_sha"],
    )
    errors = validate_dual_sha_bridge(run.root, run.run_dir, bridge)
    if errors:
        return _result(state, 1, "Persisted release lineage could not be verified", errors=errors)
    work_sha = decision["approved_worktree_sha"]
    guard = {
        "hitl1_locked": True, "proved": True, "hitl4_w": work_sha,
        "merged_m": merged, "second_parent_m": work_sha, "unit_diff_wm_empty": True,
    }
    if state == "AADR08_MERGE_RELEASE":
        run.move(state, "AADR07_DEPLOY", **guard)
        state = "AADR07_DEPLOY"
    errors = validate_post_deploy(run.root, run.run_dir, bridge)
    if errors:
        return _result(state, 10, "Reconcile the target before retrying an interrupted deployment", errors=errors)
    run.move(state, "DONE", **guard)
    store.release_unit_lock(run.tid, run.unit)
    return _result("DONE", 0, "Verified the persisted deployment receipt")


def _run_stage(run: TaskRun, store: StateStore, task: dict[str, Any]) -> dict[str, Any] | None:
    state = str(task["state"])
    if state in _TERMINAL:
        return _result(state, _TERMINAL[state])
    if state == "INIT":
        run.move(state, "AADR01_WAIT_APPROVAL", hitl1_locked=False)
        return None
    if not run.ac_path.is_file():
        return _result(state, 10, "AC contract is pending")
    ac = json.loads(run.ac_path.read_text(encoding="utf-8"))
    errors = validate_artifact(load_schema_registry(run.root)["ac_contract"], ac)
    if errors:
        return _result(state, 1, "Invalid AC contract", errors=errors)
    if state == "AADR01_WAIT_APPROVAL":
        return _approve_spec(run, state, ac)
    if state in {"AADR02_DESIGN_GATE", "AADR03_DEP_GATE"}:
        return _prepare(run, state, ac, store)
    if state == "AADR04_DEBUG_GATE":
        if task["debug_gate_state"] != "READY_TO_FIX":
            return _result(state, 10, "Locked RED reproduction is pending")
        run.move(state, "AADR04_EXEC_LOOP", hitl1_locked=True, work_kind="bugfix", debug_gate_state="READY_TO_FIX")
        return _result("AADR04_EXEC_LOOP", 10, "Worker fix required", worktree_path=str(run.worktree))

    unit_path = resolve_unit_dir(run.worktree, run.unit, None).relative_to(run.worktree).as_posix()
    if unit_path == ".":
        return _result(state, 2, "Target must be a scoped directory in the worktree")
    if state == "AADR04_EXEC_LOOP":
        return _verify_execution(run, task, unit_path)
    if state == "AADR05_KERNEL_PROOF":
        return _prove(run, task, ac, unit_path)
    if state == "AADR06_WAIT_REVIEW":
        review = validate_aadr06(run.root, run.tid, run.unit)
        if review.get("status") != "PASS":
            return review
        if review["decision"]["decision"] == "REJECTED":
            result = apply_review_rejection(run.root, run.tid, feedback=str(review["decision"]["rejection_feedback"]))
            if result["state"] == "AADR04_EXEC_LOOP":
                project_stage_skills(run.root, run.worktree, run.tid, result["state"])
            return result
    if state in {"AADR06_WAIT_REVIEW", "AADR08_MERGE_RELEASE"} and not task.get("merged_main_sha"):
        branch = str((_load_config(run.root).get("git") or {}).get("default_branch", "main"))
        return execute_merge_train(run.root, run.tid, MergeOpts(default_branch=branch, target_unit_path=unit_path))
    if state in {"AADR08_MERGE_RELEASE", "AADR07_DEPLOY"}:
        return _reconcile_release(run, task, unit_path, store)
    return _result(state, 2, "State requires the existing recovery flow")


def fsm_resume(repo_root: Path, task_id: str) -> dict[str, Any]:
    """Run stage gates under a per-task process lock until a pause or terminal state."""
    root = repo_root.resolve()
    if os.environ.get("ODOO_HARNESS_AGENT") == "1" or _is_harness_unsealed(root):
        return _result("UNKNOWN", 2, "Resume requires a sealed Harness and a trusted operator")
    store = StateStore.from_repo(root)
    task = store.get_task(task_id)
    if task is None:
        return _result("UNKNOWN", 2, "Task does not exist")
    state = str(task["state"])
    if state in _TERMINAL:
        return _result(state, _TERMINAL[state])
    worktree = (root / str(task["worktree_path"])).resolve()
    shared = resolve_harness_dir(root)
    if worktree == root or not (worktree / ".git").is_file() or resolve_harness_dir(worktree) != shared:
        return _result(state, 2, "Expected a dedicated linked task worktree")
    if verify_harness_lock_file(root) or verify_harness_lock_file(worktree):
        return _result(state, 30, "Harness seal verification failed")
    signers = Path(".github") / "allowed_signers"
    primary_signers = root / signers
    task_signers = worktree / signers
    if primary_signers.is_file() != task_signers.is_file() or (
        primary_signers.is_file() and primary_signers.read_bytes() != task_signers.read_bytes()
    ):
        return _result(state, 30, "Task signer list differs from the primary checkout")
    owner = store.find_task_for_unit(str(task["target_unit"]))
    if owner is None or owner["task_id"] != task_id:
        return _result(state, 2, "Task does not hold its unit lock")
    run_dir = shared / "runs" / task_id
    run_dir.mkdir(parents=True, exist_ok=True)
    run = TaskRun(root, worktree, run_dir, str(task["target_unit"]), task_id)
    with (run_dir / "resume.lock").open("a+b") as lock:
        try:
            _lock_fd_nb(lock.fileno(), acquire=True)
        except OSError:
            return _result(state, 2, "Another process is resuming the task")
        try:
            while (task := store.get_task(task_id)) is not None:
                if (result := _run_stage(run, store, task)) is not None:
                    return result
            return _result(state, 2, "Task no longer exists")
        except (OSError, ValueError, subprocess.CalledProcessError, ScopeLockConflictError) as exc:
            return _result(str(task["state"]) if task else state, 2, str(exc))
        finally:
            _lock_fd_nb(lock.fileno(), acquire=False)
