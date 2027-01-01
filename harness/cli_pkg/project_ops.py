"""Premerge, installer, version-detection, standards-sync, and project registry commands."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from harness.cli_pkg._compat import cli_mod
from harness.cli_pkg.common import _safe_print


def _add_standards_and_project_parsers(sub: argparse._SubParsersAction) -> None:
    """Register `detect-version`, `sync-standards`, and `project` subcommands."""
    p_det = sub.add_parser("detect-version", help="Auto-detect target project Odoo/OWL version")
    p_det.add_argument("--target", default=None, help="Target repo path (defaults to workspace root)")
    p_det.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_det.set_defaults(func=_cmd_detect_version)

    p_sync = sub.add_parser(
        "sync-standards",
        help="Crawl Odoo/OCA reference docs & sync versioned deterministic standards profile",
    )
    p_sync.add_argument("--version", default="auto", help="Odoo version (e.g. 19.0, 20.0) or 'auto'")
    p_sync.add_argument("--offline", action="store_true", help="Skip HTTP crawl and probe local 01_base only")
    p_sync.add_argument("--no-crawl", action="store_true", help="Skip doc crawl")
    p_sync.add_argument("--apply", action="store_true", help="Apply detected profile/config updates to disk")
    p_sync.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_sync.set_defaults(func=_cmd_sync_standards)

    p_proj = sub.add_parser("project", help="Manage multiple Odoo consumer repos from central harness")
    proj_sub = p_proj.add_subparsers(dest="project_action", required=True)

    p_reg = proj_sub.add_parser("register", help="Register an external Odoo project")
    p_reg.add_argument("name", help="Short unique project alias")
    p_reg.add_argument("path", help="Path to consumer Odoo project repository")
    p_reg.add_argument("--version", default="auto", help="Odoo version override or 'auto'")
    p_reg.add_argument("--edition", default="auto", choices=["auto", "community", "enterprise"])
    p_reg.add_argument("--registry", default=None, help="Custom projects.yaml path")
    p_reg.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_reg.set_defaults(func=_cmd_project_register)

    p_rm = proj_sub.add_parser("remove", help="Remove a project from the central registry")
    p_rm.add_argument("name", help="Project alias")
    p_rm.add_argument("--registry", default=None, help="Custom projects.yaml path")
    p_rm.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_rm.set_defaults(func=_cmd_project_remove)

    p_ls = proj_sub.add_parser("list", help="List registered projects, versions, and sync state")
    p_ls.add_argument("--registry", default=None, help="Custom projects.yaml path")
    p_ls.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_ls.set_defaults(func=_cmd_project_list)

    p_psync = proj_sub.add_parser("sync", help="Install/update harness payload across registered projects")
    p_psync.add_argument("name", nargs="?", default=None, help="Single project alias to sync")
    p_psync.add_argument("--all", action="store_true", help="Sync all registered projects")
    p_psync.add_argument("--mode", choices=["merge", "force"], default="merge")
    p_psync.add_argument("--dry-run", action="store_true")
    p_psync.add_argument("--registry", default=None, help="Custom projects.yaml path")
    p_psync.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_psync.set_defaults(func=_cmd_project_sync)


def _cmd_premerge(args: argparse.Namespace) -> int:
    """Run unified Stage 1 pre-merge gate matching .github/workflows/ci-stage1.yml."""
    c = cli_mod()
    root = c.get_repo_root()
    py_exe = c.find_venv_bin("python", root)
    harness_exe = c.find_venv_bin("odoo-harness", root)
    steps: list[tuple[str, list[str]]] = []
    if not getattr(args, "skip_tests", False) and (root / "tests_harness").is_dir():
        steps.append(("pytest", [py_exe, "-m", "pytest", "tests_harness/", "-v"]))
    if (root / "tests_harness").is_dir() and not getattr(args, "skip_lint", False):
        steps.append(("harness-hygiene", [py_exe, "-m", "harness.checks.harness_hygiene"]))
    steps.extend(
        [
            ("doctor", [harness_exe, "doctor"]),
            ("check-state", [harness_exe, "check-state"]),
            ("check-memory", [harness_exe, "check-memory"]),
        ]
    )
    if (root / "docs/05_workflows/agentic_arch/03_orchestrator_fsm.mmd").is_file():
        verifier = "all" if c.shutil.which("cedar") and c.shutil.which("java") else "z3_smt"
        steps.extend(
            [
                (
                    "validate-contract",
                    [harness_exe, "validate-contract", "--config", "--json"],
                ),
                (
                    "verify-arch" if verifier == "all" else "verify-arch-z3",
                    [
                        harness_exe, "verify-arch", "--verifier", verifier,
                        "--format", "json",
                    ],
                ),
            ]
        )
    steps.append(("guard-freeze", [harness_exe, "guard-freeze"]))
    if not getattr(args, "skip_lint", False):
        steps.append(("lint", [harness_exe, "lint"]))
    pr_base = getattr(args, "pr_base", None)
    if pr_base:
        steps.append(("check-loc-pr", [harness_exe, "check-loc", "--mode", "pr", "--base", pr_base, "--json"]))

    results: list[dict[str, object]] = []
    all_ok = True
    sub_env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    for name, cmd in steps:
        proc = c.subprocess.run(
            cmd,
            cwd=str(root),
            env=sub_env,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        passed = proc.returncode == 0
        if not passed:
            all_ok = False
        results.append({"step": name, "passed": passed, "returncode": proc.returncode, "output": (proc.stdout + proc.stderr).strip()})
        if not getattr(args, "json_output", False):
            tag = "PASS" if passed else "FAIL"
            print(f"[{tag}] premerge:{name}")
            if not passed and results[-1]["output"]:
                _safe_print(str(results[-1]["output"]))

    if getattr(args, "json_output", False):
        print(json.dumps({"passed": all_ok, "steps": results}, indent=2))
    return 0 if all_ok else 1


def _cmd_install(args: argparse.Namespace, *, is_update: bool = False) -> int:
    """Install or update managed Harness core into a consumer Odoo repository."""
    from harness.installer import InstallOptions, install_or_update

    root = cli_mod().get_repo_root()
    plugins_raw = getattr(args, "plugins", None)
    plugins_opt = tuple(p.strip() for p in plugins_raw.split(",") if p.strip()) if plugins_raw else None
    report = install_or_update(
        root,
        Path(args.target_dir),
        opts=InstallOptions(
            mode=args.mode,
            dry_run=bool(args.dry_run),
            is_update=is_update,
            odoo_version=getattr(args, "version", "auto"),
            plugins=plugins_opt,
            sync_slp_graph=bool(getattr(args, "sync_slp_graph", False)),
            gemini_plugins_dir=getattr(args, "gemini_plugins_dir", None),
            skip_slp_npm=bool(getattr(args, "skip_slp_npm", False)),
        ),
    )
    if getattr(args, "json_output", False):
        print(json.dumps(report.to_dict(), indent=2))
    else:
        tag = "DRY-RUN" if report.dry_run else ("OK" if report.ok else "CONFLICT")
        print(
            f"[{tag}] mode={report.mode} version={report.detected_version} "
            f"target={report.target_root} added={len(report.added)} "
            f"updated={len(report.updated)} unchanged={len(report.unchanged)} "
            f"conflicts={len(report.conflicts)}"
        )
        for c in report.conflicts:
            print(f"  [CONFLICT] {c} (incoming staged under .harness-core/incoming/{c})")
        if report.slp_graph_sync is not None:
            slp = report.slp_graph_sync
            s_tag = "DRY-RUN" if report.dry_run else ("OK" if slp.get("ok") else "ERROR")
            print(
                f"[SLP-GRAPH:{s_tag}] target={slp.get('target_dir')} "
                f"added={len(slp.get('added') or [])} "
                f"updated={len(slp.get('updated') or [])} "
                f"unchanged={len(slp.get('unchanged') or [])} "
                f"removed={len(slp.get('removed') or [])} "
                f"npm={slp.get('npm_action')}"
            )
            if slp.get("error"):
                print(f"  [ERROR] {slp['error']}", file=sys.stderr)
    return 0 if report.ok else 1


def _cmd_detect_version(args: argparse.Namespace) -> int:
    """Detect Odoo/OWL/test runner version for the workspace or --target directory."""
    from harness.standards import detect_project_odoo_version

    target = Path(args.target).resolve() if getattr(args, "target", None) else cli_mod().get_repo_root()
    det = detect_project_odoo_version(target)
    if getattr(args, "json_output", False):
        print(json.dumps(det.to_dict(), indent=2))
    else:
        print(
            f"version={det.version} source={det.source} edition={det.edition} "
            f"owl={det.owl_version or 'n/a'} js_test={det.unit_test_framework or 'n/a'}"
        )
    return 0


def _cmd_sync_standards(args: argparse.Namespace) -> int:
    """Crawl Odoo + OCA references and synchronize deterministic standards profile."""
    from harness.standards import SyncOptions, sync_standards

    root = cli_mod().get_repo_root()
    rep = sync_standards(
        root,
        options=SyncOptions(
            version=getattr(args, "version", "auto"),
            offline=bool(getattr(args, "offline", False)),
            crawl=not bool(getattr(args, "no_crawl", False)),
            apply=bool(getattr(args, "apply", False)),
        ),
    )
    if getattr(args, "json_output", False):
        print(json.dumps(rep.to_dict(), indent=2))
    else:
        mode = "APPLIED" if rep.applied else "CHECK"
        print(
            f"[{mode}] version={rep.version} profile={rep.profile_path} "
            f"crawled={rep.crawl.fetched} failed={len(rep.crawl.failed)} "
            f"diffs={len(rep.profile_diff)} drift={len(rep.config_drift)}"
        )
    return 0


def _registry_from_args(args: argparse.Namespace) -> tuple[Path, Path]:
    from harness.projects import default_registry_path

    root = cli_mod().get_repo_root()
    custom = getattr(args, "registry", None)
    reg_path = Path(custom).resolve() if custom else default_registry_path(root)
    return root, reg_path


def _cmd_project_register(args: argparse.Namespace) -> int:
    from harness.projects import ProjectEntry, register_project

    _, reg_path = _registry_from_args(args)
    entry = register_project(
        ProjectEntry(
            name=args.name,
            path=args.path,
            version=args.version,
            edition=args.edition,
        ),
        registry_path=reg_path,
    )
    if getattr(args, "json_output", False):
        print(json.dumps(entry.to_dict(), indent=2))
    else:
        print(f"[REGISTERED] {entry.name} -> {entry.path} (version={entry.version})")
    return 0


def _cmd_project_remove(args: argparse.Namespace) -> int:
    from harness.projects import unregister_project

    _, reg_path = _registry_from_args(args)
    removed = unregister_project(args.name, registry_path=reg_path)
    if getattr(args, "json_output", False):
        print(json.dumps({"name": args.name, "removed": removed}, indent=2))
    else:
        print(f"[{'REMOVED' if removed else 'MISSING'}] {args.name}")
    return 0 if removed else 1


def _cmd_project_list(args: argparse.Namespace) -> int:
    from harness.projects import list_projects

    root, reg_path = _registry_from_args(args)
    items = list_projects(root, registry_path=reg_path)
    if getattr(args, "json_output", False):
        print(json.dumps([i.to_dict() for i in items], indent=2))
        return 0
    if not items:
        print("No projects registered.")
        return 0
    for item in items:
        sync_tag = "IN_SYNC" if item.in_sync else "OUT_OF_SYNC"
        print(
            f"- {item.name}: ver={item.detected_version or '?'} "
            f"(cfg={item.configured_version}) [{sync_tag}] {item.path}"
        )
    return 0


def _cmd_project_sync(args: argparse.Namespace) -> int:
    from harness.installer import InstallOptions
    from harness.projects import sync_projects

    root, reg_path = _registry_from_args(args)
    if not getattr(args, "name", None) and not getattr(args, "all", False):
        print("Specify a project <name> or --all.", file=sys.stderr)
        return 1
    names = [args.name] if getattr(args, "name", None) else None
    results = sync_projects(
        root,
        names=names,
        opts=InstallOptions(
            mode=args.mode,
            dry_run=bool(args.dry_run),
            is_update=True,
        ),
        registry_path=reg_path,
    )
    if getattr(args, "json_output", False):
        print(json.dumps([r.to_dict() for r in results], indent=2))
    else:
        for res in results:
            tag = "OK" if res.ok else "FAIL"
            print(f"[{tag}] {res.name}: {res.error or res.path}")
    return 0 if all(r.ok for r in results) else 1
