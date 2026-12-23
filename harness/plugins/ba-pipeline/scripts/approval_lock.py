"""HITL-1 approval_lock.json + detached .sig writer and BA-LOCK-002 verifier."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from harness.checks.ba_diagram_gate import DEFAULT_REQUIRED_DIAGRAMS_BY_KIND
from harness.core.fsm.engine import validate_qa_review_round
from harness.core.fsm.store import resolve_harness_dir
from harness.core.plugin_loader import load_enabled_plugins, ordered_handlers
from harness.core.validate_contract import verify_ssh_sig


def _sha256_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _v(path: str, message: str) -> dict[str, Any]:
    return {"rule_id": "BA-LOCK-002", "severity": "ERROR", "path": path, "line": 1, "message": message}


def _has_qa_hook(repo_root: Path) -> bool:
    if not (repo_root / "harness" / "config.yaml").is_file():
        return False
    return bool(ordered_handlers(load_enabled_plugins(repo_root), "QAReview"))


def _add_test_subtrees(unit_path: Path, root: Path, files: dict[str, Path]) -> None:
    for sub_name in ("golden", "ac"):
        sub_dir = unit_path / "tests" / sub_name
        if not sub_dir.is_dir():
            continue
        for item in sorted(sub_dir.rglob("*")):
            if item.is_file() and "__pycache__" not in item.parts and item.suffix != ".pyc":
                files[item.relative_to(root).as_posix()] = item


def collect_lock_artifacts(unit: str, repo_root: Path, contract: dict[str, Any]) -> dict[str, str]:
    """Collect ordered deterministic SHA-256 digests sealed by HITL-1 approval_lock.json."""
    root = repo_root.resolve()
    spec_dir = root / "docs" / "02_specs" / unit
    files: dict[str, Path] = {}

    for candidate in (spec_dir / f"{unit}.md", spec_dir / "ac_contract.json"):
        if candidate.is_file():
            files[candidate.relative_to(root).as_posix()] = candidate

    cfg = yaml.safe_load((root / "harness" / "config.yaml").read_text(encoding="utf-8")) or {}
    req_diags = (
        cfg.get("plugins", {})
        .get("ba_pipeline", {})
        .get("required_diagrams_by_kind", DEFAULT_REQUIRED_DIAGRAMS_BY_KIND)
        .get(str(contract.get("work_kind")), [])
    )
    for diag_name in req_diags:
        diag_path = spec_dir / str(diag_name)
        if diag_path.is_file():
            files[diag_path.relative_to(root).as_posix()] = diag_path

    if cfg.get("hitl", {}).get("hash_requirements_md", True):
        req_file = root / "docs" / "01_requirements" / f"{unit}.md"
        if req_file.is_file():
            files[req_file.relative_to(root).as_posix()] = req_file

    _add_test_subtrees(root / str(contract["write_scope"]["target_unit_path"]), root, files)
    return {rel: _sha256_file(files[rel]) for rel in sorted(files)}


def _sign_lock_file(lock_path: Path, sig_path: Path, approved_by: str) -> None:
    ssh_key = os.environ.get("ODOO_HARNESS_SSH_KEY")
    if not ssh_key or not Path(ssh_key).is_file():
        raise ValueError("HITL-1 requires ODOO_HARNESS_SSH_KEY for an authorized SSH signature")
    sig_path.unlink(missing_ok=True)
    subprocess.run(
        ["ssh-keygen", "-Y", "sign", "-f", ssh_key, "-n", "odoo-harness-spec", str(lock_path)],
        check=True,
        capture_output=True,
        timeout=10,
    )
    if not sig_path.is_file():
        raise ValueError("ssh-keygen did not create approval_lock.json.sig")


def _verify_sig_file(lock_path: Path, sig_path: Path, repo_root: Path, approved_by: str) -> bool:
    return sig_path.is_file() and not verify_ssh_sig(
        lock_path, "odoo-harness-spec", repo_root / ".github" / "allowed_signers", approved_by,
    )


def write_approval_lock(
    unit: str,
    repo_root: Path,
    *,
    approved_by: str,
    run_dir: Path | None = None,
) -> dict[str, Any]:
    """Write HITL-1 approval_lock.json and detached approval_lock.json.sig cleanly."""
    if os.environ.get("ODOO_HARNESS_AGENT") == "1":
        raise ValueError(
            "Human-only gate: write_approval_lock is blocked when ODOO_HARNESS_AGENT=1."
        )
    root = repo_root.resolve()
    spec_dir = root / "docs" / "02_specs" / unit
    ac_path = spec_dir / "ac_contract.json"
    contract = json.loads(ac_path.read_text(encoding="utf-8"))
    ac_sha = _sha256_file(ac_path)
    task_id = str(contract["task_id"])

    qa_sha: str | None = None
    if _has_qa_hook(root):
        shared_run = resolve_harness_dir(root) / "runs" / task_id
        rdir = run_dir or shared_run
        matches = sorted(rdir.glob("qa_review.pre_tdd.r*.json"))
        if not matches:
            raise ValueError(f"QAReview hook is registered but no qa_review.pre_tdd.r<N>.json found in {rdir}")
        latest = matches[-1]
        qa_data = json.loads(latest.read_text(encoding="utf-8"))
        if qa_data.get("status") != "PASS" or int(qa_data.get("blocking_count", 1)) != 0 or qa_data.get("ac_contract_sha256") != ac_sha:
            raise ValueError("Latest qa_review.pre_tdd must PASS with 0 blockers and exact ac_contract_sha256")
        qa_sha = _sha256_file(latest)
        qa = validate_qa_review_round(
            root, task_id, "pre_tdd", ac_path=ac_path, run_dir=rdir
        )
        if qa["status"] != "PASS":
            raise ValueError("Invalid pre-TDD review: " + "; ".join(qa["errors"]))
        qa_sha = qa["qa_sha256"]

    lock_payload: dict[str, Any] = {
        "schema_version": 1,
        "task_id": task_id,
        "target_unit": unit,
        "ac_contract_sha256": ac_sha,
        "qa_pre_tdd_sha256": qa_sha,
        "artifact_hashes": collect_lock_artifacts(unit, root, contract),
        "approved_by": approved_by,
        "approved_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    }
    lock_path = spec_dir / "approval_lock.json"
    sig_path = spec_dir / "approval_lock.json.sig"
    lock_path.write_text(json.dumps(lock_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    try:
        _sign_lock_file(lock_path, sig_path, approved_by)
    except (OSError, subprocess.SubprocessError, ValueError):
        lock_path.unlink(missing_ok=True)
        sig_path.unlink(missing_ok=True)
        raise
    return lock_payload


def _check_lock_fields(
    lock_data: dict[str, Any],
    paths: tuple[Path, Path, Path],
    active_task_id: str | None,
    qa_expected: bool,
) -> list[dict[str, Any]]:
    root, lock_path, ac_path = paths
    rel_lock = lock_path.relative_to(root).as_posix()
    contract = json.loads(ac_path.read_text(encoding="utf-8"))
    errors: list[dict[str, Any]] = []
    if lock_data["task_id"] != contract["task_id"] or (active_task_id and lock_data["task_id"] != active_task_id):
        errors.append(_v(rel_lock, "approval_lock.task_id mismatch against ac_contract / active task."))
    if lock_data["ac_contract_sha256"] != _sha256_file(ac_path):
        errors.append(_v(rel_lock, "approval_lock.ac_contract_sha256 drift."))
    if any("design_contract" in k for k in lock_data["artifact_hashes"]):
        errors.append(_v(rel_lock, "approval_lock must never include AADR-02 design_contract hashes."))
    if not qa_expected and lock_data["qa_pre_tdd_sha256"] is not None:
        errors.append(_v(rel_lock, "qa_pre_tdd_sha256 must be null when no QAReview hook is registered."))
    if qa_expected and not lock_data["qa_pre_tdd_sha256"]:
        errors.append(_v(rel_lock, "qa_pre_tdd_sha256 required when QAReview hook is registered."))
    unit = str(lock_data["target_unit"])
    current_artifacts = collect_lock_artifacts(unit, root, contract)
    for key, exp_sha in current_artifacts.items():
        got = lock_data["artifact_hashes"].get(key)
        if got is None:
            errors.append(_v(key, f"Unhashed or missing artifact entry in approval_lock: {key!r}"))
        elif got != exp_sha:
            errors.append(_v(key, f"Approved artifact checksum mismatch for {key!r}."))
    for locked_key in sorted(lock_data["artifact_hashes"]):
        if locked_key not in current_artifacts:
            errors.append(_v(
                locked_key,
                f"Locked artifact deleted or missing from disk: {locked_key!r}.",
            ))
    return errors


def verify_approval_lock(
    unit: str,
    repo_root: Path,
    *,
    require_lock: bool = False,
    active_task_id: str | None = None,
) -> tuple[int, list[dict[str, Any]]]:
    """Verify BA-LOCK-002 approval_lock.json + .sig integrity (returns exit code & errors)."""
    root = repo_root.resolve()
    spec_dir = root / "docs" / "02_specs" / unit
    lock_path = spec_dir / "approval_lock.json"
    sig_path = spec_dir / "approval_lock.json.sig"
    ac_path = spec_dir / "ac_contract.json"

    if not lock_path.is_file():
        if require_lock:
            return 10, [_v(lock_path.relative_to(root).as_posix(), "HITL-1 approval_lock.json missing (PAUSED_HITL).")]
        return 0, []

    rel_lock = lock_path.relative_to(root).as_posix()
    lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
    schema = json.loads((root / "harness" / "core" / "schemas" / "approval_lock.v1.json").read_text(encoding="utf-8"))
    if schema_errs := [_v(rel_lock, e.message) for e in Draft202012Validator(schema).iter_errors(lock_data)]:
        return 1, schema_errs

    errors = _check_lock_fields(lock_data, (root, lock_path, ac_path), active_task_id, _has_qa_hook(root))
    if not _verify_sig_file(lock_path, sig_path, root, str(lock_data["approved_by"])):
        errors.append(_v(sig_path.relative_to(root).as_posix(), "Detached signature approval_lock.json.sig missing or invalid."))
    return (1 if errors else 0), errors
