"""AADR-05 Full Tier runner (2x idempotency, direct VerifyFull/Evidence/Teardown, TOCTOU guard)."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from harness.core.fsm.store import resolve_harness_dir
from harness.core.plugin_loader import (
    has_hook,
    load_enabled_plugins,
    load_module_from_path,
    ordered_handlers,
)
from harness.core.verify.fast_tier import (
    FastOptions,
    build_fail_delta,
    partition_tests_by_prefixes,
    resolve_unit_dir,
    run_fast_tier,
    run_pure_pytest,
)
from harness.core.verify.golden_runner import (
    redact_golden_diff,
    run_stripped_golden_suite,
)

_HYP_EXAMPLES_RE = re.compile(r"(\d+)\s+passing(?: examples\b|,\s+\d+\s+failing)", re.IGNORECASE)
_HYP_NODE_RE = re.compile(r"^([^\s].*\.py::.*):\s*$")


def _measured_property_examples(raw: str, unit_rel: str) -> dict[str, int]:
    """Group Hypothesis statistics by the pytest node that emitted them."""
    totals: dict[str, int] = {}
    current: str | None = None
    prefix = unit_rel.strip("/") + "/"
    for line in raw.splitlines():
        if line.startswith(("=", "_")):
            current = None
        if match := _HYP_NODE_RE.fullmatch(line):
            reported = match.group(1).replace("\\", "/")
            current = reported.rsplit("/" + prefix, 1)[-1].removeprefix(prefix)
        if current is not None:
            totals[current] = totals.get(current, 0) + sum(int(n) for n in _HYP_EXAMPLES_RE.findall(line))
    return totals


@dataclass(frozen=True)
class FullOptions:
    """Options controlling Full Tier verification execution."""

    target_unit_path: str | None = None
    task_id: str = "T-LOCAL"
    commit_sha: str | None = None
    deployed_baseline: str | None = None
    target_env: str = "staging"
    orm_test_runner: Any = None
    hoot_runner: Any = None
    teardown_fn: Any = None


def _sha256_or_zero(path: Path) -> str:
    if path.is_file():
        return f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"
    return "sha256:" + "0" * 64


def _load_ac_contract(root: Path, unit: str) -> dict[str, Any]:
    cand = root / "docs" / "02_specs" / unit / "ac_contract.json"
    if cand.is_file():
        return json.loads(cand.read_text(encoding="utf-8"))
    return {"target_unit": unit, "ui_probe": {"mode": "backend_only"}, "acceptance_criteria": []}


def _git_head_sha(root: Path, fallback: str | None) -> str:
    if fallback:
        return fallback
    proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(root), check=False, capture_output=True, text=True)
    sha = proc.stdout.strip()
    return sha if re.fullmatch(r"[a-f0-9]{7,40}", sha) else "0000000"


def _check_toctou_clean(root: Path, expected_sha: str | None) -> bool:
    if not expected_sha or not (root / ".git").exists():
        return True
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(root), check=False, capture_output=True, text=True).stdout.strip()
    if head != expected_sha:
        return False
    st = subprocess.run(
        ["git", "status", "--porcelain", "--", ".", ":!.harness", ":!.pytest_cache", ":!**/__pycache__/**"],
        cwd=str(root),
        check=False,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return not bool(st)


def _invoke_event(plugins: list[Any], event: str, ctx: dict[str, Any]) -> list[dict[str, Any]]:
    pmap = {p.plugin_id: p for p in plugins}
    results: list[dict[str, Any]] = []
    for h in ordered_handlers(plugins, event):
        rel_py, fn_name = h.entrypoint.split(":", 1)
        target = (pmap[h.plugin_id].plugin_dir / rel_py).resolve()
        key = f"_aadr05_hk_{hashlib.sha256(str(target).encode('utf-8')).hexdigest()[:10]}"
        mod = load_module_from_path(target, mod_name=key, cache=True)
        out = getattr(mod, fn_name)(ctx)
        if isinstance(out, dict):
            results.append({"plugin_id": h.plugin_id, **out})
    return results


def _merge_hook_metrics(state: dict[str, Any], hook_out: dict[str, Any]) -> None:
    if hook_out.get("stack_unit") is not None:
        state["stack_unit"] = hook_out["stack_unit"]
    if hook_out.get("passed_test_nodes"):
        state["passed_nodes"].extend(str(n) for n in hook_out["passed_test_nodes"])
    if hook_out.get("executed_golden_ac_ids"):
        state["golden_ids"].extend(str(a) for a in hook_out["executed_golden_ac_ids"])
        state["datasets_checked"] += int(hook_out.get("datasets_checked", 0))
    if hook_out.get("stack_extensions"):
        for k, v in hook_out["stack_extensions"].items():
            state["stack_ext"][k] = v


def _run_verify_hooks(plugins: list[Any], ctx: dict[str, Any], artifacts: dict[str, Any], state: dict[str, Any], contract: dict[str, Any], unit: str, opts: FullOptions) -> dict[str, Any] | None:
    for res in _invoke_event(plugins, "VerifyFull", ctx):
        if res.get("status") == "FAIL" or int(res.get("exit_code", 0)) != 0:
            return build_fail_delta(opts.task_id, "full", {"rule_id": str(res.get("rule_id") or "VERIFY-FULL-FAIL"), "location": str(res.get("location") or unit), "message": str(res.get("message") or "VerifyFull failed"), "hint": "Fix runtime/ORM failure"}, opts.commit_sha)
        artifacts.update(res.get("artifacts") or {})
        _merge_hook_metrics(state, res)

    ui_mode = str((contract.get("ui_probe") or {}).get("mode") or "backend_only")
    if ui_mode != "backend_only" and has_hook(plugins, "VerifyEvidence"):
        ev_ctx = {**ctx, "ui_probe_target": artifacts.get("ui_probe_target")}
        for ev in _invoke_event(plugins, "VerifyEvidence", ev_ctx):
            if ev.get("status") == "FAIL" or int(ev.get("exit_code", 0)) != 0:
                return build_fail_delta(opts.task_id, "full", {"rule_id": str(ev.get("rule_id") or "UI-PROBE-FAIL"), "location": str(ev.get("location") or unit), "message": str(ev.get("message") or "VerifyEvidence failed"), "hint": "Fix console/CLS/WCAG/CSS failure"}, opts.commit_sha)
            state["precheck_passed"] = ev.get("precheck_passed")
            state["evidence_dir"] = ev.get("evidence_dir")
            state["media_sha256"] = ev.get("media_sha256")
            state["ui_ux_metrics"] = ev.get("ui_ux_metrics")
    return None


def _run_teardown_hooks(plugins: list[Any], ctx: dict[str, Any], artifacts: dict[str, Any], state: dict[str, Any], unit: str, opts: FullOptions) -> dict[str, Any] | None:
    td_ctx = {**ctx, "teardown_handle": artifacts.get("teardown_handle")}
    try:
        for td in _invoke_event(plugins, "VerifyTeardown", td_ctx):
            state["teardown_observed"] = True
            state["orphaned_dbs"] += int(td.get("orphaned_dbs", 0))
            if td.get("status") == "FAIL" or int(td.get("exit_code", 0)) != 0:
                raise RuntimeError(str(td.get("message") or "VerifyTeardown failed"))
        if artifacts.get("teardown_handle") and not state["teardown_observed"]:
            raise RuntimeError("VerifyTeardown provider is required to prove database cleanup")
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        return build_fail_delta(opts.task_id, "full", {"rule_id": "TEARDOWN-UNPROVED", "location": unit, "message": str(exc)[:380], "hint": "Provide measured cleanup evidence before PROVED"}, opts.commit_sha)
    return None

def _execute_plugin_pipeline(root: Path, unit: str, contract: dict[str, Any], opts: FullOptions) -> tuple[dict[str, Any], dict[str, Any] | None]:
    has_plugins = (root / "harness" / "config.yaml").is_file() and (root / "harness" / "plugins").is_dir()
    plugins = load_enabled_plugins(root) if has_plugins else []
    artifacts: dict[str, Any] = {}
    state: dict[str, Any] = {
        "stack_unit": None, "passed_nodes": [], "golden_ids": [], "datasets_checked": 0,
        "stack_ext": {}, "precheck_passed": None, "evidence_dir": None, "media_sha256": None,
        "ui_ux_metrics": None, "orphaned_dbs": 0, "teardown_observed": False,
    }
    ctx: dict[str, Any] = {
        "repo_root": str(root), "target_unit": unit, "task_id": opts.task_id, "ac_contract": contract,
        "deployed_baseline": opts.deployed_baseline, "target_env": opts.target_env, "verify_full_artifacts": artifacts,
        "orm_test_runner": opts.orm_test_runner, "hoot_runner": opts.hoot_runner, "teardown_fn": opts.teardown_fn,
    }
    primary_fail: dict[str, Any] | None = None
    teardown_fail: dict[str, Any] | None = None
    try:
        primary_fail = _run_verify_hooks(plugins, ctx, artifacts, state, contract, unit, opts)
    finally:
        teardown_fail = _run_teardown_hooks(plugins, ctx, artifacts, state, unit, opts)
    return state, teardown_fail if teardown_fail is not None else primary_fail


def _run_single_full_pass(root: Path, unit: str, opts: FullOptions) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    fast_res = run_fast_tier(root, unit, FastOptions(target_unit_path=opts.target_unit_path, task_id=opts.task_id, write_artifacts=False))
    if fast_res.get("status") == "FAIL":
        return None, fast_res

    contract = _load_ac_contract(root, unit)
    unit_dir = resolve_unit_dir(root, unit, opts.target_unit_path)
    unit_rel = unit_dir.relative_to(root).as_posix()
    prefixes = tuple(fast_res.get("stack_prefixes") or [])

    pure_main, _ = partition_tests_by_prefixes(unit_dir, prefixes, ("tests/test_*.py",))
    pure_ac, _ = partition_tests_by_prefixes(unit_dir, prefixes, ("tests/ac/test_*.py",))
    prop_acs = [ac["ac_id"] for ac in contract.get("acceptance_criteria", []) if ac.get("type") == "property_invariant"]
    py_main = run_pure_pytest(root, pure_main, unit_rel, seed=0 if prop_acs else None)
    py_ac = run_pure_pytest(root, pure_ac, unit_rel, seed=0 if prop_acs else None)
    if py_main["failed"] > 0 or py_main["skipped"] > 0 or py_main["errors"] > 0 or py_ac["failed"] > 0 or py_ac["skipped"] > 0 or py_ac["errors"] > 0:
        msg = redact_golden_diff(py_ac["raw"][-260:])
        return None, build_fail_delta(opts.task_id, "full", {"rule_id": "AC-TEST-FAIL", "location": (py_ac["failed_nodes"] or [unit_rel])[0], "message": msg, "hint": "Fix blackbox AC failure"}, opts.commit_sha)

    g_res = run_stripped_golden_suite(root, unit_rel, contract)
    if g_res.get("status") == "FAIL":
        return None, build_fail_delta(opts.task_id, "full", {"rule_id": str(g_res.get("rule_id") or "GOLDEN-MISMATCH"), "location": str(g_res["location"]), "message": str(g_res["message"]), "hint": "Fix algorithm logic matching golden contract"}, opts.commit_sha)

    p_state, p_fail = _execute_plugin_pipeline(root, unit, contract, opts)
    if p_fail is not None:
        return None, p_fail
    if not _check_toctou_clean(root, opts.commit_sha):
        return None, {"status": "TAMPER_ABORT", "exit_code": 30, "rule_id": "FENCE-TOCTOU-001"}

    measured = {
        **_measured_property_examples(py_main["raw"], unit_rel),
        **_measured_property_examples(py_ac["raw"], unit_rel),
    }
    passed_node_set = {*py_main["nodes"], *py_ac["nodes"]}
    property_nodes = {
        str(ac["ac_id"]): str(ac.get("test_node") or "")
        for ac in contract.get("acceptance_criteria", [])
        if ac.get("type") == "property_invariant"
    }
    executed_properties = [aid for aid, node in property_nodes.items() if node in passed_node_set and measured.get(node, 0) >= 10]
    examples = sum(measured.get(node, 0) for node in set(property_nodes.values()))
    if len(executed_properties) != len(prop_acs):
        return None, build_fail_delta(opts.task_id, "full", {"rule_id": "PROPERTY-EVIDENCE-MISSING", "location": unit_rel, "message": "Measured Hypothesis statistics and a passing property test node are required", "hint": "Run each locked property AC and capture its example count"}, opts.commit_sha)
    passed_nodes = sorted({*py_main["nodes"], *py_ac["nodes"], *p_state["passed_nodes"]})
    run_dir = resolve_harness_dir(root) / "runs" / opts.task_id
    spec_dir = root / "docs" / "02_specs" / unit
    dep_p = run_dir / "dep_manifest.json"

    proved = {
        "schema_version": 1,
        "task_id": opts.task_id,
        "commit_sha": _git_head_sha(root, opts.commit_sha),
        "approval_lock_sha256": _sha256_or_zero(spec_dir / "approval_lock.json"),
        "dep_manifest_sha256": _sha256_or_zero(dep_p) if dep_p.is_file() else None,
        "static_gate_sha256": _sha256_or_zero(run_dir / "static_gate.json"),
        "precheck_passed": p_state["precheck_passed"],
        "evidence_dir": p_state["evidence_dir"],
        "media_sha256": p_state["media_sha256"],
        "status": "PROVED",
        "idempotency": {"runs_executed": 2, "run_diff_empty": True, "orphaned_dbs": int(p_state["orphaned_dbs"])},
        "quantitative_proof": {
            "unit_ac": {"passed": py_main["passed"] + py_ac["passed"], "failed": 0, "skipped": 0, "errors": 0},
            "stack_unit": p_state["stack_unit"],
            "passed_test_nodes": passed_nodes,
            "property_invariants": {"examples_tested": examples, "executed_property_ac_ids": executed_properties, "counterexamples": 0},
            "golden_fixtures": {"datasets_checked": g_res["datasets_checked"] + p_state["datasets_checked"], "executed_golden_ac_ids": [*g_res["executed_golden_ac_ids"], *p_state["golden_ids"]], "cell_mismatches": 0},
            "ui_ux_metrics": p_state["ui_ux_metrics"],
        },
        "stack_extensions": p_state["stack_ext"],
    }
    return proved, None


def _strip_volatile(proved: dict[str, Any]) -> dict[str, Any]:
    norm = deepcopy(proved)
    norm.pop("media_sha256", None)
    ui = (norm.get("quantitative_proof") or {}).get("ui_ux_metrics")
    if isinstance(ui, dict):
        ui.pop("telemetry_warn_only", None)
    return norm


def run_full_tier(repo_root: Path, target_unit: str, opts: FullOptions | None = None) -> dict[str, Any]:
    """Execute 2x idempotent Full Tier verification and emit .harness/runs/<tid>/proof_state.json."""
    opt = opts or FullOptions()
    root = repo_root.resolve()
    h_dir = resolve_harness_dir(root)
    run1, fail1 = _run_single_full_pass(root, target_unit, opt)
    if fail1 is not None or run1 is None:
        out = fail1 or build_fail_delta(opt.task_id, "full", {"rule_id": "FULL-FAIL", "location": target_unit, "message": "Full tier failed", "hint": "Inspect failure"}, opt.commit_sha)
        if out.get("status") == "FAIL":
            p = h_dir / "runs" / opt.task_id / "proof_state.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8", newline="\n")
        return out

    run2, fail2 = _run_single_full_pass(root, target_unit, opt)
    if fail2 is not None or run2 is None:
        return fail2 or build_fail_delta(opt.task_id, "full", {"rule_id": "IDEMPOTENCY-FAIL", "location": target_unit, "message": "Second Full Tier pass failed", "hint": "Ensure deterministic idempotent runs"}, opt.commit_sha)

    if _strip_volatile(run1) != _strip_volatile(run2):
        fail_idemp = build_fail_delta(opt.task_id, "full", {"rule_id": "IDEMPOTENCY-DIFF", "location": target_unit, "message": "Run 1 and Run 2 ProvedPayloads diverged", "hint": "Eliminate non-deterministic test/state side effects"}, opt.commit_sha)
        p = h_dir / "runs" / opt.task_id / "proof_state.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(fail_idemp, indent=2) + "\n", encoding="utf-8", newline="\n")
        return fail_idemp

    from harness.core.verify.runner import validate_aadr05_proved

    validation_errors = validate_aadr05_proved(root, target_unit, run2)
    if validation_errors:
        fail = build_fail_delta(opt.task_id, "full", {"rule_id": "PROOF-VALIDATION-FAIL", "location": target_unit, "message": "; ".join(validation_errors)[:380], "hint": "Resolve proof contract errors before review"}, opt.commit_sha)
        p = h_dir / "runs" / opt.task_id / "proof_state.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(fail, indent=2) + "\n", encoding="utf-8", newline="\n")
        return fail

    p = h_dir / "runs" / opt.task_id / "proof_state.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(run2, indent=2) + "\n", encoding="utf-8", newline="\n")
    return run2
