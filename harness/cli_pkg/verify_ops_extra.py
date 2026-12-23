"""Formal verifier, acceptance, impact, and debug CLI commands."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from harness.cli_pkg._compat import cli_mod


def _cmd_verify_arch(args: argparse.Namespace) -> int:
    """Run enabled Phase 0 formal verifier plugins (tla_tlc, cedar_policy, z3_smt)."""
    from harness.checks.memory_lock import (
        _m2_arch_inputs,
        _m2_schema_hashes,
        _m3_arch_inputs,
        _m3_runtime_receipts,
        _sha256_file,
        canonical_sha256,
        m2_public_trace_record,
        validate_m2_acceptance_evidence,
        validate_m3_acceptance_evidence,
    )
    from harness.core.fsm.store import resolve_harness_dir
    from harness.core.plugin_loader import load_enabled_plugins
    from harness.core.validate_contract import load_schema_registry
    from harness.plugins.verifiers.cedar_policy import run as cedar_run
    from harness.plugins.verifiers.tla_tlc import run as tla_run
    from harness.plugins.verifiers.z3_smt import run as z3_run

    root = cli_mod().get_repo_root()
    runners = {"tla_tlc": tla_run.main, "cedar_policy": cedar_run.main, "z3_smt": z3_run.main}
    targets = list(runners.keys()) if args.verifier == "all" else [args.verifier]
    mode = "sabotage" if args.sabotage else "arch"
    fmt = args.output_format if args.output_format in {"goal", "json"} else "goal"
    overall = 0
    evidence_dir = Path(args.evidence_dir).resolve() if args.evidence_dir else None
    task_id = args.trace_task_id
    milestone = getattr(args, "milestone", "M2")
    if evidence_dir:
        runs_root = (resolve_harness_dir(root) / "runs").resolve()
        if not evidence_dir.is_relative_to(runs_root):
            print("Milestone evidence requires an --evidence-dir under .harness/runs/.", file=sys.stderr)
            return 2
        if args.sabotage or args.verifier != "all":
            print("Milestone evidence requires an architecture run of all three verifiers.", file=sys.stderr)
            return 2
        if milestone == "M2" and (not task_id or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", task_id)):
            print("M2 evidence requires --trace-task-id.", file=sys.stderr)
            return 2
        if milestone == "M3" and task_id:
            print("M3 evidence uses live S3 receipts; omit --trace-task-id.", file=sys.stderr)
            return 2
    plugins = load_enabled_plugins(root)
    before_inputs = (
        (_m2_arch_inputs if milestone == "M2" else _m3_arch_inputs)(root, plugins)
        if evidence_dir and not args.sabotage else None
    )
    initial_trace = None
    if evidence_dir and milestone == "M2":
        try:
            initial_trace = m2_public_trace_record(root, task_id, canonical_sha256(before_inputs))
        except (OSError, ValueError) as exc:
            print(f"M2 evidence blocked: {exc}", file=sys.stderr)
            return 1
    results: list[dict[str, object]] = []
    for vid in targets:
        result_path = evidence_dir / f"{vid}.json" if evidence_dir and not args.sabotage else None
        argv = ["--mode", mode, "--task-id", f"ARCH-{vid}", "--format", fmt]
        if result_path:
            argv.extend(["--output", str(result_path), "--log-dir", str(evidence_dir)])
        rc = runners[vid](argv)
        if rc != 0:
            overall = rc
        if result_path:
            try:
                result = json.loads(result_path.read_text(encoding="utf-8"))
                result["arch_inputs_sha256"] = canonical_sha256(before_inputs)
                result_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
                results.append({"plugin_id": vid, "path": result_path.relative_to(root).as_posix(), "status": result.get("status"), "exit_code": result.get("exit_code"), "sha256": _sha256_file(result_path)})
            except (OSError, ValueError):
                overall = 1
    if evidence_dir and not args.sabotage and overall == 0 and len(results) == 3:
        after_inputs = (_m2_arch_inputs if milestone == "M2" else _m3_arch_inputs)(root, plugins)
        if before_inputs != after_inputs:
            print("Milestone evidence blocked: candidate inputs changed during verification.", file=sys.stderr)
            return 1
        if milestone == "M2":
            try:
                trace = m2_public_trace_record(root, task_id, canonical_sha256(after_inputs))
            except (OSError, ValueError) as exc:
                print(f"M2 evidence blocked: {exc}", file=sys.stderr)
                return 1
            if initial_trace != trace:
                print("M2 evidence blocked: trace changed during verification.", file=sys.stderr)
                return 1
        registry = load_schema_registry(root, plugins)
        bundle = {
            "schema_version": 1,
            "milestone": milestone,
            "formal_mode": "arch",
            "active_plugins": sorted(plugin.plugin_id for plugin in plugins),
            "arch_inputs": after_inputs,
            "arch_inputs_sha256": canonical_sha256(after_inputs),
            "schema_inventory": {"ids": sorted(registry), "files": _m2_schema_hashes(root, plugins)},
            "verifiers": results,
        }
        if milestone == "M2":
            bundle.update({"trace_mode": "complete", "trace_task_id": task_id, "traces": [trace]})
        else:
            try:
                bundle["runtime_receipts"] = _m3_runtime_receipts(root)
            except (OSError, ValueError) as exc:
                print(f"M3 evidence blocked: {exc}", file=sys.stderr)
                return 1
        evidence_dir.mkdir(parents=True, exist_ok=True)
        temporary = evidence_dir / f"{milestone.lower()}_evidence.pending.json"
        temporary.write_text(json.dumps(bundle, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        try:
            validator = validate_m2_acceptance_evidence if milestone == "M2" else validate_m3_acceptance_evidence
            validator(root, temporary)
            temporary.replace(evidence_dir / f"{milestone.lower()}_evidence.json")
        except (OSError, ValueError) as exc:
            print(f"{milestone} evidence blocked: {exc}", file=sys.stderr)
            return 1
        finally:
            temporary.unlink(missing_ok=True)
    return overall


def _cmd_check_acceptance(args: argparse.Namespace) -> int:
    """Validate golden JSON diffs, xml_id feature maps, or run CDP UI smoke."""
    from harness.checks.runtime_acceptance import (
        CdpSmokeOptions,
        compare_golden_json_files,
        run_cdp_smoke,
        validate_feature_map,
    )

    if getattr(args, "golden", None):
        exp_path, act_path = (Path(p) for p in args.golden)
        diffs = compare_golden_json_files(exp_path, act_path)
        ok = not diffs
        if getattr(args, "json_output", False):
            print(json.dumps({"passed": ok, "diffs": diffs}, indent=2))
        else:
            for item in diffs:
                print(f"[DIFF] {item}")
            if ok:
                print("[PASS] golden-fixture comparison (0 diffs)")
        return 0 if ok else 1

    if getattr(args, "feature_map", None):
        fmap_path = Path(args.feature_map)
        viols = validate_feature_map(fmap_path)
        if viols:
            if getattr(args, "json_output", False):
                print(
                    json.dumps(
                        {"passed": False, "violations": [v.to_dict() for v in viols]},
                        indent=2,
                    )
                )
            else:
                for item in viols:
                    print(item.format_line())
            return 1
        if getattr(args, "run_cdp", False):
            out_dir = Path(args.out_dir) if getattr(args, "out_dir", None) else None
            report = run_cdp_smoke(
                fmap_path,
                CdpSmokeOptions(
                    odoo_url=args.odoo_url,
                    db_name=args.db_name,
                    chrome_port=int(args.chrome_port),
                    out_dir=out_dir,
                ),
            )
            ok = bool(report["rendered"]) and not (
                report["console_errors"] or report["exceptions"] or report["network_failures"]
            )
            if getattr(args, "json_output", False):
                print(json.dumps({"passed": ok, "report": report}, indent=2))
            else:
                print(f"[{'PASS' if ok else 'FAIL'}] cdp-smoke -> {report['url']}")
            return 0 if ok else 1
        if getattr(args, "json_output", False):
            print(json.dumps({"passed": True, "feature_map": str(fmap_path)}, indent=2))
        else:
            print(f"[PASS] feature-map schema valid: {fmap_path}")
        return 0

    print("Specify --golden EXPECTED ACTUAL or --feature-map PATH.", file=sys.stderr)
    return 1

def _cmd_impact(args: argparse.Namespace) -> int:
    """Analyze git diff or module dependencies and emit scoped impact chain."""
    from harness.checks.impact_graph import ImpactOptions, analyze_impact

    root = cli_mod().get_repo_root()
    report = analyze_impact(
        root,
        ImpactOptions(
            module=getattr(args, "module_name", None),
            base_ref=getattr(args, "base", None),
        ),
    )
    if getattr(args, "json_output", False):
        print(json.dumps(report.to_dict(), indent=2))
    elif getattr(args, "mermaid", False):
        print(report.to_mermaid(), end="")
    else:
        mods = ", ".join(report.affected_modules) or "<none>"
        kinds = ", ".join(report.change_kinds) or "<none>"
        gates = ", ".join(report.required_gates)
        print(f"ScopeTier={report.scope_tier} | Kinds=[{kinds}] | Modules=[{mods}]")
        print(f"Gates    : {gates}")
        print(
            f"Flags    : upgrade={report.requires_db_upgrade} "
            f"runtime={report.requires_runtime} view_render={report.view_render_hint}"
        )
    return 0


def _cmd_debug(args: argparse.Namespace) -> int:
    """Manage AC-mapped RED->FIX->GREEN debug sessions."""
    from harness.core.debug_gate import (
        debug_propose,
        debug_repro,
        debug_start,
        debug_verify,
        list_debug_sessions,
    )

    root = cli_mod().get_repo_root()
    try:
        if args.debug_action == "start":
            acs = [a.strip() for a in args.ac.split(",") if a.strip()]
            res = debug_start(
                root,
                args.bug_id,
                module=args.module,
                details=(acs, args.symptom),
            )
        elif args.debug_action == "repro":
            if args.bug_id is None and args.cmd is None:
                from harness.core.debug_gate import run_debug_repro

                fsm_res = run_debug_repro(root)
                if getattr(args, "json_output", False):
                    print(json.dumps(fsm_res, indent=2))
                else:
                    print(f"[{fsm_res['debug_gate_state']}] fsm:{fsm_res.get('task_id', '-')}")
                return int(fsm_res.get("exit_code", 1))
            if not args.bug_id or not args.cmd:
                raise ValueError("Legacy debug repro requires <bug_id> and --cmd, or pass neither for FSM AADR04_DEBUG_GATE")
            res = debug_repro(root, args.bug_id, cmd=args.cmd)
        elif args.debug_action == "propose":
            from harness.checks.impact_graph import ImpactOptions, analyze_impact

            session = next((item for item in list_debug_sessions(root) if item.get("bug_id") == args.bug_id), None)
            if session is None:
                raise ValueError(f"Debug session {args.bug_id!r} not found under .harness/debug/.")
            impact = analyze_impact(root, ImpactOptions(module=str(session["module"])))
            res = debug_propose(
                root,
                args.bug_id,
                root_cause=args.root_cause,
                fix_plan=args.fix_plan,
                impact_summary={
                    "scope_tier": impact.scope_tier,
                    "affected_modules": impact.affected_modules,
                    "required_gates": impact.required_gates,
                },
            )
        elif args.debug_action == "verify":
            res = debug_verify(root, args.bug_id)
        else:
            from harness.core.debug_gate import get_debug_status

            items = list_debug_sessions(root, active_only=bool(getattr(args, "active", False)))
            fsm_dbg = get_debug_status(root)
            if getattr(args, "json_output", False):
                print(json.dumps({"sessions": items, "fsm_debug_gate": fsm_dbg}, indent=2))
            elif not items and not fsm_dbg.get("active"):
                print("No debug sessions recorded.")
            else:
                if fsm_dbg.get("active"):
                    print(f"[{fsm_dbg['debug_gate_state']}] fsm:{fsm_dbg['task_id']} state={fsm_dbg['state']}")
                for it in items:
                    print(f"[{it['status']}] {it['bug_id']} ({it['module']}): {it['symptom']}")
            return 0
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if getattr(args, "json_output", False):
        print(json.dumps(res, indent=2))
    else:
        print(f"[{res['status']}] debug:{res['bug_id']} module={res['module']}")
    return 0
