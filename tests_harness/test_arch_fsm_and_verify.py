"""Executable reference validators for AADR-05/07/08 proof, UI tiers, rollback, and receipts."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _read(rel_path: str) -> str:
    """Read a workspace UTF-8 file relative to REPO_ROOT."""
    return (REPO_ROOT / rel_path).read_text(encoding="utf-8")


@dataclass(frozen=True)
class RollbackQuery:
    """Parameters for AADR-07 rollback prev_version resolution."""

    receipts: list[dict[str, object]]
    target_unit: str
    target_env: str
    current_task_id: str
    deployed_baseline: str | None = None
    prior_releases: int = 0


@dataclass(frozen=True)
class ReceiptCtx:
    """Parameters for synthesizing an 18-field ROLLBACK_FAILED deploy receipt."""

    task_id: str
    target_unit: str
    target_env: str
    receipt_seq: int
    worktree_sha: str
    main_sha: str
    deploy_sha: str
    review_sha: str


def _resolve_rollback_prev_version(q: RollbackQuery) -> str | None:
    """Resolve pre-deploy prev_version from receipts, excluding current_task_id."""
    if q.deployed_baseline is not None and q.deployed_baseline != "none":
        if "-" in q.deployed_baseline and not q.deployed_baseline.startswith(f"{q.target_unit}-"):
            raise ValueError(f"Foreign baseline tag {q.deployed_baseline!r} for unit {q.target_unit!r}")
        return q.deployed_baseline.removeprefix(f"{q.target_unit}-")

    prior = [r for r in q.receipts if r.get("target_unit") == q.target_unit and r.get("target_env") == q.target_env and r.get("task_id") != q.current_task_id]
    prior.sort(key=lambda r: (int(r.get("receipt_seq") or 0), str(r.get("completed_at", "")), str(r.get("task_id", ""))))
    if not prior:
        if q.deployed_baseline == "none" or q.prior_releases == 0:
            return None
        raise RuntimeError("Unresolved baseline: prior_releases >= 1 with zero receipts")
    latest = prior[-1]
    if latest.get("status") == "ROLLED_BACK":
        val = latest.get("rollback_target_version") or latest.get("rollback_target_commit_sha")
        return str(val) if val is not None else None
    if latest.get("status") == "ROLLBACK_FAILED":
        raise RuntimeError("Latest prior receipt is ROLLBACK_FAILED")
    for item in reversed(prior):
        if item.get("status") == "DEPLOYED":
            val = item.get("deployed_version") if item.get("deployed_version") is not None else item.get("deployed_commit_sha")
            if val is not None:
                return str(val)
    return None


def _select_evidence_gates(ui_probe_target: dict[str, object]) -> set[str]:
    """Select VerifyEvidence gates via stack-neutral probe_profile."""
    profile = ui_probe_target.get("probe_profile", "smoke")
    base = {"console_rpc", "overflow", "screenshots"}
    if profile == "full_design":
        return base | {"wcag", "cls", "css_tokens"}
    if profile == "smoke":
        return base
    raise ValueError(f"Unsupported probe_profile: {profile}")


def _should_run_docs_004_005(context: dict[str, object], prior_releases: int) -> bool:
    """Check whether whole-module DOCS-004/DOCS-005 should run."""
    return prior_releases > 0 and context.get("state") != "AADR04_DEBUG_GATE" and context.get("edited_path") is None


def _filter_odoo_tests_init(test_modules: dict[str, set[str]], stack_prefixes: tuple[str, ...] = ("odoo",)) -> list[str]:
    """Return sorted test module names matching enabled stack_test_import_prefixes."""
    return sorted(mod for mod, imps in test_modules.items() if any(imp == pfx or imp.startswith(pfx + ".") for imp in imps for pfx in stack_prefixes))


def _validate_ui_metrics(ac_contract: dict[str, object], proof: dict[str, object], has_verify_evidence: bool) -> list[str]:
    """Validate ui_ux_metrics nullability, full_design CLS/WCAG/tokens, and smoke nullables."""
    ui_mode = str((ac_contract.get("ui_probe") or {}).get("mode", "backend_only"))
    ui = (proof.get("quantitative_proof") or {}).get("ui_ux_metrics")
    if ui_mode == "backend_only" or not has_verify_evidence:
        return ["unexpected_ui_ux_metrics"] if ui is not None else []
    if not isinstance(ui, dict):
        return ["missing_ui_ux_metrics"]
    errs: list[str] = []
    prof = ui.get("probe_profile")
    if prof == "full_design":
        cls_val = ui.get("measured_cls")
        if cls_val is None or not 0.0 <= float(cls_val) <= 0.1:
            errs.append("invalid_full_design_cls")
        if ui.get("wcag_violations_serious_critical") != 0 or ui.get("token_mismatches") != 0:
            errs.append("invalid_full_design_checks")
    elif prof == "smoke":
        if any(ui.get(k) is not None for k in ("wcag_violations_serious_critical", "token_mismatches", "measured_cls")):
            errs.append("invalid_smoke_nullables")
    else:
        errs.append("invalid_probe_profile")
    return errs


def _validate_aadr05_ui_and_props(ac_contract: dict[str, object], proof: dict[str, object], *, has_verify_evidence: bool = True) -> list[str]:
    """Reference AADR-05 PROVED validator checking CLS, smoke, VerifyEvidence, and property coverage."""
    errors: list[str] = []
    prop_acs = [ac["ac_id"] for ac in ac_contract.get("acceptance_criteria", []) if ac.get("type") == "property_invariant"]
    qp = proof.get("quantitative_proof") or {}
    if prop_acs:
        pi = qp.get("property_invariants") or {}
        if not set(prop_acs).issubset(set(pi.get("executed_property_ac_ids") or [])):
            errors.append("missing_property_ac_id")
        if int(pi.get("examples_tested", 0)) < 10 * len(prop_acs):
            errors.append("insufficient_property_examples")
    return errors + _validate_ui_metrics(ac_contract, proof, has_verify_evidence)


def _validate_odoo_ui_tier_profile(ui_tier: str, proof: dict[str, object], ui_mode: str = "single_ui") -> list[str]:
    """Verify odoo-stack VerifyValidate rejects owl_scss under smoke and xml_only under full_design."""
    if ui_mode == "backend_only":
        return []
    ui = (proof.get("quantitative_proof") or {}).get("ui_ux_metrics") or {}
    prof = ui.get("probe_profile")
    if ui_tier == "owl_scss" and prof != "full_design":
        return ["ui_tier_owl_scss_requires_full_design"]
    if ui_tier == "xml_only" and prof != "smoke":
        return ["ui_tier_xml_only_requires_smoke"]
    return []


def _validate_per_model_pre_upgrade_seed(affected_models: set[str], seed_counts: dict[str, int]) -> list[str]:
    """Return affected models missing at least 1 pre-upgrade seeded record."""
    return sorted(m for m in affected_models if seed_counts.get(m, 0) < 1)


def _synthesize_rollback_failed_receipt(ctx: ReceiptCtx) -> dict[str, object]:
    """Synthesize a valid 18-field ROLLBACK_FAILED deploy_receipt.v1.json payload."""
    return {
        "schema_version": 1, "receipt_seq": ctx.receipt_seq, "task_id": ctx.task_id,
        "target_unit": ctx.target_unit, "target_env": ctx.target_env, "deployed_version": None,
        "approved_worktree_sha": ctx.worktree_sha, "merged_main_sha": ctx.main_sha, "deployed_commit_sha": ctx.deploy_sha,
        "review_decision_sha256": ctx.review_sha, "release_entry_hash": None, "git_tag": None,
        "idempotency_run2_changed": None, "rollback_target_version": None, "rollback_target_commit_sha": None,
        "status": "ROLLBACK_FAILED", "completed_at": "2026-12-16T00:00:00Z", "stack_extensions": {},
    }


def test_arch01_arch02_m04_rollback_and_profiles() -> None:
    """ARCH-01/02 & M-04: Rollback excludes current task, selects UI gates, and skips single-file DOCS-004/005."""
    initial = [{"receipt_seq": 1, "task_id": "T-101", "target_unit": "x_mod", "target_env": "staging", "status": "DEPLOYED", "deployed_version": "19.0.1.0.0"}]
    assert _resolve_rollback_prev_version(RollbackQuery(initial, "x_mod", "staging", "T-101")) is None
    upgrade = [{**initial[0], "task_id": "T-100"}, {**initial[0], "receipt_seq": 2, "deployed_version": "19.0.1.1.0"}]
    assert _resolve_rollback_prev_version(RollbackQuery(upgrade, "x_mod", "staging", "T-101")) == "19.0.1.0.0"
    failed_prev = [*upgrade, {"receipt_seq": 3, "task_id": "T-100b", "target_unit": "x_mod", "target_env": "staging", "status": "ROLLBACK_FAILED"}]
    assert _resolve_rollback_prev_version(RollbackQuery(failed_prev, "x_mod", "staging", "T-101", "x_mod-19.0.1.0.0")) == "19.0.1.0.0"
    branch_a = [{"receipt_seq": 1, "task_id": "T-100", "target_unit": "y_mod", "target_env": "staging", "status": "DEPLOYED", "deployed_version": None, "deployed_commit_sha": "sha_m1"}, {"receipt_seq": 2, "task_id": "T-101", "target_unit": "y_mod", "target_env": "staging", "status": "ROLLED_BACK", "rollback_target_version": None, "rollback_target_commit_sha": "sha_m1"}]
    assert _resolve_rollback_prev_version(RollbackQuery(branch_a, "y_mod", "staging", "T-102")) == "sha_m1"

    assert _select_evidence_gates({"probe_profile": "full_design"}) == {"console_rpc", "overflow", "wcag", "cls", "css_tokens", "screenshots"}
    assert _select_evidence_gates({"probe_profile": "smoke"}) == {"console_rpc", "overflow", "screenshots"}
    assert not _should_run_docs_004_005({"state": "AADR04_EXEC_LOOP", "edited_path": "models/x.py"}, prior_releases=1)
    assert _should_run_docs_004_005({"state": "AADR04_EXEC_LOOP", "edited_path": None}, prior_releases=1)


def test_qa10_qa14_verify_rollback_seed_and_ui_tiers() -> None:
    """QA-10..14: Property/UI metrics, receipt_seq order, second-env rollback, foreign tag rejection, and ui_tier parity."""
    errs = _validate_aadr05_ui_and_props({"ui_probe": {"mode": "full_flow"}, "acceptance_criteria": [{"ac_id": "AC-01", "type": "property_invariant"}]}, {"quantitative_proof": {"property_invariants": {"executed_property_ac_ids": [], "examples_tested": 1}, "ui_ux_metrics": {"probe_profile": "full_design", "measured_cls": None, "wcag_violations_serious_critical": 0, "token_mismatches": 0}}})
    assert errs == ["missing_property_ac_id", "insufficient_property_examples", "invalid_full_design_cls"]
    assert _filter_odoo_tests_init({"test_pure": {"pytest", "decimal"}, "test_orm": {"odoo.tests.common"}}) == ["test_orm"]

    skewed = [{"receipt_seq": 1, "task_id": "T-100", "target_unit": "x", "target_env": "staging", "status": "DEPLOYED", "deployed_version": "19.0.1.0.0"}, {"receipt_seq": 2, "task_id": "T-99", "target_unit": "x", "target_env": "staging", "status": "DEPLOYED", "deployed_version": "19.0.1.1.0"}, {"receipt_seq": 3, "task_id": "T-101", "target_unit": "x", "target_env": "staging", "status": "DEPLOYED", "deployed_version": "19.0.1.2.0"}]
    assert _resolve_rollback_prev_version(RollbackQuery(skewed, "x", "staging", "T-101")) == "19.0.1.1.0"
    assert _resolve_rollback_prev_version(RollbackQuery(skewed[:1], "x", "production", "T-2", "none")) is None
    with pytest.raises(RuntimeError):
        _resolve_rollback_prev_version(RollbackQuery([], "x_mod", "staging", "T-2", None, prior_releases=1))
    with pytest.raises(ValueError):
        _resolve_rollback_prev_version(RollbackQuery([], "x_mod", "staging", "T-2", "other_mod-19.0.1.0.0"))
    assert _resolve_rollback_prev_version(RollbackQuery([], "x_mod", "production", "T-2", "none", prior_releases=1)) is None

    assert _validate_per_model_pre_upgrade_seed({"res.partner", "sale.order"}, {"res.partner": 2}) == ["sale.order"]
    receipt = _synthesize_rollback_failed_receipt(ReceiptCtx("T-1", "x", "staging", 5, "w1", "m1", "r1", "sha256:" + "a" * 64))
    assert len(receipt) == 18 and receipt["status"] == "ROLLBACK_FAILED" and receipt["idempotency_run2_changed"] is None
    assert _validate_aadr05_ui_and_props({"ui_probe": {"mode": "single_ui"}, "acceptance_criteria": []}, {"quantitative_proof": {"ui_ux_metrics": None}}, has_verify_evidence=False) == []
    assert "invalid_full_design_cls" in _validate_aadr05_ui_and_props({"ui_probe": {"mode": "full_flow"}, "acceptance_criteria": []}, {"quantitative_proof": {"ui_ux_metrics": {"probe_profile": "full_design", "measured_cls": -0.05, "wcag_violations_serious_critical": 0, "token_mismatches": 0}}})
    assert "invalid_smoke_nullables" in _validate_aadr05_ui_and_props({"ui_probe": {"mode": "single_ui"}, "acceptance_criteria": []}, {"quantitative_proof": {"ui_ux_metrics": {"probe_profile": "smoke", "measured_cls": 0.01, "wcag_violations_serious_critical": None, "token_mismatches": None}}})
    assert _validate_odoo_ui_tier_profile("owl_scss", {"quantitative_proof": {"ui_ux_metrics": {"probe_profile": "smoke"}}}) == ["ui_tier_owl_scss_requires_full_design"]
    assert _validate_odoo_ui_tier_profile("xml_only", {"quantitative_proof": {"ui_ux_metrics": {"probe_profile": "full_design"}}}) == ["ui_tier_xml_only_requires_smoke"]
    assert _validate_odoo_ui_tier_profile("owl_scss", {"quantitative_proof": {"ui_ux_metrics": {"probe_profile": "full_design"}}}) == []
    assert re.search(r"task_id != current_task_id|excluding `task_id == current_task_id`", _read("docs/04_plans/active/aadr-07-idempotent-deploy-contracts-thin-fsm.md")) is not None
