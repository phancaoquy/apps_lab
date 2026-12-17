"""dev-pipeline QAReview gate handler (PLUG-003, qa_review.v1.json)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

MAX_QA_ROUNDS = 2


def lenses_for_work_kind(work_kind: str) -> tuple[str, ...]:
    """Return deterministic adversarial-review lens tuple by work_kind."""
    if work_kind == "tinker":
        return ("Skeptic",)
    return ("Skeptic", "Architect", "Minimalist")


def review_route(capabilities: dict[str, Any]) -> str:
    """Describe how the caller can obtain evidence from an isolated reviewer."""
    if capabilities.get("native_isolated_review") is True:
        return "cold_subagent"
    if capabilities.get("configured_isolated_runner") is True:
        return "configured_runner"
    return "review_packet"


def _sha256_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _load_qa_schema(repo_root: Path) -> Draft202012Validator:
    schema_path = repo_root / "harness" / "core" / "schemas" / "qa_review.v1.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def validate_qa_review_file(
    qa_path: Path,
    repo_root: Path,
    *,
    expected_ac_sha256: str | None = None,
    expected_commit_sha: str | None = None,
) -> list[str]:
    """Validate one qa_review.{pre_tdd,post_code}.r<N>.json record."""
    if not qa_path.is_file():
        return [f"PLUG-003: missing QA review artifact {qa_path}"]
    data = json.loads(qa_path.read_text(encoding="utf-8"))
    validator = _load_qa_schema(repo_root)
    errors = [f"PLUG-003: schema error: {err.message}" for err in validator.iter_errors(data)]
    if errors:
        return errors

    if not 1 <= int(data["qa_round"]) <= MAX_QA_ROUNDS:
        errors.append("PLUG-003: exceeded 2-round adversarial review cap (HARD STOP)")
    if data["status"] != "PASS" or int(data["blocking_count"]) > 0:
        errors.append(f"PLUG-003: status={data['status']!r}, blocking_count={data['blocking_count']}")
    if data["phase"] == "pre_tdd":
        if data["qa_edge_cases_checked"] is not True:
            errors.append("PLUG-003: pre_tdd PASS requires qa_edge_cases_checked == true")
        if expected_ac_sha256 and data["ac_contract_sha256"] != expected_ac_sha256:
            errors.append("PLUG-003: pre_tdd ac_contract_sha256 drift vs ac_contract.json")
    elif expected_commit_sha and data["commit_sha"] != expected_commit_sha:
        errors.append("PLUG-003: post_code commit_sha mismatch vs W")
    return errors


def run_qa(context: dict[str, Any]) -> dict[str, Any]:
    """Hook handler entrypoint for QAReview (pre_tdd / post_code)."""
    repo_root = Path(str(context["repo_root"])).resolve()
    run_dir = Path(str(context["run_dir"])).resolve()
    phase = str(context.get("phase") or "pre_tdd")
    work_kind = str(context.get("work_kind") or "workflow")
    lenses = list(lenses_for_work_kind(work_kind))

    matches = sorted(
        (p for p in run_dir.glob(f"qa_review.{phase}.r*.json") if p.stem.rsplit(".r", 1)[-1].isdigit()),
        key=lambda p: int(p.stem.rsplit(".r", 1)[-1]),
    )
    if not matches:
        return {
            "status": "BLOCKED",
            "lenses": lenses,
            "review_request": {
                "route": review_route(context.get("review_capabilities") or {}),
                "task_id": context.get("task_id"),
                "phase": phase,
                "lenses": lenses,
                "read_only": True,
                "fresh_context": True,
                "ac_contract_path": context.get("ac_contract_path"),
                "commit_sha": context.get("commit_sha"),
                "proof_path": str(run_dir / "proof_state.json") if phase == "post_code" else None,
                "baseline_path": str(run_dir / "qa_review" / "REVIEW_BASELINE.json"),
                "expected_record": str(run_dir / f"qa_review.{phase}.r<N>.json"),
            },
            "errors": [f"PLUG-003: no qa_review.{phase}.r<N>.json found in {run_dir}"],
        }

    latest = matches[-1]
    ac_sha = _sha256_file(Path(str(context["ac_contract_path"]))) if context.get("ac_contract_path") else None
    commit_sha = str(context["commit_sha"]) if context.get("commit_sha") else None
    errors = validate_qa_review_file(
        latest,
        repo_root,
        expected_ac_sha256=ac_sha,
        expected_commit_sha=commit_sha,
    )
    return {
        "status": "PASS" if not errors else "BLOCKED",
        "lenses": lenses,
        "qa_review_path": str(latest),
        "qa_review_sha256": _sha256_file(latest),
        "errors": errors,
    }
