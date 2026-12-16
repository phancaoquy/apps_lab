"""odoo-stack VerifyValidate hook enforcing ui_tier, design_contract_sha256, and stack_unit parity."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def run_verify_validate(ctx: dict[str, Any]) -> list[str]:
    """Validate stack_extensions.odoo_stack invariants inside Core validate-contract --stage AADR-05."""
    root = Path(str(ctx.get("repo_root") or ".")).resolve()
    unit = str(ctx.get("target_unit") or "").strip()
    proof = ctx.get("proof_state") or {}
    contract = ctx.get("ac_contract") or {}
    ext = (proof.get("stack_extensions") or {}).get("odoo_stack")
    if not isinstance(ext, dict):
        return ["Missing proof_state.stack_extensions.odoo_stack"]

    errs: list[str] = []
    ui_tier = str(ext.get("ui_tier") or "none")
    dc_sha = ext.get("design_contract_sha256")
    if ui_tier == "owl_scss" and not dc_sha:
        errs.append("owl_scss requires non-null design_contract_sha256")
    if ui_tier != "owl_scss" and dc_sha is not None:
        errs.append("design_contract_sha256 must be null unless ui_tier == owl_scss")

    qp = proof.get("quantitative_proof") or {}
    ui_mode = str((contract.get("ui_probe") or {}).get("mode") or "backend_only")
    ui_metrics = qp.get("ui_ux_metrics")
    if ui_mode != "backend_only" and isinstance(ui_metrics, dict):
        prof = ui_metrics.get("probe_profile")
        if ui_tier == "owl_scss" and prof != "full_design":
            errs.append("ui_tier owl_scss requires probe_profile == full_design")
        if ui_tier == "xml_only" and prof != "smoke":
            errs.append("ui_tier xml_only requires probe_profile == smoke")

    unit_rel = str(contract.get("target_unit_path") or f"02_modules/custom/{unit}").strip("/")
    js_dir = root / unit_rel / "static" / "tests"
    has_js = js_dir.is_dir() and any(js_dir.glob("*.test.js"))
    if has_js and qp.get("stack_unit") is None:
        errs.append("static/tests/*.test.js present but quantitative_proof.stack_unit is null")
    return errs
