"""AADR-05 public facade and strict unconditional PROVED cross-contract validator."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

from harness.core.fsm.store import StateStore, resolve_harness_dir
from harness.core.plugin_loader import has_hook, load_enabled_plugins, ordered_handlers
from harness.core.validate_contract import load_schema_registry, sha256_file, validate_artifact
from harness.core.verify.fast_tier import FastOptions, run_fast_tier
from harness.core.verify.full_tier import FullOptions, run_full_tier


def run_verify_fast(
    repo_root: Path,
    target_unit: str,
    *,
    target_unit_path: str | None = None,
    task_id: str = "T-LOCAL",
) -> dict[str, Any]:
    """Run Fast Tier verification; strictly read-only when ODOO_HARNESS_AGENT=1."""
    return run_fast_tier(
        repo_root,
        target_unit,
        FastOptions(
            target_unit_path=target_unit_path,
            task_id=task_id,
            write_artifacts=os.environ.get("ODOO_HARNESS_AGENT") != "1",
        ),
    )


def run_verify_full(
    repo_root: Path,
    target_unit: str,
    opts: FullOptions | None = None,
) -> dict[str, Any]:
    """Run 2x idempotent Full Tier verification and emit proof_state.json."""
    return run_full_tier(repo_root, target_unit, opts)


def _check_ui_ux(ui: Any, ac_contract: dict[str, Any], proof: dict[str, Any], has_ev_hook: bool) -> list[str]:
    ui_mode = str((ac_contract.get("ui_probe") or {}).get("mode") or "backend_only")
    if ui_mode == "backend_only" or not has_ev_hook:
        return [] if ui is None else ["ui_ux_metrics must be null when backend_only or VerifyEvidence absent"]
    if not isinstance(ui, dict) or proof.get("precheck_passed") is not True:
        return ["ui_ux_metrics and precheck_passed=true required when UI probe active"]
    errs: list[str] = []
    if int(ui.get("console_errors", 1)) != 0 or int(ui.get("rpc_tracebacks", 1)) != 0 or ui.get("zero_horizontal_overflow") is not True:
        errs.append("UI probe console/rpc/overflow errors must be 0/0/True")
    prof = ui.get("probe_profile")
    if prof == "smoke":
        if any(ui.get(k) is not None for k in ("wcag_violations_serious_critical", "token_mismatches", "measured_cls")):
            errs.append("smoke probe must leave WCAG/token_mismatches/measured_cls null")
    elif prof == "full_design":
        cls = ui.get("measured_cls")
        if ui.get("wcag_violations_serious_critical") != 0 or ui.get("token_mismatches") != 0 or cls is None or not (0.0 <= float(cls) <= 0.1):
            errs.append("full_design requires wcag=0, token_mismatches=0, and 0.0 <= CLS <= 0.1")
    else:
        errs.append(f"Invalid probe_profile: {prof!r}")
    return errs


def _check_acs_and_nodes(qp: dict[str, Any], ac_contract: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    passed_nodes = set(qp.get("passed_test_nodes") or [])
    acs = ac_contract.get("acceptance_criteria", [])
    for ac in acs:
        if ac.get("type") in {"unit", "property_invariant", "stack_unit"} and ac.get("test_node") and str(ac["test_node"]) not in passed_nodes:
            errs.append(f"Missing passed_test_nodes entry for {ac.get('ac_id')}: {ac['test_node']}")
    prop_acs = [str(ac["ac_id"]) for ac in acs if ac.get("type") == "property_invariant"]
    pi = qp.get("property_invariants") or {}
    if int(pi.get("counterexamples", 0)) != 0 or not set(prop_acs).issubset(set(pi.get("executed_property_ac_ids") or [])):
        errs.append("Missing executed_property_ac_ids or non-zero counterexamples")
    if prop_acs and int(pi.get("examples_tested", 0)) < 10 * len(prop_acs):
        errs.append("Insufficient property invariant examples")
    gold_acs = [str(ac["ac_id"]) for ac in acs if ac.get("type") == "golden_fixture"]
    gf = qp.get("golden_fixtures") or {}
    if int(gf.get("cell_mismatches", 0)) != 0 or not set(gold_acs).issubset(set(gf.get("executed_golden_ac_ids") or [])):
        errs.append("Missing executed_golden_ac_ids or non-zero golden mismatches")
    if int(gf.get("datasets_checked", 0)) < len(gold_acs):
        errs.append("Insufficient golden datasets_checked")
    stack_acs = [ac for ac in acs if ac.get("type") == "stack_unit"]
    su = qp.get("stack_unit")
    if stack_acs and (not isinstance(su, dict) or int(su.get("passed", 0)) < len(stack_acs)):
        errs.append("stack_unit insufficient for declared stack_unit ACs")
    return errs


def validate_aadr05_proved(
    repo_root: Path,
    target_unit: str,
    proof: dict[str, Any],
    ac_contract: dict[str, Any] | None = None,
) -> list[str]:
    """Validate PROVED proof_state against schema, AADR-05 invariants, and VerifyValidate hooks."""
    root = repo_root.resolve()
    reg_root = root if (root / "harness" / "core" / "schemas" / "registry.json").is_file() else Path(__file__).resolve().parents[3]
    schemas = load_schema_registry(reg_root)
    errs = validate_artifact(schemas["proof_state"], proof)
    if proof.get("status") != "PROVED":
        return errs or ["proof_state.status is not PROVED"]

    contract = ac_contract or (json.loads((root / "docs" / "02_specs" / target_unit / "ac_contract.json").read_text(encoding="utf-8")) if (root / "docs" / "02_specs" / target_unit / "ac_contract.json").is_file() else {"acceptance_criteria": []})
    qp = proof.get("quantitative_proof") or {}
    ua = qp.get("unit_ac") or {}
    if int(ua.get("failed", 0)) != 0 or int(ua.get("skipped", 0)) != 0 or int(ua.get("errors", 0)) != 0:
        errs.append("unit_ac must have 0 failed/skipped/errors")
    su = qp.get("stack_unit")
    if su is not None and (int(su.get("failed", 0)) != 0 or int(su.get("skipped", 0)) != 0 or int(su.get("errors", 0)) != 0):
        errs.append("stack_unit must have 0 failed/skipped/errors")

    has_plugins = (root / "harness" / "config.yaml").is_file() and (root / "harness" / "plugins").is_dir()
    plugins = load_enabled_plugins(root) if has_plugins else []
    if has_hook(plugins, "AADR-03"):
        task_id = proof.get("task_id")
        if not isinstance(task_id, str) or not task_id or Path(task_id).name != task_id:
            errs.append("Kernel proof has an invalid task ID for dependency evidence")
        else:
            dep_path = resolve_harness_dir(root) / "runs" / task_id / "dep_manifest.json"
            if not dep_path.is_file() or proof.get("dep_manifest_sha256") != sha256_file(dep_path):
                errs.append("Missing or unbound dependency manifest for AADR-03")
    errs.extend(_check_acs_and_nodes(qp, contract))
    errs.extend(_check_ui_ux(qp.get("ui_ux_metrics"), contract, proof, has_hook(plugins, "VerifyEvidence")))

    pmap = {p.plugin_id: p for p in plugins}
    for h in ordered_handlers(plugins, "VerifyValidate"):
        rel_py, fn_name = h.entrypoint.split(":", 1)
        target = (pmap[h.plugin_id].plugin_dir / rel_py).resolve()
        key = f"_aadr05_vv_{hashlib.sha256(str(target).encode('utf-8')).hexdigest()[:10]}"
        mod = sys.modules.get(key)
        if mod is None:
            spec = importlib.util.spec_from_file_location(key, str(target))
            if spec is None or spec.loader is None:
                continue
            mod = importlib.util.module_from_spec(spec)
            sys.modules[key] = mod
            spec.loader.exec_module(mod)
        out = getattr(mod, fn_name)({"repo_root": str(root), "target_unit": target_unit, "proof_state": proof, "ac_contract": contract})
        if isinstance(out, list):
            errs.extend(str(x) for x in out)
        elif isinstance(out, dict) and out.get("errors"):
            errs.extend(str(x) for x in out["errors"])
    return errs


def validate_aadr05_stage(repo_root: Path, target_unit: str) -> int:
    """CLI handler for `validate-contract --stage AADR-05 --unit <target_unit>`."""
    root = repo_root.resolve()
    store = StateStore.from_repo(root)
    task = store.find_task_for_unit(target_unit)
    if task is None:
        return 1
    p_file = resolve_harness_dir(root) / "runs" / str(task["task_id"]) / "proof_state.json"
    if not p_file.is_file():
        return 1
    errs = validate_aadr05_proved(root, target_unit, json.loads(p_file.read_text(encoding="utf-8")))
    return 0 if not errs else 1
