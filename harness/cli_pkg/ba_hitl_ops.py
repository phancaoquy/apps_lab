"""BA, spec, AC, classify, memory, approval, freeze, state, feature, task, ADR, and log commands."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from harness.cli_pkg._compat import cli_mod
from harness.cli_pkg.common import _deny_agent_human_action
from harness.runner import resolve_module_dir


def _format_aadr01_violation(violation: dict[str, object]) -> str:
    return (
        f"{violation.get('path')}:{violation.get('line', 1)}: "
        f"[ERROR:{violation.get('rule_id')}] {violation.get('message')}"
    )


def _collect_aadr01_plugin_violations(
    root: Path,
    module_name: str,
    *,
    require_lock: bool = True,
    task_id: str | None = None,
) -> tuple[list[dict[str, object]], int] | None:
    from harness.core.fsm.store import StateStore
    from harness.core.plugin_loader import (
        load_enabled_plugins,
        load_entrypoint_callable,
        ordered_handlers,
    )

    store = StateStore.from_repo(root)
    task = store.get_task(task_id) if task_id else store.find_task_for_unit(module_name)
    effective_root = (
        (root / str(task["worktree_path"])).resolve()
        if task and task.get("worktree_path")
        else root
    )
    active_task_id = str(task["task_id"]) if task else None
    ac_path = effective_root / "docs" / "02_specs" / module_name / "ac_contract.json"
    if not ac_path.is_file():
        return None

    plugins = load_enabled_plugins(effective_root)
    pmap = {p.plugin_id: p for p in plugins}
    handlers = ordered_handlers(plugins, "AADR-01")
    if not handlers:
        return None
    all_viols: list[dict[str, object]] = []
    worst_rc = 0
    for h in handlers:
        fn = load_entrypoint_callable(
            pmap[h.plugin_id],
            h.entrypoint,
            mod_name=f"aadr01_{h.plugin_id}",
        )
        res = fn(
            {
                "repo_root": str(effective_root),
                "unit": module_name,
                "target_unit": module_name,
                "active_task_id": active_task_id,
                "task_id": active_task_id,
                "require_lock": require_lock,
            }
        )
        all_viols.extend(res.get("violations") or [])
        rc = int(res.get("exit_code", 0))
        if rc != 0:
            worst_rc = rc if worst_rc == 0 else min(worst_rc, rc)
    return all_viols, worst_rc


def _run_aadr01_plugin_check(root: Path, args: argparse.Namespace, *, task_id: str | None = None) -> int | None:
    collected = _collect_aadr01_plugin_violations(
        root,
        args.module_name,
        require_lock=not args.no_lock,
        task_id=task_id,
    )
    if collected is None:
        return None
    all_viols, worst_rc = collected
    ok = worst_rc == 0 and not all_viols
    payload = {"module": args.module_name, "passed": ok, "violations": all_viols}
    if getattr(args, "json_output", False):
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        for v in all_viols:
            print(_format_aadr01_violation(v))
        if ok:
            print(f"[PASS] aadr01-ba-gate for {args.module_name!r}")
    return 0 if ok else (worst_rc or 1)


def _cmd_check_ba(args: argparse.Namespace) -> int:
    """Validate docs/02_specs/<module_name>/ BA artifacts and approval_lock."""
    from harness.checks.ba_diagram_gate import check_ba_gate

    root = cli_mod().get_repo_root()
    if (plugin_rc := _run_aadr01_plugin_check(root, args, task_id=getattr(args, "tid", None))) is not None:
        return plugin_rc
    from harness.core.fsm.store import StateStore

    task = StateStore.from_repo(root).get_task(args.tid) if getattr(args, "tid", None) else StateStore.from_repo(root).find_task_for_unit(args.module_name)
    check_root = (root / str(task["worktree_path"])).resolve() if task and task.get("worktree_path") else root
    violations = check_ba_gate(
        args.module_name,
        check_root,
        require_lock=not args.no_lock,
        kind=getattr(args, "kind", None),
    )
    ok = not any(v.severity == "ERROR" for v in violations)
    if getattr(args, "json_output", False):
        print(json.dumps({"passed": ok, "module": args.module_name, "violations": [v.to_dict() for v in violations]}, indent=2))
        return 0 if ok else 1
    for item in violations:
        print(item.format_line())
    if not ok:
        return 1
    print(f"[PASS] ba-diagram-gate for {args.module_name!r}")
    return 0


def _cmd_check_ac(args: argparse.Namespace) -> int:
    """Lint docs/02_specs/<unit>/<unit>.md Acceptance Criteria quality and coverage."""
    from harness.checks.ac_lint import check_ac_quality

    root = cli_mod().get_repo_root()
    report = check_ac_quality(args.module_name, root)
    ok = report.clarity == "CLEAR"
    if getattr(args, "json_output", False):
        print(json.dumps(report.to_dict(), indent=2))
        return 0 if ok else 1
    for item in report.violations:
        print(item.format_line())
    if not ok:
        print(f"[FAIL] ac-lint {report.module}: clarity={report.clarity} (ac_count={report.ac_count})")
        return 1
    print(f"[PASS] ac-lint {report.module}: clarity={report.clarity} (ac_count={report.ac_count})")
    return 0


def _cmd_classify(args: argparse.Namespace) -> int:
    """Classify module or git diff into HITL tier (T0-T3) using Risk x AC Clarity."""
    from harness.checks.risk_classifier import classify_change

    root = cli_mod().get_repo_root()
    result = classify_change(
        root,
        module=getattr(args, "module_name", None),
        base_ref=getattr(args, "base", None),
        kind=getattr(args, "kind", None),
    )
    if getattr(args, "json_output", False):
        print(json.dumps(result.to_dict(), indent=2))
        return 0

    print(
        f"Tier={result.tier} | kind={result.work_kind} | clarity={result.ac_clarity} | "
        f"risk={result.risk_level} | arch_design={result.needs_arch_design} | "
        f"evidence={result.evidence_mode} | merge_allowed={result.merge_allowed}"
    )
    print(f"Required HITL : {', '.join(result.required_hitl) or 'none'}")
    if result.core_touches:
        print(f"Core touches  : {', '.join(result.core_touches)}")
    if result.risk_signals:
        print(f"Risk signals  : {', '.join(result.risk_signals)}")
    return 0


def _cmd_check_memory(args: argparse.Namespace) -> int:
    """Validate approval ledger, hash chains, immutability, and deduplication."""
    from harness.checks.memory_lock import check_memory_integrity

    root = cli_mod().get_repo_root()
    violations = check_memory_integrity(root)
    ok = not any(v.severity == "ERROR" for v in violations)
    if getattr(args, "json_output", False):
        print(json.dumps({"passed": ok, "violations": [v.to_dict() for v in violations]}, indent=2))
        return 0 if ok else 1
    for item in violations:
        print(item.format_line())
    if not ok:
        return 1
    print("[PASS] memory-integrity (approvals ledger, immutability, dedup)")
    return 0


def _try_plugin_approve(root: Path, args: argparse.Namespace) -> int | None:
    from harness.core.plugin_loader import invoke_entrypoint, load_enabled_plugins

    for plugin in load_enabled_plugins(root):
        for target in plugin.manifest.get("approve_targets", []):  # type: ignore[attr-defined]
            if str(target["target"]) != args.artifact_type:  # type: ignore[index]
                continue
            if not args.target_id or not getattr(args, "by", None):
                print("Error: plugin approve requires <target_id> and --by", file=sys.stderr)
                return 1
            argv = [str(args.target_id), "--by", str(args.by)]
            if getattr(args, "tid", None):
                argv.extend(["--tid", str(args.tid)])
            if getattr(args, "json_output", False):
                argv.append("--json")
            return invoke_entrypoint(plugin, str(target["entrypoint"]), argv)  # type: ignore[index]
    return None


def _cmd_approve(args: argparse.Namespace) -> int:
    """Record human approval, write lock files, and append hash-chained ledger entry."""
    if os.environ.get("ODOO_HARNESS_AGENT") == "1":
        return _deny_agent_human_action(args, "approve")
    from harness.checks.memory_lock import approve_artifact

    c = cli_mod()
    root = c.get_repo_root()
    if (plugin_rc := c._try_plugin_approve(root, args)) is not None:
        return plugin_rc
    try:
        rec = approve_artifact(
            root,
            args.artifact_type,
            args.target_id,
            approved_by=getattr(args, "by", None),
            kind=getattr(args, "kind", None),
            note=getattr(args, "note", None),
            force=bool(getattr(args, "force", False)),
            task_id=getattr(args, "tid", None),
            m2_evidence_path=Path(args.m2_evidence) if getattr(args, "m2_evidence", None) else None,
            m3_evidence_path=Path(args.m3_evidence) if getattr(args, "m3_evidence", None) else None,
        )
    except ValueError as exc:
        if getattr(args, "json_output", False):
            print(json.dumps({"approved": False, "error": str(exc)}, indent=2))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1

    if getattr(args, "json_output", False):
        print(json.dumps({"approved": True, "record": rec}, indent=2))
    else:
        print(
            f"[APPROVED] {rec['artifact_type']}:{rec['artifact_id']} "
            f"v{rec['version']} by @{rec['approved_by']} ({rec['bundle_sha256'][:12]})"
        )
    return 0


def _cmd_guard_freeze(args: argparse.Namespace) -> int:
    """Verify frozen harness write-lock and HARNESS_LOCK.sha256 integrity."""
    from harness.checks.freeze_lock import (
        check_harness_write_lock,
        verify_harness_lock_file,
    )

    root = cli_mod().get_repo_root()
    violations = check_harness_write_lock(root)
    if args.strict_lock or (root / "HARNESS_LOCK.sha256").is_file():
        violations.extend(verify_harness_lock_file(root))
    ok = not any(v.severity == "ERROR" for v in violations)
    if getattr(args, "json_output", False):
        print(json.dumps({"passed": ok, "violations": [v.to_dict() for v in violations]}, indent=2))
        return 0 if ok else 1
    for item in violations:
        print(item.format_line())
    if not ok:
        return 1
    print("[PASS] harness-freeze-guard (write-lock clean)")
    return 0


def _cmd_check_spec(args: argparse.Namespace) -> int:
    """Validate specs/<module_name>.md schema and test AC traceability."""
    from harness.checks.spec_check import check_spec_for_addon

    root = cli_mod().get_repo_root()
    module_dir = resolve_module_dir(args.module_name, root)
    violations = check_spec_for_addon(args.module_name, module_dir, repo_root=root)
    for item in violations:
        print(item.format_line())
    if any(v.severity == "ERROR" for v in violations):
        return 1
    print(f"[PASS] spec-traceability for {args.module_name!r}")
    return 0


def _cmd_check_state(args: argparse.Namespace) -> int:
    """Validate docs/06_project state files and docs/03_adr/."""
    from harness.checks.state_check import check_project_state

    root = cli_mod().get_repo_root()
    violations = check_project_state(root)
    ok = not any(v.severity == "ERROR" for v in violations)
    if getattr(args, "json_output", False):
        print(json.dumps({"passed": ok, "violations": [v.to_dict() for v in violations]}, indent=2))
        return 0 if ok else 1
    for item in violations:
        print(item.format_line())
    if not ok:
        return 1
    print("[PASS] project-state (features, tasks, timeline, ADRs)")
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    """Print compact deterministic project state summary."""
    from harness.state import (
        build_status_summary,
        list_adrs,
        load_features,
        load_tasks,
        next_unblocked_tasks,
    )

    root = cli_mod().get_repo_root()
    if getattr(args, "json_output", False):
        in_prog, ready = next_unblocked_tasks(root)
        print(
            json.dumps(
                {
                    "features": load_features(root).get("features", []),
                    "tasks_total": len(load_tasks(root).get("tasks", [])),
                    "in_progress_tasks": in_prog,
                    "ready_tasks": ready,
                    "adrs": [p.name for p in list_adrs(root)],
                },
                indent=2,
            )
        )
        return 0
    print(build_status_summary(root))
    return 0


def _cmd_render_status(_args: argparse.Namespace) -> int:
    """Generate deterministic docs/06_project/CURRENT_STATUS.md and ROADMAP.md."""
    from harness.state import render_status_markdown

    cs_path, rm_path = render_status_markdown(cli_mod().get_repo_root())
    print(f"Rendered: {cs_path} and {rm_path}")
    return 0


def _cmd_feature(args: argparse.Namespace) -> int:
    """Manage docs/06_project/features.json entries."""
    from harness.state import load_features, register_feature

    root = cli_mod().get_repo_root()
    if args.feature_action == "add":
        rec = register_feature(
            root,
            module=args.module,
            tier=args.tier,
            summary=args.summary,
            spec=args.spec,
            status="planned",
        )
        print(f"Registered feature {rec['module']} (tier={rec['tier']}, status={rec['status']})")
        return 0
    if args.feature_action == "list":
        features = load_features(root).get("features", [])
        if not features:
            print("No features registered in docs/06_project/features.json.")
            return 0
        for f in features:
            print(
                f"{f['module']} [{f['tier']}] status={f['status']} "
                f"s1={f.get('stage1_passed')} s2={f.get('stage2_passed')}"
            )
        return 0
    return 1


def _cmd_task(args: argparse.Namespace) -> int:
    """Manage docs/06_project/tasks.json vertical-slice tasks."""
    from harness.state import (
        add_task,
        complete_task,
        load_tasks,
        next_unblocked_tasks,
        split_module_tasks,
        start_task,
    )

    root = cli_mod().get_repo_root()
    try:
        if args.task_action == "add":
            ac_ids = [a.strip() for a in args.ac.split(",") if a.strip()]
            blockers = [b.strip() for b in args.blocked_by.split(",") if b.strip()]
            rec = add_task(
                root,
                title=args.title,
                module=args.module,
                ac_ids=ac_ids,
                blocked_by=blockers,
                issue_ref=args.issue,
            )
            print(f"Added task {rec['id']}: {rec['title']}")
            return 0
        if args.task_action == "list":
            tasks = load_tasks(root).get("tasks", [])
            if args.status:
                tasks = [t for t in tasks if t.get("status") == args.status]
            if not tasks:
                print("No matching tasks.")
                return 0
            for t in tasks:
                blockers = ",".join(t.get("blocked_by", [])) or "-"
                print(
                    f"{t['id']} [{t['status']}] module={t.get('module') or '-'} "
                    f"blocked_by={blockers} :: {t['title']}"
                )
            return 0
        if args.task_action == "next":
            in_prog, ready = next_unblocked_tasks(root)
            if getattr(args, "json_output", False):
                payload = {"in_progress": in_prog, "ready": ready}
                print(json.dumps(payload, indent=2, sort_keys=True))
                return 0
            for t in in_prog:
                print(f"[IN_PROGRESS] {t['id']} ({t.get('module') or '-'}): {t['title']}")
            for t in ready:
                print(f"[READY]       {t['id']} ({t.get('module') or '-'}): {t['title']}")
            if not in_prog and not ready:
                print("No unblocked tasks available.")
            return 0
        if args.task_action == "start":
            rec = start_task(root, args.task_id)
            print(f"Started {rec['id']}: {rec['title']}")
            return 0
        if args.task_action == "done":
            rec = complete_task(
                root,
                args.task_id,
                require_verified=not args.no_require_verified,
            )
            print(f"Completed {rec['id']}: {rec['title']}")
            return 0
        if args.task_action == "split":
            created = split_module_tasks(
                root,
                args.module,
                with_owl=bool(getattr(args, "with_owl", False)),
                dry_run=bool(getattr(args, "dry_run", False)),
            )
            if getattr(args, "json_output", False):
                print(json.dumps({"module": args.module, "created": created}, indent=2))
            else:
                for rec in created:
                    scopes = ",".join(rec.get("scope_paths", []))
                    print(f"[{rec['id']}] {rec.get('slice_key')} scopes=[{scopes}] :: {rec['title']}")
                if not created:
                    print(f"All slices already exist for module {args.module!r}.")
            return 0
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 1


def _cmd_adr(args: argparse.Namespace) -> int:
    """Create or list Architecture Decision Records."""
    from harness.state import create_adr, list_adrs

    root = cli_mod().get_repo_root()
    if args.adr_action == "new":
        path = create_adr(root, title=args.title, status=args.status)
        print(f"Created ADR: {path}")
        return 0
    if args.adr_action == "list":
        adrs = list_adrs(root)
        if not adrs:
            print("No ADRs found under docs/03_adr/.")
            return 0
        for p in adrs:
            print(p.name)
        return 0
    return 1


def _cmd_log(args: argparse.Namespace) -> int:
    """Append a structured timeline event to docs/06_project/timeline.jsonl."""
    from harness.state import append_timeline

    root = cli_mod().get_repo_root()
    try:
        entry = append_timeline(
            root,
            event=args.event,
            summary=args.summary,
            module=args.module,
            task_id=args.task_id,
            next_step=args.next_step,
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Logged [{entry['event']}] {entry['summary']}")
    return 0
