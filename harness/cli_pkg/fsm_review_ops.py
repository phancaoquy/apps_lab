"""Validate-contract, review, FSM, decisions, and harness lifecycle CLI commands."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from harness.cli_pkg._compat import cli_mod
from harness.cli_pkg.common import _deny_agent_human_action


def _bridge_stage_validate(root: Path, stage: str, unit: str | None, task: dict | None) -> int:
    """Validate AADR-07-bridge (pre-deploy) or AADR-07 (post-deploy) lineage; fail closed."""
    from harness.core.fsm.merge_train import _release_errors
    from harness.core.fsm.store import resolve_harness_dir
    from harness.core.validate_contract import (
        validate_dual_sha_bridge,
        validate_post_deploy,
    )
    from harness.core.validate_contract.bridge_validator import BridgeInput

    if not unit or task is None or not task.get("merged_main_sha"):
        return 1
    contract_path = root / "docs" / "02_specs" / unit / "ac_contract.json"
    try:
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 1
    ws = contract.get("write_scope") if isinstance(contract, dict) else None
    unit_path = (ws.get("target_unit_path") if isinstance(ws, dict) else None) or (
        contract.get("target_unit_path") if isinstance(contract, dict) else None
    )
    if not unit_path:
        return 1
    bridge = BridgeInput(
        task_id=str(task["task_id"]),
        target_unit=unit,
        target_unit_path=str(unit_path).strip("/"),
        target_env=str(task.get("target_env") or "staging"),
        merged_main_sha=str(task["merged_main_sha"]),
        release_commit_sha=task.get("release_commit_sha"),
    )
    run_dir = resolve_harness_dir(root) / "runs" / bridge.task_id
    check = validate_dual_sha_bridge if stage == "AADR-07-bridge" else validate_post_deploy
    errors = check(root, run_dir, bridge, release_validator=lambda ctx: _release_errors(root, ctx))
    for error in errors:
        print(f"[FAIL] {stage}: {error}", file=sys.stderr)
    return 0 if not errors else 1


def _run_stage_validate(root: Path, stage: str, unit: str | None) -> int:
    from harness.core.fsm.store import StateStore
    from harness.core.plugin_loader import (
        load_enabled_plugins,
        load_entrypoint_callable,
        ordered_handlers,
    )

    task = StateStore.from_repo(root).find_task_for_unit(unit or "") if unit else None
    stage_root = (root / str(task["worktree_path"])).resolve() if task and task.get("worktree_path") else root
    task_id = str(task["task_id"]) if task else None

    if stage == "AADR-05":
        from harness.core.verify.runner import validate_aadr05_stage

        return validate_aadr05_stage(stage_root, unit or "")
    if stage == "AADR-06":
        from harness.core.review.decide import validate_aadr06

        return int(validate_aadr06(stage_root, task_id or "", unit or "").get("exit_code", 1)) if task_id else 1

    if stage in {"AADR-07-bridge", "AADR-07"}:
        return _bridge_stage_validate(root, stage, unit, task)

    event = {"AADR-02": "DesignValidate"}.get(stage, stage)
    plugins = load_enabled_plugins(stage_root)
    pmap = {p.plugin_id: p for p in plugins}
    handlers = list(ordered_handlers(plugins, event))
    if not handlers:
        return 1
    worst = 0
    for h in handlers:
        fn = load_entrypoint_callable(
            pmap[h.plugin_id],
            h.entrypoint,
            mod_name=f"vc_{h.plugin_id}",
        )
        res = fn(
            {
                "repo_root": str(stage_root),
                "unit": unit or "",
                "target_unit": unit or "",
                "active_task_id": task_id,
                "task_id": task_id,
            }
        )
        rc = int(res.get("exit_code", 0)) if isinstance(res, dict) else (1 if res else 0)
        if rc != 0:
            worst = rc
    return worst


def _cmd_validate_contract(args: argparse.Namespace) -> int:
    """Validate Draft 2020-12 contracts or aadr_pipeline_contracts.yaml parity."""
    from harness.core.validate_contract import (
        load_schema_registry,
        validate_artifact,
        validate_pipeline_config,
    )

    root = cli_mod().get_repo_root()
    if getattr(args, "stage", None):
        return _run_stage_validate(root, str(args.stage), getattr(args, "unit", None))
    if getattr(args, "config", False):
        errors = validate_pipeline_config(root)
    elif getattr(args, "schema", None) and getattr(args, "file", None):
        schemas = load_schema_registry(root)
        if args.schema not in schemas:
            errors = [f"Unknown schema id: {args.schema}"]
        else:
            data = json.loads(Path(args.file).read_text(encoding="utf-8"))
            errors = validate_artifact(schemas[args.schema], data)
    else:
        errors = [f"Loaded {len(load_schema_registry(root))} schemas; specify --config or --schema + --file"]
        if not getattr(args, "config", False):
            errors = [] if not getattr(args, "schema", None) else errors
    ok = not errors
    if getattr(args, "json_output", False):
        print(json.dumps({"valid": ok, "errors": errors}, indent=2, sort_keys=True))
    elif ok:
        print("[PASS] validate-contract")
    else:
        for err in errors:
            print(f"[ERROR] {err}", file=sys.stderr)
    return 0 if ok else 1


def _cmd_review(args: argparse.Namespace) -> int:
    """Render one-way REVIEW_REPORT.md or record HITL-4/5 review_decision.r<N>.json."""
    if args.review_action == "decide" and os.environ.get("ODOO_HARNESS_AGENT") == "1":
        return _deny_agent_human_action(args, "review decide")
    from harness.core.review.decide import ReviewDecisionInput, record_review_decision
    from harness.core.review.render import render_review_report

    root = cli_mod().get_repo_root()
    if args.review_action == "report":
        res = render_review_report(root, args.tid, args.unit)
    else:
        res = record_review_decision(
            root,
            ReviewDecisionInput(
                task_id=args.tid,
                target_unit=args.unit,
                decision=args.decision,
                release_approved=bool(args.release_approved),
                approved_target_version=args.target_version,
                decided_by=args.by or "human",
                manual_test_completed=not bool(args.no_manual_test),
                rejection_feedback=args.feedback,
                sign_key_path=Path(args.sign_key) if args.sign_key else None,
            ),
        )
    if getattr(args, "json_output", False):
        print(json.dumps(res, indent=2, default=str))
    else:
        print(f"[{res.get('status')}] review:{args.review_action} unit={args.unit}")
    return int(res.get("exit_code", 1))


def _add_review_parser(sub: argparse._SubParsersAction) -> None:
    """Register `odoo-harness review report|decide` CLI subcommands."""
    p_rev = sub.add_parser("review", help="AADR-06 one-way review report and HITL-4/5 decision")
    rsub = p_rev.add_subparsers(dest="review_action", required=True)
    p_rr = rsub.add_parser("report", help="Render one-way REVIEW_REPORT.md")
    p_rr.add_argument("unit", help="Target unit")
    p_rr.add_argument("--tid", required=True, help="Task ID")
    p_rr.add_argument("--json", dest="json_output", action="store_true")
    p_rr.set_defaults(func=_cmd_review)

    p_rd = rsub.add_parser("decide", help="Record signed HITL-4/5 review_decision.r<N>.json")
    p_rd.add_argument("unit", help="Target unit")
    p_rd.add_argument("--tid", required=True, help="Task ID")
    p_rd.add_argument("--decision", choices=["APPROVED", "REJECTED"], required=True)
    p_rd.add_argument("--release-approved", action="store_true")
    p_rd.add_argument("--target-version", default=None)
    p_rd.add_argument("--by", default=None)
    p_rd.add_argument("--feedback", default=None)
    p_rd.add_argument("--sign-key", default=None)
    p_rd.add_argument("--no-manual-test", action="store_true")
    p_rd.add_argument("--json", dest="json_output", action="store_true")
    p_rd.set_defaults(func=_cmd_review)


def _cmd_fsm(args: argparse.Namespace) -> int:
    """Thin Orchestrator FSM lifecycle CLI."""
    if os.environ.get("ODOO_HARNESS_AGENT") == "1" and (
        args.fsm_action == "unlock" or (args.fsm_action == "abort" and args.keep_main)
    ):
        return _deny_agent_human_action(args, f"fsm {args.fsm_action}")
    from harness.core.fsm.engine import FsmStartOpts, fsm_start, fsm_status
    from harness.core.fsm.recovery import UnlockOpts, fsm_abort, fsm_unlock

    root = cli_mod().get_repo_root()
    witness = None
    if args.fsm_action != "status":
        witness = _fsm_cli_checkpoint(root, args.task_id, start=args.fsm_action == "start")
    if args.fsm_action == "start":
        res = fsm_start(root, args.task_id, FsmStartOpts(target_unit=args.unit, target_env=args.target_env, deployed_baseline=args.deployed_baseline))
    elif args.fsm_action == "resume":
        from harness.core.fsm.resume import fsm_resume

        res = fsm_resume(root, args.task_id)
    elif args.fsm_action == "unlock":
        res = fsm_unlock(root, args.task_id, UnlockOpts(by_user=args.by, deployed_baseline=args.deployed_baseline))
    elif args.fsm_action == "abort":
        res = fsm_abort(root, args.task_id, keep_main=bool(args.keep_main), by_user=args.by)
    else:
        res = fsm_status(root, task_id=args.task_id)
        if getattr(args, "json_output", False):
            print(json.dumps(res, indent=2))
        return 0
    if witness is not None and (args.fsm_action != "start" or res.get("state") == "AADR01_WAIT_APPROVAL"):
        _save_fsm_cli_checkpoint(root, args.task_id, witness)
    if getattr(args, "json_output", False):
        print(json.dumps(res, indent=2))
    elif res.get("message"):
        print(res["message"])
    return int(res.get("exit_code", 1))


def _fsm_cli_checkpoint(root: Path, task_id: str, *, start: bool) -> tuple[Path, str] | None:
    from harness.checks.memory_lock import (
        _m2_arch_inputs,
        canonical_sha256,
        m2_trace_checkpoint,
    )
    from harness.core.fsm.store import StateStore
    from harness.core.plugin_loader import load_enabled_plugins

    try:
        path, checkpoint = m2_trace_checkpoint(root, task_id)
    except (OSError, ValueError):
        return None
    if not checkpoint and not start:
        return None
    fingerprint = canonical_sha256(_m2_arch_inputs(root, load_enabled_plugins(root)))
    store = StateStore.from_repo(root)
    count = len(store.list_transitions(task_id))
    if start and not checkpoint and count == 0 and store.get_task(task_id) is None:
        return path, fingerprint
    if not start and checkpoint == {
        "task_id": task_id,
        "arch_inputs_sha256": fingerprint,
        "transition_count": count,
    }:
        return path, fingerprint
    return None


def _save_fsm_cli_checkpoint(root: Path, task_id: str, witness: tuple[Path, str]) -> None:
    from harness.checks.memory_lock import _m2_arch_inputs, canonical_sha256
    from harness.core.fsm.store import StateStore
    from harness.core.plugin_loader import load_enabled_plugins

    path, fingerprint = witness
    if canonical_sha256(_m2_arch_inputs(root, load_enabled_plugins(root))) != fingerprint:
        return
    count = len(StateStore.from_repo(root).list_transitions(task_id))
    path.write_text(
        json.dumps({"task_id": task_id, "arch_inputs_sha256": fingerprint, "transition_count": count}) + "\n",
        encoding="utf-8",
    )


def _add_fsm_parser(sub: argparse._SubParsersAction) -> None:
    """Register `odoo-harness fsm start|status|unlock|abort` subcommands."""
    p_fsm = sub.add_parser("fsm", help="Thin Orchestrator FSM state machine")
    fsub = p_fsm.add_subparsers(dest="fsm_action", required=True)
    p_fs = fsub.add_parser("start", help="Start a tracked unit execution")
    p_fs.add_argument("task_id", help="Task ID")
    p_fs.add_argument("--unit", required=True, help="Target unit")
    p_fs.add_argument("--target-env", default="staging")
    p_fs.add_argument("--deployed-baseline", default=None)
    p_fs.add_argument("--json", dest="json_output", action="store_true")
    p_fs.set_defaults(func=_cmd_fsm)

    p_fr = fsub.add_parser("resume", help="Continue a tracked task from its persisted stage")
    p_fr.add_argument("task_id", help="Task ID")
    p_fr.add_argument("--json", dest="json_output", action="store_true")
    p_fr.set_defaults(func=_cmd_fsm)

    p_fu = fsub.add_parser("unlock", help="HITL-3 unlock CIRCUIT_OPEN via RESUME_ROUTER")
    p_fu.add_argument("task_id", help="Task ID")
    p_fu.add_argument("--by", required=True, help="Human actor")
    p_fu.add_argument("--deployed-baseline", default=None)
    p_fu.add_argument("--json", dest="json_output", action="store_true")
    p_fu.set_defaults(func=_cmd_fsm)

    p_fa = fsub.add_parser("abort", help="Abort task and reclaim locks")
    p_fa.add_argument("task_id", help="Task ID")
    p_fa.add_argument("--keep-main", action="store_true")
    p_fa.add_argument("--by", default=None)
    p_fa.add_argument("--json", dest="json_output", action="store_true")
    p_fa.set_defaults(func=_cmd_fsm)

    p_fst = fsub.add_parser("status", help="Inspect FSM state")
    p_fst.add_argument("--tid", dest="task_id", default=None)
    p_fst.add_argument("--json", dest="json_output", action="store_true")
    p_fst.set_defaults(func=_cmd_fsm)


def _add_validate_contract_parser(sub: argparse._SubParsersAction) -> None:
    """Register `odoo-harness validate-contract` CLI subcommand."""
    p_vc = sub.add_parser("validate-contract", help="Validate AADR schemas and pipeline config")
    p_vc.add_argument("--config", action="store_true", help="Validate aadr_pipeline_contracts.yaml")
    p_vc.add_argument("--schema", default=None, help="Schema id in registry")
    p_vc.add_argument("--file", default=None, help="JSON file to validate")
    p_vc.add_argument("--stage", default=None, help="Validate stage hook (e.g. AADR-02)")
    p_vc.add_argument("--unit", default=None, help="Target unit for --stage validation")
    p_vc.add_argument("--json", dest="json_output", action="store_true")
    p_vc.set_defaults(func=_cmd_validate_contract)


def _cmd_decisions(args: argparse.Namespace) -> int:
    """Manage per-unit docs/02_specs/<unit>/decisions.jsonl waivers."""
    from harness.checks.memory_lock import resolve_github_actor
    from harness.core.decisions_store import (
        DecisionInput,
        DeprecationSpec,
        append_decision,
        deprecate_decision,
        read_decisions,
    )

    root = cli_mod().get_repo_root()
    action = args.decisions_action
    try:
        if action == "read":
            out: object = read_decisions(root, args.target_unit, task_id=args.tid, include_deprecated=bool(args.all))
        elif action == "append":
            actor = args.by or resolve_github_actor(None, root)
            entry = DecisionInput(args.waiver_kind, args.reason, actor, args.file, args.target)
            out = append_decision(root, args.target_unit, entry, task_id=args.tid)
        else:
            actor = args.by or resolve_github_actor(None, root)
            out = deprecate_decision(root, args.target_unit, DeprecationSpec(args.decision_id, actor, args.tid))
    except (KeyError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    indent = 2 if getattr(args, "json_output", False) else None
    print(json.dumps(out, indent=indent, sort_keys=True))
    return 0


def _add_decisions_parser(sub: argparse._SubParsersAction) -> None:
    """Register `odoo-harness decisions read|append|deprecate <target_unit>` CLI subcommands."""
    p_dec = sub.add_parser("decisions", help="Manage per-unit decisions.jsonl waivers")
    dec_sub = p_dec.add_subparsers(dest="decisions_action", required=True)

    p_r = dec_sub.add_parser("read", help="Read per-unit decision/waiver records")
    p_r.add_argument("target_unit", help="Target unit technical name")
    p_r.add_argument("--tid", default=None, help="Active FSM task ID")
    p_r.add_argument("--all", action="store_true", help="Include deprecated records")
    p_r.add_argument("--json", dest="json_output", action="store_true")
    p_r.set_defaults(func=_cmd_decisions)

    p_a = dec_sub.add_parser("append", help="Append an active DEC-YYYY-NNN waiver")
    p_a.add_argument("target_unit", help="Target unit technical name")
    p_a.add_argument("--waiver-kind", required=True, help="Kebab-case waiver token")
    p_a.add_argument("--reason", required=True, help="Human justification")
    p_a.add_argument("--by", default=None, help="Approving actor handle")
    p_a.add_argument("--file", default=None, help="Unit-relative scope_file")
    p_a.add_argument("--target", default=None, help="Optional scope_target (e.g. dep addon)")
    p_a.add_argument("--tid", default=None, help="Active FSM task ID")
    p_a.add_argument("--json", dest="json_output", action="store_true")
    p_a.set_defaults(func=_cmd_decisions)

    p_d = dec_sub.add_parser("deprecate", help="Deprecate an existing DEC-YYYY-NNN waiver")
    p_d.add_argument("target_unit", help="Target unit technical name")
    p_d.add_argument("--id", dest="decision_id", required=True, help="DEC-YYYY-NNN identifier")
    p_d.add_argument("--by", default=None, help="Approving actor handle")
    p_d.add_argument("--tid", default=None, help="Active FSM task ID")
    p_d.add_argument("--json", dest="json_output", action="store_true")
    p_d.set_defaults(func=_cmd_decisions)


def _cmd_harness_lifecycle(args: argparse.Namespace) -> int:
    """Human-only harness seal/unseal lifecycle command (`harness unlock` / `harness status`)."""
    action = getattr(args, "harness_action", "status")
    if action == "unlock" and os.environ.get("ODOO_HARNESS_AGENT") == "1":
        return _deny_agent_human_action(args, "harness unlock")
    from harness.checks.memory_lock import is_harness_unsealed, unseal_harness

    root = cli_mod().get_repo_root()
    if action == "unlock":
        rec = unseal_harness(
            root,
            approved_by=getattr(args, "by", None),
            reason=getattr(args, "reason", None),
        )
        out = {"status": rec["status"], "version": rec["version"], "approved_by": rec["approved_by"], "note": rec["note"]}
    else:
        unsealed = is_harness_unsealed(root)
        lock_exists = (root / "HARNESS_LOCK.sha256").is_file()
        out = {"status": "UNSEALED" if unsealed else ("SEALED" if lock_exists else "UNLOCKED"), "lock_file": lock_exists}
    if getattr(args, "json_output", False):
        print(json.dumps(out, indent=2, sort_keys=True))
    else:
        print(f"[HARNESS] {out}")
    return 0


def _add_harness_lifecycle_parser(sub: argparse._SubParsersAction) -> None:
    """Register `harness unlock` and `harness status` subcommands."""
    p_h = sub.add_parser("harness", help="Manage sealed vs UNSEALED harness build lifecycle")
    h_sub = p_h.add_subparsers(dest="harness_action", required=True)

    p_un = h_sub.add_parser("unlock", help="Human-only: enter UNSEALED harness build mode")
    p_un.add_argument("--reason", default="Harness build window", help="Audit note for approvals ledger")
    p_un.add_argument("--by", default=None, help="GitHub actor handle")
    p_un.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_un.set_defaults(func=_cmd_harness_lifecycle)

    p_st = h_sub.add_parser("status", help="Show current harness SEALED vs UNSEALED status")
    p_st.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_st.set_defaults(func=_cmd_harness_lifecycle)
