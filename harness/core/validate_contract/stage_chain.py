"""SHA-256 stage chain, non-zero PROVED verification, and unified SSH .sig checks."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from harness.core.validate_contract.schema_loader import validate_artifact


def sha256_file(path: Path) -> str:
    """Compute canonical sha256:<hex> over exact file bytes."""
    return f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"


def verify_ssh_sig(artifact: Path, namespace: str, allowed_signers: Path, principal: str) -> list[str]:
    """Verify the signed artifact against an authorized exact identity."""
    sig = Path(f"{artifact}.sig")
    if not sig.is_file():
        return [f"Missing detached SSH signature: {sig.name}"]
    if not allowed_signers.is_file() or not principal:
        return ["Missing authorized signer list or approved identity"]
    try:
        proc = subprocess.run(
            ["ssh-keygen", "-Y", "verify", "-f", str(allowed_signers), "-I", principal, "-n", namespace, "-s", str(sig)],
            input=artifact.read_bytes(), check=False, capture_output=True, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return [f"SSH verification unavailable for {artifact.name}"]
    return [] if proc.returncode == 0 else [f"Invalid SSH signature for {artifact.name}"]


def latest_review_decision(run_dir: Path) -> Path | None:
    """Return highest monotonic review_decision.r<N>.json path under run_dir."""
    cands = sorted(run_dir.glob("review_decision.r*.json"), key=lambda p: int(p.stem.split(".r")[-1]))
    return cands[-1] if cands else None


def validate_stage_chain(
    run_dir: Path,
    schemas: dict[str, dict[str, Any]],
    repo_root: Path | None = None,
    allowed_signers: Path | None = None,
) -> list[str]:
    """Verify AADR-05 PROVED non-empty checks, AADR-06 hash linkage, and optional SSH signature."""
    errors: list[str] = []
    proof_path = run_dir / "proof_state.json"
    dec_path = latest_review_decision(run_dir)
    if not proof_path.is_file():
        return ["Missing proof_state.json"]
    if dec_path is None:
        return ["Missing review_decision.r<N>.json"]
    proof = json.loads(proof_path.read_text(encoding="utf-8"))
    dec = json.loads(dec_path.read_text(encoding="utf-8"))
    errors.extend(validate_artifact(schemas["proof_state"], proof))
    errors.extend(validate_artifact(schemas["review_decision"], dec))
    if proof.get("commit_sha") != dec.get("approved_worktree_sha"):
        errors.append("proof_state.commit_sha != review_decision.approved_worktree_sha")
    if proof.get("status") != "PROVED":
        errors.append(f"proof_state.status is {proof.get('status')!r}, expected 'PROVED'")
    qp = proof.get("quantitative_proof") or {}
    unit_ac = qp.get("unit_ac") if qp else (proof.get("unit_ac") or {})
    if qp and isinstance(unit_ac, dict):
        if int(unit_ac.get("failed", 0)) != 0 or int(unit_ac.get("skipped", 0)) != 0 or int(unit_ac.get("errors", 0)) != 0:
            errors.append("proof_state.quantitative_proof.unit_ac must have 0 failed/skipped/errors")
        if int(unit_ac.get("passed", 0)) < 1:
            errors.append("proof_state.quantitative_proof.unit_ac must have at least 1 passed")
    elif not unit_ac or any(v != "PASS" for v in unit_ac.values()):
        errors.append("proof_state.unit_ac must be non-empty and all PASS")
    if dec.get("proof_state_sha256") != sha256_file(proof_path):
        errors.append("review_decision.proof_state_sha256 mismatch")
    if repo_root is not None or allowed_signers is not None:
        signers = allowed_signers if allowed_signers is not None else Path(str(repo_root)) / ".github" / "allowed_signers"
        errors.extend(verify_ssh_sig(dec_path, "odoo-harness-review", signers, str(dec.get("decided_by") or "")))
    return errors
