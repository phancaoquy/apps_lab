"""Core AADR-07 Thin Orchestrator FSM Engine (AADR-07:AC-03, AADR-05:AC-09, AADR-06:AC-05, AADR-10:AC-08/15)."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from harness.core.fsm.store import (
    ScopeLockConflictError,
    StateStore,
    Transition,
    resolve_harness_dir,
)
from harness.core.plugin_loader import load_enabled_plugins
from harness.core.skill_sync import sync_skills, write_projected_manifest
from harness.core.validate_contract import (
    load_schema_registry,
    sha256_file,
    validate_artifact,
)


@dataclass(frozen=True)
class FsmStartOpts:
    """Parameters for initiating a tracked FSM unit execution."""

    target_unit: str
    target_env: str = "staging"
    deployed_baseline: str | None = None
    feature_id: str | None = None
    create_worktree: bool = True


def _load_contracts(root: Path) -> dict[str, Any]:
    return yaml.safe_load((root / "harness" / "aadr_pipeline_contracts.yaml").read_text(encoding="utf-8")) or {}


def _load_config(root: Path) -> dict[str, Any]:
    cfg_p = root / "harness" / "config.yaml"
    return yaml.safe_load(cfg_p.read_text(encoding="utf-8")) or {} if cfg_p.is_file() else {}


def stage_allowed_skills(repo_root: Path, stage_name: str) -> list[str]:
    """Resolve Core active_stage_skills + enabled plugin stage_skills{} for stage_name."""
    root = repo_root.resolve()
    contracts = _load_contracts(root)
    base = [str(s) for s in (contracts.get("active_stage_skills") or {}).get(stage_name, [])]
    if (root / "harness" / "config.yaml").is_file() and (root / "harness" / "plugins").is_dir():
        for p in load_enabled_plugins(root):
            extra = (p.manifest.get("stage_skills") or {}).get(stage_name, [])
            for s in extra:
                if str(s) not in base:
                    base.append(str(s))
    return base


def project_stage_skills(repo_root: Path, worktree_root: Path, task_id: str, stage_name: str) -> str:
    """Project stage-filtered skills into worktree .agents/skills/ and seal projected_skills.sha256."""
    root = repo_root.resolve()
    skills = stage_allowed_skills(root, stage_name)
    skills_dir = worktree_root.resolve() / ".agents" / "skills"
    sync_skills(root, target_dir=skills_dir, allowed_skills=skills, read_only=True)
    out_manifest = resolve_harness_dir(root) / "runs" / task_id / "projected_skills.sha256"
    return write_projected_manifest(skills_dir, out_manifest)


def _is_harness_unsealed(root: Path) -> bool:
    approvals_p = root / "docs" / "06_project" / "approvals.jsonl"
    if not approvals_p.is_file():
        return False
    latest_harness: dict[str, Any] | None = None
    for raw in approvals_p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(rec, dict) and rec.get("artifact_type") == "harness" and rec.get("artifact_id") == "harness":
            latest_harness = rec
    return isinstance(latest_harness, dict) and latest_harness.get("status") == "UNSEALED"


def _check_stage2_ready(root: Path, target_unit: str) -> bool:
    cfg = _load_config(root)
    if (cfg.get("stage2") or {}).get("enabled", True):
        return True
    if (
        (root / "harness" / "config.yaml").is_file()
        and (root / "harness" / "plugins").is_dir()
        and any(p.manifest.get("requires_stage2") for p in load_enabled_plugins(root))
    ):
        return False
    spec_p = root / "docs" / "02_specs" / target_unit / "ac_contract.json"
    if spec_p.is_file():
        ac = json.loads(spec_p.read_text(encoding="utf-8"))
        if str((ac.get("ui_probe") or {}).get("mode") or "backend_only") != "backend_only":
            return False
    return True


def _append_trace(root: Path, task_id: str, edge: Transition) -> None:
    trace_p = resolve_harness_dir(root) / "runs" / task_id / "fsm_trace.jsonl"
    trace_p.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "task_id": task_id,
        "from_state": edge.from_state,
        "to_state": edge.to_state,
        "exit_code": edge.exit_code,
        "guard_snapshot": edge.guard_snapshot or {},
    }
    with trace_p.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")


def fsm_transition(repo_root: Path, task_id: str, edge: Transition) -> dict[str, Any]:
    """Persist validated FSM transition to SQLite StateStore and append fsm_trace.jsonl."""
    root = repo_root.resolve()
    store = StateStore.from_repo(root)
    store.advance_task(task_id, edge)
    _append_trace(root, task_id, edge)
    return store.get_task(task_id) or {}


def fsm_start(repo_root: Path, task_id: str, opts: FsmStartOpts) -> dict[str, Any]:
    """Initialize FSM task, acquire unit lock, project skills, and enter AADR01_WAIT_APPROVAL."""
    root = repo_root.resolve()
    identifiers = (task_id, opts.target_unit, opts.target_env)
    if not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", value) for value in identifiers):
        return {"status": "CONTRACT_ERROR", "exit_code": 2, "message": "Invalid task ID, target unit, or target environment"}
    if _is_harness_unsealed(root):
        return {
            "status": "CONTRACT_ERROR",
            "exit_code": 2,
            "message": "Harness is UNSEALED; human must run 'uv run odoo-harness approve harness' to seal before running FSM",
        }
    if not _check_stage2_ready(root, opts.target_unit):
        return {"status": "CONTRACT_ERROR", "exit_code": 2, "message": "stage2.enabled=false while enabled plugin or UI probe requires Stage 2"}

    store = StateStore.from_repo(root)
    cfg = _load_config(root).get("fsm") or {}
    worktree_root = (root / str(cfg.get("worktree_root", ".worktrees"))).resolve()
    create_wt = opts.create_worktree and (root / ".git").exists()
    wt_dir = worktree_root / task_id if create_wt else root
    wt_rel = wt_dir.relative_to(root).as_posix() if wt_dir.is_relative_to(root) else str(wt_dir)
    try:
        store.claim_new_task(
            task_id, opts.target_unit, feature_id=opts.feature_id, target_env=opts.target_env,
            deployed_baseline=opts.deployed_baseline, worktree_path=wt_rel, last_active_state="INIT",
        )
    except ScopeLockConflictError as exc:
        return {"status": "LOCK_CONFLICT", "exit_code": 2, "message": str(exc)}
    if create_wt:
        try:
            wt_dir.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "worktree", "add", "-b", f"fsm/{task_id}", str(wt_dir)], cwd=root, capture_output=True, text=True, check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            store.cancel_unstarted_task(task_id, opts.target_unit)
            return {"status": "CONTRACT_ERROR", "exit_code": 2, "message": str(exc)}
        if (root / "harness" / "core" / "skills").is_dir():
            try:
                project_stage_skills(root, wt_dir, task_id, "AADR01_WAIT_APPROVAL")
            except (OSError, ValueError) as exc:
                return {"status": "CONTRACT_ERROR", "state": "INIT", "exit_code": 2, "message": str(exc)}
    fsm_transition(root, task_id, Transition("INIT", "AADR01_WAIT_APPROVAL", 10, {"hitl1_locked": False}))
    return {"task_id": task_id, "state": "AADR01_WAIT_APPROVAL", "exit_code": 10, "worktree_path": wt_rel}


def record_failure_and_check_circuit(
    repo_root: Path,
    task_id: str,
    *,
    failed_stage: str,
    fail_key: str,
) -> dict[str, Any]:
    """Track consecutive identical failures & epoch budget; trip CIRCUIT_OPEN (exit 20) on threshold."""
    root = repo_root.resolve()
    store = StateStore.from_repo(root)
    task = store.get_task(task_id)
    if task is None:
        raise KeyError(f"Unknown task_id: {task_id}")
    consec = (int(task["consecutive_identical_fail"]) + 1) if task["last_fail_key"] == fail_key else 1
    epoch_fails = int(task["epoch_failed_attempts"]) + 1
    cfg = _load_config(root).get("fsm") or {}
    max_ident = int(cfg.get("consecutive_identical_fail", 3))
    max_epoch = int(cfg.get("max_epoch_failed_attempts", 12))
    store.update_task(
        task_id,
        last_fail_key=fail_key,
        consecutive_identical_fail=consec,
        epoch_failed_attempts=epoch_fails,
    )
    if consec >= max_ident or epoch_fails >= max_epoch:
        reason = "identical_fail" if consec >= max_ident else "epoch_limit"
        store.update_task(task_id, circuit_trip_reason=reason, last_active_state=failed_stage)
        fsm_transition(root, task_id, Transition(str(task["state"]), "CIRCUIT_OPEN", 20, {"reason": reason}))
        return {"tripped": True, "state": "CIRCUIT_OPEN", "exit_code": 20, "reason": reason}
    return {"tripped": False, "state": str(task["state"]), "exit_code": 1, "consecutive_identical_fail": consec}


def apply_review_rejection(repo_root: Path, task_id: str, *, feedback: str) -> dict[str, Any]:
    """Handle REJECTED HITL-4/5 review: reset --soft B & loop to AADR-04, or trip CIRCUIT_OPEN at >=3."""
    root = repo_root.resolve()
    store = StateStore.from_repo(root)
    task = store.get_task(task_id)
    if task is None:
        raise KeyError(f"Unknown task_id: {task_id}")
    rej_count = int(task["review_epoch_rejections"]) + 1
    store.update_task(task_id, review_epoch_rejections=rej_count)
    if rej_count >= 3:
        store.update_task(task_id, circuit_trip_reason="stage_limit", last_active_state="AADR06_WAIT_REVIEW")
        fsm_transition(root, task_id, Transition("AADR06_WAIT_REVIEW", "CIRCUIT_OPEN", 20, {"reason": "stage_limit"}))
        return {"state": "CIRCUIT_OPEN", "exit_code": 20, "review_epoch_rejections": rej_count}

    wt = (root / str(task["worktree_path"])).resolve() if task.get("worktree_path") else root
    base_sha = task.get("pre_exec_base_sha")
    if base_sha and (wt / ".git").exists():
        subprocess.run(["git", "reset", "--soft", str(base_sha)], cwd=str(wt), check=True, capture_output=True)
    proof_p = resolve_harness_dir(root) / "runs" / task_id / "proof_state.json"
    if proof_p.is_file():
        proof_p.unlink()
    store.update_task(task_id, approved_worktree_sha=None, ac_attempt=0, current_ac_id=None)
    fsm_transition(root, task_id, Transition("AADR06_WAIT_REVIEW", "AADR04_EXEC_LOOP", 10, {"hitl1_locked": True, "rejection_feedback": feedback}))
    return {"state": "AADR04_EXEC_LOOP", "exit_code": 10, "rejection_feedback": feedback}


def fsm_status(repo_root: Path, task_id: str | None = None) -> dict[str, Any]:
    """Read FSM task state and transition log summary."""
    root = repo_root.resolve()
    store = StateStore.from_repo(root)
    if task_id:
        task = store.get_task(task_id)
        if task is None:
            return {"found": False, "task_id": task_id}
        return {"found": True, "task": task, "transitions": store.list_transitions(task_id)}
    with store._tx(write=False) as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM tasks ORDER BY task_id").fetchall()]
    return {"found": bool(rows), "tasks": rows}


def validate_qa_review_round(
    repo_root: Path, task_id: str, phase: str, *, ac_path: Path | None = None, commit_sha: str | None = None,
    run_dir: Path | None = None,
) -> dict[str, Any]:
    """Validate max(r<N>) qa_review.<phase>.r<N>.json against qa_review.v1.json and upstream SHAs."""
    root = repo_root.resolve()
    effective_run_dir = (
        run_dir.resolve()
        if run_dir is not None
        else (resolve_harness_dir(root) / "runs" / task_id)
    )
    cands = sorted(
        (
            p for p in effective_run_dir.glob(f"qa_review.{phase}.r*.json")
            if p.stem.rsplit(".r", 1)[-1].isdigit()
        ),
        key=lambda p: int(p.stem.rsplit(".r", 1)[-1]),
    )
    if not cands:
        return {"status": "BLOCKED", "exit_code": 10, "errors": [f"Missing qa_review.{phase}.r<N>.json"]}
    qa_file = cands[-1]
    try:
        qa = json.loads(qa_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"status": "BLOCKED", "exit_code": 1, "errors": [f"Invalid QA record: {exc}"]}
    reg_root = root if (root / "harness" / "core" / "schemas" / "registry.json").is_file() else Path(__file__).resolve().parents[3]
    errs = validate_artifact(load_schema_registry(reg_root)["qa_review"], qa)
    if errs:
        return {"status": "BLOCKED", "exit_code": 1, "errors": errs}
    round_number = int(qa_file.stem.rsplit(".r", 1)[-1])
    if qa["task_id"] != task_id or qa["phase"] != phase or qa["qa_round"] != round_number or not 1 <= round_number <= 2:
        errs.append("QA review task, phase, or round mismatch")
    if ac_path is not None and (not ac_path.is_file() or qa["ac_contract_sha256"] != sha256_file(ac_path)):
        errs.append("QA review ac_contract_sha256 mismatch")
    if int(qa.get("blocking_count", 0)) > 0 or qa.get("status") != "PASS":
        errs.append(f"PLUG-003 blocked: status={qa.get('status')} blocking_count={qa.get('blocking_count')}")
    if phase == "pre_tdd" and qa.get("qa_edge_cases_checked") is not True:
        errs.append("pre_tdd PASS requires qa_edge_cases_checked == true")
    if phase == "post_code":
        if commit_sha is not None and qa["commit_sha"] != commit_sha:
            errs.append("post_code qa_review commit_sha mismatch")
        ps_file = effective_run_dir / "proof_state.json"
        if not ps_file.is_file() or qa.get("proof_state_sha256") != sha256_file(ps_file):
            errs.append("post_code qa_review proof_state_sha256 mismatch")
    return {"status": "PASS" if not errs else "BLOCKED", "exit_code": 0 if not errs else 10, "errors": errs, "qa_sha256": sha256_file(qa_file)}
