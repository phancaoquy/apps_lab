"""AADR-06 HITL-4/5 review decision recorder (with SSH .sig) and validate-contract gate."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness.core.plugin_loader import has_hook, load_enabled_plugins, ordered_handlers
from harness.core.fsm.store import StateStore, resolve_harness_dir
from harness.core.review.render import check_required_artifacts
from harness.core.validate_contract import (
    load_schema_registry,
    sha256_file,
    validate_artifact,
    verify_ssh_sig,
)
from harness.core.validate_contract.stage_chain import latest_review_decision


@dataclass(frozen=True)
class ReviewDecisionInput:
    """Parameters for recording a Human HITL-4/5 review_decision.r<N>.json."""

    task_id: str
    target_unit: str
    decision: str
    release_approved: bool
    approved_target_version: str | None = None
    decided_by: str = "human"
    manual_test_completed: bool = True
    rejection_feedback: str | None = None
    stack_extensions: dict[str, Any] = field(default_factory=dict)
    security_changed_acknowledged: bool | None = None
    sign_key_path: Path | None = None
    signer_fn: Callable[[Path], bytes] | None = None


def _next_round(run_dir: Path) -> int:
    cands = [int(p.stem.split(".r")[-1]) for p in run_dir.glob("review_decision.r*.json")]
    return (max(cands) + 1) if cands else 1


def _latest_qa_post_code_sha(run_dir: Path) -> str | None:
    cands = sorted(run_dir.glob("qa_review.post_code.r*.json"), key=lambda p: int(p.stem.split(".r")[-1]))
    if not cands:
        single = run_dir / "qa_review.post_code.json"
        return sha256_file(single) if single.is_file() else None
    return sha256_file(cands[-1])


def _run_review_validate_hooks(root: Path, target_unit: str, dec: dict[str, Any]) -> list[str]:
    if not ((root / "harness" / "config.yaml").is_file() and (root / "harness" / "plugins").is_dir()):
        return []
    plugins = load_enabled_plugins(root)
    pmap = {p.plugin_id: p for p in plugins}
    errs: list[str] = []
    for h in ordered_handlers(plugins, "ReviewValidate"):
        rel_py, fn_name = h.entrypoint.split(":", 1)
        target = (pmap[h.plugin_id].plugin_dir / rel_py).resolve()
        key = f"_aadr06_rv_{hashlib.sha256(str(target).encode('utf-8')).hexdigest()[:10]}"
        mod = sys.modules.get(key)
        if mod is None:
            spec = importlib.util.spec_from_file_location(key, str(target))
            if spec is None or spec.loader is None:
                continue
            mod = importlib.util.module_from_spec(spec)
            sys.modules[key] = mod
            spec.loader.exec_module(mod)
        out = getattr(mod, fn_name)({"repo_root": str(root), "target_unit": target_unit, "review_decision": dec})
        if isinstance(out, dict) and out.get("errors"):
            errs.extend(str(e) for e in out["errors"])
    return errs


def _write_detached_sig(dec_path: Path, key_path: Path | None, signer_fn: Callable[[Path], bytes] | None) -> Path:
    sig_path = Path(f"{dec_path}.sig")
    if signer_fn is not None:
        sig_path.write_bytes(signer_fn(dec_path))
        return sig_path
    if key_path is not None:
        subprocess.run(
            ["ssh-keygen", "-Y", "sign", "-f", str(key_path), "-n", "odoo-harness-review", str(dec_path)],
            check=True,
            capture_output=True,
        )
        return sig_path
    raise ValueError("Human signing requires sign_key_path or signer_fn")


def _schema_reg(root: Path) -> dict[str, Any]:
    reg_root = root if (root / "harness" / "core" / "schemas" / "registry.json").is_file() else Path(__file__).resolve().parents[3]
    return load_schema_registry(reg_root)


def record_review_decision(repo_root: Path, req: ReviewDecisionInput) -> dict[str, Any]:
    """Record write-once HITL-4/5 review_decision.r<N>.json + SSH .sig (forbidden for agents)."""
    if os.environ.get("ODOO_HARNESS_AGENT") == "1":
        return {"status": "DENIED", "exit_code": 1, "message": "review decide is forbidden inside autonomous agent sessions"}
    root = repo_root.resolve()
    run_dir = resolve_harness_dir(root) / "runs" / req.task_id
    proof_path = run_dir / "proof_state.json"
    if not proof_path.is_file():
        return {"status": "FAIL", "exit_code": 1, "message": "Missing proof_state.json"}
    proof = json.loads(proof_path.read_text(encoding="utf-8"))
    if proof.get("status") != "PROVED":
        return {"status": "FAIL", "exit_code": 1, "message": "proof_state is not PROVED"}

    spec_p = root / "docs" / "02_specs" / req.target_unit / "ac_contract.json"
    contract = json.loads(spec_p.read_text(encoding="utf-8")) if spec_p.is_file() else {"ui_probe": {"mode": "backend_only"}}
    artifacts_ok = not check_required_artifacts(root, contract, proof)

    plugins = load_enabled_plugins(root) if ((root / "harness" / "config.yaml").is_file() and (root / "harness" / "plugins").is_dir()) else []
    qa_sha = _latest_qa_post_code_sha(run_dir)
    if has_hook(plugins, "QAReview") and qa_sha is None:
        return {"status": "FAIL", "exit_code": 1, "message": "Missing qa_review.post_code.r<N>.json while QAReview hook active"}

    rnd = _next_round(run_dir)
    payload: dict[str, Any] = {
        "schema_version": 1,
        "task_id": req.task_id,
        "review_round": rnd,
        "decision": req.decision,
        "approved_worktree_sha": str(proof["commit_sha"]),
        "proof_state_sha256": sha256_file(proof_path),
        "qa_post_code_sha256": qa_sha,
        "release_approved": bool(req.release_approved),
        "approved_target_version": req.approved_target_version,
        "required_artifacts_present": artifacts_ok,
        "manual_test_completed": bool(req.manual_test_completed),
        "rejection_feedback": req.rejection_feedback,
        "decided_by": req.decided_by,
        "decided_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "stack_extensions": dict(req.stack_extensions),
    }
    if req.security_changed_acknowledged is not None:
        payload["security_changed_acknowledged"] = bool(req.security_changed_acknowledged)

    errs = validate_artifact(_schema_reg(root)["review_decision"], payload) + _run_review_validate_hooks(root, req.target_unit, payload)
    if errs:
        return {"status": "FAIL", "exit_code": 1, "errors": errs, "message": "; ".join(errs)}

    dec_path = run_dir / f"review_decision.r{rnd}.json"
    dec_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    _write_detached_sig(dec_path, req.sign_key_path, req.signer_fn)
    return {"status": "RECORDED", "exit_code": 0, "review_round": rnd, "decision_path": str(dec_path), "decision": payload}


def validate_aadr06(repo_root: Path, task_id: str, target_unit: str, *, allowed_signers: Path | None = None) -> dict[str, Any]:
    """Validate max(r<N>) review_decision against HEAD W, proof_state, QA, SSH .sig & ReviewValidate."""
    root = repo_root.resolve()
    run_dir = resolve_harness_dir(root) / "runs" / task_id
    dec_path = latest_review_decision(run_dir)
    if dec_path is None:
        return {"status": "PAUSED_HITL", "exit_code": 10, "errors": ["Missing review_decision.r<N>.json"]}

    dec = json.loads(dec_path.read_text(encoding="utf-8"))
    errs = validate_artifact(_schema_reg(root)["review_decision"], dec)
    if errs:
        return {"status": "PAUSED_HITL", "exit_code": 10, "errors": errs}
    if dec.get("task_id") != task_id:
        return {"status": "PAUSED_HITL", "exit_code": 10, "errors": ["Decision does not match the task"]}
    signers = allowed_signers if allowed_signers is not None else root / ".github" / "allowed_signers"
    errs.extend(verify_ssh_sig(dec_path, "odoo-harness-review", signers, str(dec.get("decided_by") or "")))

    proof_path = run_dir / "proof_state.json"
    if not proof_path.is_file() or dec.get("proof_state_sha256") != sha256_file(proof_path):
        errs.append("proof_state_sha256 mismatch or missing proof_state.json")
    task = StateStore.from_repo(root).get_task(task_id)
    if task and task["target_unit"] != target_unit:
        errs.append("Decision target does not match the task unit")
    worktree = (root / str(task["worktree_path"])).resolve() if task and task.get("worktree_path") else root
    if (worktree / ".git").exists():
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(worktree), check=False, capture_output=True, text=True).stdout.strip()
        if head != dec.get("approved_worktree_sha"):
            errs.append(f"Worktree HEAD {head!r} != approved_worktree_sha {dec.get('approved_worktree_sha')!r}")

    plugins = load_enabled_plugins(root) if ((root / "harness" / "config.yaml").is_file() and (root / "harness" / "plugins").is_dir()) else []
    if has_hook(plugins, "QAReview"):
        from harness.core.fsm.engine import validate_qa_review_round

        ac_path = worktree / "docs" / "02_specs" / target_unit / "ac_contract.json"
        qa = validate_qa_review_round(
            root, task_id, "post_code", ac_path=ac_path, commit_sha=dec.get("approved_worktree_sha"),
        )
        if qa["status"] != "PASS" or dec.get("qa_post_code_sha256") != qa.get("qa_sha256"):
            errs.append("qa_post_code_sha256 stale, invalid, or missing")
    errs.extend(_run_review_validate_hooks(root, target_unit, dec))
    if errs:
        return {"status": "PAUSED_HITL", "exit_code": 10, "errors": errs}
    if dec.get("decision") == "APPROVED" and dec.get("release_approved") is not True:
        return {"status": "PAUSED_HITL", "exit_code": 10, "errors": ["APPROVED requires release_approved=true for Merge-Train"]}
    return {"status": "PASS", "exit_code": 0, "review_round": dec.get("review_round"), "decision": dec}
