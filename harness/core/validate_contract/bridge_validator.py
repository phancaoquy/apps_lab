"""4-Part Dual-SHA Release Commit Bridge validator (AADR-07 Branch A & Branch B)."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from harness.core.validate_contract.schema_loader import (
    load_schema_registry,
    validate_artifact,
)
from harness.core.validate_contract.stage_chain import (
    latest_review_decision,
    sha256_file,
    validate_stage_chain,
)


@dataclass(frozen=True)
class BridgeInput:
    """Inputs identifying the task, unit, environment, and merge/release SHAs."""

    task_id: str
    target_unit: str
    target_unit_path: str
    target_env: str
    merged_main_sha: str
    release_commit_sha: str | None = None


def _git_out(repo_root: Path, *args: str) -> str | None:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return proc.stdout.strip() if proc.returncode == 0 else None


def _in_merge_allowlist(rel_path: str, unit_path: str, unit: str) -> bool:
    norm = rel_path.replace("\\", "/")
    unit_prefix = unit_path.strip("/").replace("\\", "/") + "/"
    return (
        norm.startswith((unit_prefix, f"docs/02_specs/{unit}/"))
        or norm == f"docs/01_requirements/{unit}.md"
    )


def _check_git_bridge(repo_root: Path, ctx: BridgeInput, approved_w: str) -> list[str]:
    errors: list[str] = []
    m_sha = ctx.merged_main_sha
    second_p = _git_out(repo_root, "rev-parse", f"{m_sha}^2")
    if second_p != approved_w:
        errors.append(f"Dual-SHA Bridge: second_parent(M)={second_p!r} != W={approved_w!r}")
    drift = _git_out(repo_root, "diff", "--name-only", f"{approved_w}..{m_sha}", "--", ctx.target_unit_path)
    if drift is None or drift:
        errors.append(f"Dual-SHA Bridge: non-empty or unavailable W..M diff on {ctx.target_unit_path}")
    changed = _git_out(repo_root, "diff", "--name-only", f"{m_sha}^1..{m_sha}")
    if changed is None:
        errors.append("Dual-SHA Bridge: M^1..M diff unavailable")
    elif any(not _in_merge_allowlist(p, ctx.target_unit_path, ctx.target_unit) for p in changed.splitlines() if p):
        errors.append("Dual-SHA Bridge: M^1..M touches paths outside unit code/spec allowlist")
    if ctx.release_commit_sha:
        r_parent = _git_out(repo_root, "rev-parse", f"{ctx.release_commit_sha}^1")
        if r_parent != m_sha:
            errors.append(f"Dual-SHA Bridge: parent(R)={r_parent!r} != M={m_sha!r}")
    return errors


def validate_dual_sha_bridge(
    repo_root: Path,
    run_dir: Path,
    ctx: BridgeInput,
    release_validator: Callable[[dict[str, Any]], list[str]] | None = None,
) -> list[str]:
    """Pre-deploy AADR-07-bridge check over lineage, git ancestry, and ReleaseValidate hook."""
    from harness.checks.freeze_lock import verify_harness_lock_file

    schemas = load_schema_registry(repo_root)
    errors = validate_stage_chain(run_dir, schemas, repo_root=repo_root)
    errors.extend(
        f"Harness lock: {v.path}: {v.message}" for v in verify_harness_lock_file(repo_root)
    )
    dec_path = latest_review_decision(run_dir)
    if dec_path is None:
        return errors
    dec = json.loads(dec_path.read_text(encoding="utf-8"))
    if dec.get("decision") != "APPROVED" or dec.get("release_approved") is not True:
        errors.append("HITL-4/5 review_decision must be APPROVED with release_approved=true")
    approved_w = str(dec.get("approved_worktree_sha") or "")
    errors.extend(_check_git_bridge(repo_root, ctx, approved_w))
    if release_validator is not None:
        errors.extend(release_validator({"repo_root": repo_root, "bridge": ctx}))
    return errors


def validate_post_deploy(
    repo_root: Path,
    run_dir: Path,
    ctx: BridgeInput,
    release_validator: Callable[[dict[str, Any]], list[str]] | None = None,
) -> list[str]:
    """Post-deploy AADR-07 exit validation over bridge + deploy_receipt.<target_env>.json."""
    errors = validate_dual_sha_bridge(repo_root, run_dir, ctx, release_validator=release_validator)
    schemas = load_schema_registry(repo_root)
    receipt_path = run_dir / f"deploy_receipt.{ctx.target_env}.json"
    if not receipt_path.is_file():
        return [*errors, f"Missing {receipt_path.name}"]
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    errors.extend(validate_artifact(schemas["deploy_receipt"], receipt))
    expected_sha = ctx.release_commit_sha or ctx.merged_main_sha
    if receipt.get("status") != "DEPLOYED":
        errors.append(f"deploy_receipt.status is {receipt.get('status')!r}, expected 'DEPLOYED'")
    if receipt.get("deployed_commit_sha") != expected_sha:
        errors.append("deploy_receipt.deployed_commit_sha mismatch")
    dec_path = latest_review_decision(run_dir)
    if dec_path is not None and receipt.get("review_decision_sha256") != sha256_file(dec_path):
        errors.append("deploy_receipt.review_decision_sha256 mismatch")
    return errors
