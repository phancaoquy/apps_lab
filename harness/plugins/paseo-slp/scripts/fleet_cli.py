"""CLI for Stage 3 multi-project fleet planning, execution, retry, and sync."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from harness.core.plugin_loader import load_module_from_path

_siblings = load_module_from_path(
    Path(__file__).resolve().parent / "_siblings.py",
    mod_name="_siblings",
    contain_within=Path(__file__).resolve().parent,
    cache=True,
)
_fleet, _fleet_sync = _siblings.load_siblings("fleet", "fleet_sync")
FleetRequest = _fleet.FleetRequest
FleetTarget = _fleet.FleetTarget
plan_fleet = _fleet.plan_fleet
retry_fleet = _fleet.retry_fleet
run_fleet = _fleet.run_fleet
SyncApplyOptions = _fleet_sync.SyncApplyOptions
SyncTarget = _fleet_sync.SyncTarget
apply_fleet_sync = _fleet_sync.apply_fleet_sync
preview_fleet_sync = _fleet_sync.preview_fleet_sync

from harness.projects import default_registry_path


def _parse_projects(raw: str | None) -> tuple[str, ...] | None:
    if raw is None or not raw.strip():
        return None
    parts = tuple(item.strip() for item in raw.split(",") if item.strip())
    return parts or None


def _resolve_registry(root: Path, raw: Path | None) -> Path:
    return raw.resolve() if raw is not None else default_registry_path(root)


def _add_common_selection(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--registry", type=Path, default=None)
    parser.add_argument("--projects", default=None, help="Comma-separated registered project names")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="odoo-harness slp-fleet")
    sub = parser.add_subparsers(dest="action", required=True)

    plan_p = sub.add_parser("plan")
    _add_common_selection(plan_p)
    plan_p.add_argument("--command", dest="fleet_command", choices=("premerge", "verify"), default="premerge")
    plan_p.add_argument("--module", default=None)
    plan_p.add_argument("--fail-fast", action="store_true")

    run_p = sub.add_parser("run")
    _add_common_selection(run_p)
    run_p.add_argument("--run-id", required=True)
    run_p.add_argument("--command", dest="fleet_command", choices=("premerge", "verify"), default="premerge")
    run_p.add_argument("--module", default=None)
    run_p.add_argument("--fail-fast", action="store_true")

    retry_p = sub.add_parser("retry")
    _add_common_selection(retry_p)
    retry_p.add_argument("--run-id", required=True)

    prev_p = sub.add_parser("preview")
    _add_common_selection(prev_p)
    prev_p.add_argument("--write-receipt", type=Path, default=None)

    sync_p = sub.add_parser("sync")
    _add_common_selection(sync_p)
    mode_grp = sync_p.add_mutually_exclusive_group(required=True)
    mode_grp.add_argument("--preview", action="store_true")
    mode_grp.add_argument("--apply", action="store_true")
    sync_p.add_argument("--write-receipt", type=Path, default=None)
    sync_p.add_argument("--preview-receipt", type=Path, default=None)
    sync_p.add_argument("--by", dest="approved_by", default=None)
    return parser


def _dispatch(args: argparse.Namespace) -> dict:
    root = args.repo_root.resolve()
    registry = _resolve_registry(root, args.registry)
    projects = _parse_projects(args.projects)
    fleet_target = FleetTarget(root, registry)
    sync_target = SyncTarget(root, registry)
    sync_opts = SyncApplyOptions(projects=projects)
    if args.action == "plan":
        req = FleetRequest(args.fleet_command, args.module, projects, args.fail_fast)
        return plan_fleet(root, registry, req)
    if args.action == "run":
        req = FleetRequest(args.fleet_command, args.module, projects, args.fail_fast)
        return run_fleet(fleet_target, req, args.run_id)
    if args.action == "retry":
        return retry_fleet(fleet_target, args.run_id, projects=projects)
    if args.action == "preview" or (args.action == "sync" and args.preview):
        return preview_fleet_sync(sync_target, options=sync_opts, write_receipt=args.write_receipt)
    if not args.preview_receipt or not args.approved_by:
        raise ValueError("--preview-receipt and --by are required for slp-fleet sync --apply")
    return apply_fleet_sync(
        sync_target,
        args.preview_receipt,
        args.approved_by,
        options=sync_opts,
    )


def main(argv: list[str] | None = None) -> int:
    """Plan, execute, retry, preview, or human-apply Stage 3 fleet operations."""
    args = _build_parser().parse_args(argv)
    try:
        output = _dispatch(args)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "BLOCKED", "message": str(exc)}, sort_keys=True))
        return 2
    print(json.dumps(output, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
