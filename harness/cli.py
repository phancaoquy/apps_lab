"""CLI entry point for the deterministic Odoo 19.0 OCA harness."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from harness.checks.odoo19_structural import discover_addon_dirs
from harness.config import get_effective_edition, load_harness_config
from harness.runner import (
    GateResult,
    check_docker_daemon,
    find_node_bin,
    find_venv_bin,
    get_repo_root,
    resolve_module_dir,
    run_runtime_gate,
    run_static_gates,
    write_evidence,
)
from harness.scaffold import scaffold_module

CURATED_SKILLS = [
    "odoo",
    "odoo-19.0",
    "odoo-code-review",
    "odoo-code-tracer",
    "odoo-owl",
    "odoo-report-design",
    "odoo-test-writer",
    "odoo-web-security",
    "odoo-web-testing",
    "odoo-auto-develop",
]


def _tool_exists(resolved: str) -> bool:
    """Return True if resolved tool path exists on disk or on PATH."""
    return Path(resolved).is_file() or shutil.which(resolved) is not None


def _cmd_doctor(args: argparse.Namespace) -> int:
    """Inspect and report workspace toolchain, skills, and Docker readiness."""
    root = get_repo_root()
    cfg = load_harness_config(root)
    edition = get_effective_edition(root, cfg)
    checks: list[tuple[str, str, str]] = []

    checks.append(("python", "OK", sys.version.split()[0]))
    checks.append(("odoo edition", "OK", edition))

    for tool_name in ("ruff", "pylint", "oca-checks-odoo-module", "oca-checks-po", "pre-commit"):
        resolved = find_venv_bin(tool_name, root)
        exists = _tool_exists(resolved)
        checks.append((tool_name, "OK" if exists else "FAIL", resolved if exists else "missing"))

    for node_tool in ("prettier", "eslint"):
        resolved = find_node_bin(node_tool, root)
        exists = _tool_exists(resolved)
        checks.append((node_tool, "OK" if exists else "FAIL", resolved if exists else "missing"))

    index_file = root / "harness" / "data" / "odoo19_core_index.json.gz"
    index_ok = index_file.is_file()
    checks.append(
        (
            "odoo19 core index",
            "OK" if index_ok else "FAIL",
            str(index_file) if index_ok else "missing (run: uv run odoo-harness build-index)",
        )
    )

    release_file = root / "01_base" / "odoo" / "release.py"
    base_present = release_file.is_file()
    if base_present:
        checks.append(("01_base (Odoo 19)", "OK", "present"))
    elif index_ok:
        checks.append(("01_base (Odoo 19)", "INFO", "absent (using compressed odoo19 core index)"))
    else:
        checks.append(("01_base (Odoo 19)", "FAIL", "missing (and core index missing)"))

    skills_root = root / ".agents" / "skills"
    missing_skills = [s for s in CURATED_SKILLS if not (skills_root / s / "SKILL.md").is_file()]
    checks.append(
        (
            "odoo skills",
            "OK" if not missing_skills else "FAIL",
            "all 10 present" if not missing_skills else f"missing: {', '.join(missing_skills)}",
        )
    )

    hooks_file = root / ".agents" / "hooks.json"
    checks.append(
        (
            "antigravity hooks",
            "OK" if hooks_file.is_file() else "FAIL",
            "present" if hooks_file.is_file() else "missing",
        )
    )

    from harness.checks.state_check import check_project_state

    state_violations = [v for v in check_project_state(root) if v.severity == "ERROR"]
    checks.append(
        (
            "project state",
            "OK" if not state_violations else "FAIL",
            "valid (features/tasks/timeline/ADRs)"
            if not state_violations
            else f"{len(state_violations)} violation(s) (run: uv run odoo-harness check-state)",
        )
    )

    compose_file = root / "docker" / "docker-compose.yml"
    compose_prod_file = root / "docker" / "docker-compose.prod.yml"
    compose_ok = False
    compose_detail = "missing"
    if compose_file.is_file():
        proc = subprocess.run(
            ["docker", "compose", "-f", str(compose_file), "--profile", "test", "config", "--quiet"],
            cwd=str(root),
            capture_output=True,
            text=True,
        )
        compose_ok = proc.returncode == 0
        compose_detail = "valid" if compose_ok else (proc.stderr or "invalid").strip()
        if compose_ok and compose_prod_file.is_file():
            prod_env = os.environ.copy()
            prod_env.setdefault("POSTGRES_DB", "odoo")
            prod_env.setdefault("POSTGRES_USER", "odoo")
            prod_env.setdefault("POSTGRES_PASSWORD", "odoo")
            prod_env.setdefault("ODOO_ADMIN_PASSWD", "admin")
            prod_env.setdefault("ODOO_DBFILTER", "^odoo$")
            prod_env.setdefault("ODOO_WORKERS", "2")
            prod_env.setdefault("ODOO_CRON_THREADS", "1")
            prod_proc = subprocess.run(
                ["docker", "compose", "-f", str(compose_prod_file), "config", "--quiet"],
                cwd=str(root),
                env=prod_env,
                capture_output=True,
                text=True,
            )
            if prod_proc.returncode != 0:
                compose_ok = False
                compose_detail = f"prod invalid: {(prod_proc.stderr or '').strip()}"
            else:
                compose_detail = "valid (dev/test + prod)"
    checks.append(("docker compose cfg", "OK" if compose_ok else "FAIL", compose_detail))

    ent_compose = root / "docker" / "docker-compose.enterprise.yml"
    if ent_compose.is_file() and compose_file.is_file():
        ent_proc = subprocess.run(
            [
                "docker",
                "compose",
                "-f",
                str(compose_file),
                "-f",
                str(ent_compose),
                "--profile",
                "test",
                "config",
                "--quiet",
            ],
            cwd=str(root),
            capture_output=True,
            text=True,
        )
        checks.append(
            (
                "enterprise compose",
                "OK" if ent_proc.returncode == 0 else "FAIL",
                "valid overlay" if ent_proc.returncode == 0 else (ent_proc.stderr or "invalid").strip(),
            )
        )

    docker_ok, docker_msg = check_docker_daemon(root)
    checks.append(
        (
            "docker daemon",
            "OK" if docker_ok else "INFO",
            docker_msg
            if docker_ok
            else "stopped (optional locally; Stage 2 runs on CI/deploy server)",
        )
    )

    hard_fail = any(status == "FAIL" for _, status, _ in checks)
    if getattr(args, "json_output", False):
        print(
            json.dumps(
                {
                    "ok": not hard_fail,
                    "edition": edition,
                    "checks": [{"name": k, "status": s, "detail": d} for k, s, d in checks],
                },
                indent=2,
            )
        )
        return 1 if hard_fail else 0

    print("Odoo 19.0 Deterministic Harness Doctor")
    print("=" * 60)
    for label, status, detail in checks:
        print(f"  [{status:4s}] {label:<24s} {detail}")
    return 1 if hard_fail else 0


def _cmd_scaffold(args: argparse.Namespace) -> int:
    """Scaffold a new OCA 19.0 module under 02_modules/<tier>/<name> (requires BA gate)."""
    from harness.checks.ba_diagram_gate import check_ba_gate

    root = get_repo_root()
    ba_violations = check_ba_gate(args.name, root, require_lock=True)
    if any(v.severity == "ERROR" for v in ba_violations):
        for item in ba_violations:
            print(item.format_line(), file=sys.stderr)
        return 1

    if getattr(args, "dry_run", False):
        target_dir = root / "02_modules" / args.tier / args.name
        print(f"[DRY-RUN] BA gate passed; would scaffold OCA 19.0 module at: {target_dir}")
        return 0

    depends = tuple(d.strip() for d in args.depends.split(",") if d.strip())
    module_dir = scaffold_module(
        args.name,
        tier=args.tier,
        summary=args.summary,
        author=args.author,
        license_name=args.license,
        depends=depends,
        repo_root=root,
        register_state=True,
        with_owl=bool(getattr(args, "with_owl", False)),
    )
    print(f"Scaffolded OCA 19.0 module at: {module_dir}")
    return 0


def _print_gate_results(results: list[GateResult]) -> None:
    """Print gate execution summary and failure details."""
    for gate in results:
        status = "SKIP" if gate.skipped else ("PASS" if gate.passed else "FAIL")
        print(f"[{status:4s}] {gate.name} ({gate.duration_s:.2f}s)")
        if not gate.passed:
            if gate.stdout.strip():
                print(gate.stdout.strip())
            if gate.stderr.strip():
                print(gate.stderr.strip(), file=sys.stderr)


def _cmd_lint(args: argparse.Namespace) -> int:
    """Run Stage 1 static gates across specified paths or all custom addons."""
    targets = [Path(p) for p in args.paths]
    results = run_static_gates(targets, fix=args.fix, repo_root=get_repo_root())
    passed = all(g.passed for g in results)
    if getattr(args, "json_output", False):
        print(json.dumps({"passed": passed, "gates": [g.to_dict() for g in results]}, indent=2))
        return 0 if passed else 1
    _print_gate_results(results)
    return 0 if passed else 1


def _cmd_test(args: argparse.Namespace) -> int:
    """Run Stage 2 Docker Odoo 19 runtime tests for a module."""
    root = get_repo_root()
    if resolve_module_dir(args.module_name, root) is None:
        print(f"Module {args.module_name!r} not found under 02_modules/apps or 02_modules/custom.", file=sys.stderr)
        return 1
    results = run_runtime_gate(
        args.module_name,
        upgrade=not args.no_upgrade,
        keep_db=args.keep_db,
        repo_root=root,
    )
    _print_gate_results(results)
    if any((g.details or {}).get("env_error") for g in results):
        return 2
    return 0 if all(g.passed for g in results) else 1


def _verify_single_module(
    module_name: str,
    module_dir: Path,
    *,
    with_runtime: bool,
    root: Path,
) -> int:
    """Verify one addon module and persist its evidence bundle."""
    all_results = run_static_gates([module_dir], fix=False, repo_root=root)
    static_ok = all(g.passed for g in all_results)
    exit_code = 0

    if not static_ok:
        exit_code = 1
    elif with_runtime:
        runtime_results = run_runtime_gate(module_name, upgrade=True, repo_root=root)
        all_results.extend(runtime_results)
        if any((g.details or {}).get("env_error") for g in runtime_results):
            exit_code = 2
        elif not all(g.passed for g in runtime_results):
            exit_code = 1
    else:
        all_results.append(
            GateResult(
                name="odoo19-runtime-stage2",
                passed=True,
                skipped=True,
                duration_s=0.0,
                command=[],
                stdout=(
                    "Stage 2 runtime verification is deferred to CI / deploy server "
                    "(pass --with-runtime on CI/server)."
                ),
                details={"mode": "ci_or_deploy_server"},
            )
        )

    _print_gate_results(all_results)
    json_path, md_path = write_evidence(module_name, all_results, repo_root=root)
    print(f"Evidence written to: {md_path} ({json_path.name})")

    from harness.state import extract_spec_ac_ids, features_path, record_verification_result

    if features_path(root).is_file():
        try:
            rel_module = module_dir.resolve().relative_to((root / "02_modules").resolve())
            tier = rel_module.parts[0]
        except Exception:
            tier = module_dir.parent.name
        if tier in ("apps", "custom"):
            spec_file = root / "specs" / f"{module_name}.md"
            ac_ids = extract_spec_ac_ids(spec_file) if spec_file.is_file() else None
            try:
                rel_evidence = md_path.resolve().relative_to(root.resolve()).as_posix()
            except ValueError:
                rel_evidence = md_path.as_posix()
            stage2_passed = (exit_code == 0) if (with_runtime and static_ok) else None
            record_verification_result(
                root,
                module=module_name,
                tier=tier,
                stage1_passed=static_ok,
                stage2_passed=stage2_passed,
                evidence_path=rel_evidence,
                ac_ids=ac_ids,
            )

    return exit_code


def _cmd_verify(args: argparse.Namespace) -> int:
    """Run Stage 1 + Stage 2 verification and persist an evidence bundle."""
    root = get_repo_root()
    if args.all:
        addon_dirs = discover_addon_dirs([], repo_root=root)
        if not addon_dirs:
            print("No modules found under 02_modules/apps or 02_modules/custom.")
            return 0
        worst_rc = 0
        for addon_dir in addon_dirs:
            rc = _verify_single_module(
                addon_dir.name,
                addon_dir,
                with_runtime=args.with_runtime,
                root=root,
            )
            if rc != 0:
                worst_rc = rc if worst_rc == 0 else worst_rc
        return worst_rc

    if not args.module_name:
        print("Provide <module_name> or pass --all.", file=sys.stderr)
        return 1

    module_dir = resolve_module_dir(args.module_name, root)
    if module_dir is None:
        print(f"Module {args.module_name!r} not found under 02_modules/apps or 02_modules/custom.", file=sys.stderr)
        return 1
    return _verify_single_module(
        args.module_name,
        module_dir,
        with_runtime=args.with_runtime,
        root=root,
    )


def _cmd_build_index(_args: argparse.Namespace) -> int:
    """Build compressed Odoo 19.0 core reference index from 01_base/."""
    from harness.checks.odoo19_index import build_core_index

    root = get_repo_root()
    out_path, count = build_core_index(root)
    size_kb = out_path.stat().st_size / 1024
    print(f"Built Odoo 19 core index ({count} modules, {size_kb:.1f} KiB): {out_path}")
    return 0


def _cmd_check_ba(args: argparse.Namespace) -> int:
    """Validate specs/<module_name>/ 3 Mermaid diagrams and APPROVED.lock."""
    from harness.checks.ba_diagram_gate import check_ba_gate

    root = get_repo_root()
    violations = check_ba_gate(args.module_name, root, require_lock=not args.no_lock)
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


def _cmd_guard_freeze(args: argparse.Namespace) -> int:
    """Verify frozen harness write-lock and HARNESS_LOCK.sha256 integrity."""
    from harness.checks.freeze_lock import check_harness_write_lock, verify_harness_lock_file

    root = get_repo_root()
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

    root = get_repo_root()
    module_dir = resolve_module_dir(args.module_name, root)
    violations = check_spec_for_addon(args.module_name, module_dir, repo_root=root)
    for item in violations:
        print(item.format_line())
    if any(v.severity == "ERROR" for v in violations):
        return 1
    print(f"[PASS] spec-traceability for {args.module_name!r}")
    return 0


def _cmd_check_loc(args: argparse.Namespace) -> int:
    """Validate commit, PR, or feature LOC budgets against harness/config.yaml."""
    from harness.checks.loc_budget import (
        DiffCheckOptions,
        check_diff_loc,
        check_feature_loc,
    )

    root = get_repo_root()
    if args.mode == "feature":
        addon_dir = None
        if args.target:
            cand = Path(args.target)
            addon_dir = (
                cand.resolve()
                if (cand.is_absolute() or cand.exists())
                else resolve_module_dir(args.target, root)
            )
        results = []
        if addon_dir is not None and (addon_dir / "__manifest__.py").is_file():
            results.append(
                check_feature_loc(
                    addon_dir,
                    root,
                    allow_exception=bool(args.allow_exception),
                )
            )
        else:
            for d in discover_addon_dirs((), repo_root=root):
                results.append(
                    check_feature_loc(
                        d,
                        root,
                        allow_exception=bool(args.allow_exception),
                    )
                )
        ok = all(r.ok for r in results)
        if getattr(args, "json_output", False):
            print(
                json.dumps(
                    {
                        "passed": ok,
                        "mode": "feature",
                        "results": [r.to_dict() for r in results],
                    },
                    indent=2,
                )
            )
        elif not results:
            print("[PASS] feature-loc (no addons under 02_modules/)")
        else:
            for r in results:
                print(f"[{r.status}] {r.message}")
        return 0 if ok else 1

    res = check_diff_loc(
        root,
        mode=args.mode,
        options=DiffCheckOptions(
            base_ref=args.base,
            staged=bool(args.staged),
            allow_exception=bool(args.allow_exception),
        ),
    )
    if getattr(args, "json_output", False):
        print(json.dumps(res.to_dict(), indent=2))
    else:
        print(f"[{res.status}] {res.message}")
    return 0 if res.ok else 1


def _cmd_check_state(args: argparse.Namespace) -> int:
    """Validate project/features.json, project/tasks.json, timeline.jsonl, and ADRs."""
    from harness.checks.state_check import check_project_state

    root = get_repo_root()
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
    from harness.state import build_status_summary, list_adrs, load_features, load_tasks, next_unblocked_tasks

    root = get_repo_root()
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
    """Generate deterministic project/CURRENT_STATUS.md and project/ROADMAP.md."""
    from harness.state import render_status_markdown

    cs_path, rm_path = render_status_markdown(get_repo_root())
    print(f"Rendered: {cs_path} and {rm_path}")
    return 0


def _discover_changed_addons(root: Path) -> list[Path]:
    """Find staged, unstaged, or untracked addon dirs under 02_modules/."""
    changed_paths: set[str] = set()
    for git_args in (
        ["diff", "--cached", "--name-only"],
        ["diff", "--name-only"],
        ["ls-files", "--others", "--exclude-standard"],
    ):
        proc = subprocess.run(
            ["git", *git_args],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                val = line.strip().replace("\\", "/")
                if val.startswith("02_modules/"):
                    changed_paths.add(val)

    target_paths = [root / p for p in sorted(changed_paths) if (root / p).exists()]
    if not target_paths:
        return []
    return discover_addon_dirs(target_paths, repo_root=root)


def _cmd_verify_changed(args: argparse.Namespace) -> int:
    """Run deterministic pre-commit / CI verification on changed modules."""
    from harness.checks.ba_diagram_gate import check_ba_gate
    from harness.checks.freeze_lock import check_harness_write_lock, verify_harness_lock_file
    from harness.checks.spec_check import check_spec_for_addon
    from harness.checks.state_check import check_project_state

    root = get_repo_root()
    cfg = load_harness_config(root)
    rt_env_var = str(cfg.get("pre_commit", {}).get("run_stage2_env", "PRECOMMIT_WITH_RUNTIME"))
    with_runtime = bool(getattr(args, "with_runtime", False)) or os.environ.get(rt_env_var) == "1"
    changed_addons = _discover_changed_addons(root)

    if getattr(args, "dry_run", False):
        payload = {
            "dry_run": True,
            "changed_modules": [p.name for p in changed_addons],
            "with_runtime": with_runtime,
        }
        if getattr(args, "json_output", False):
            print(json.dumps(payload, indent=2))
        else:
            mods = ", ".join(p.name for p in changed_addons) or "<none>"
            print(f"[DRY-RUN] verify-changed modules={mods} with_runtime={with_runtime}")
        return 0

    failures: list[str] = []
    if (root / "HARNESS_LOCK.sha256").is_file():
        freeze_viols = check_harness_write_lock(root) + verify_harness_lock_file(root)
        for v in freeze_viols:
            if v.severity == "ERROR":
                failures.append(v.format_line())

    state_viols = [v for v in check_project_state(root) if v.severity == "ERROR"]
    failures.extend(v.format_line() for v in state_viols)

    verified_mods: list[str] = []
    for addon_dir in changed_addons:
        mod = addon_dir.name
        verified_mods.append(mod)
        if (root / "specs" / f"{mod}.md").is_file():
            for v in check_spec_for_addon(mod, addon_dir, repo_root=root):
                if v.severity == "ERROR":
                    failures.append(v.format_line())
        if (root / "specs" / mod).is_dir():
            for v in check_ba_gate(mod, root, require_lock=True):
                if v.severity == "ERROR":
                    failures.append(v.format_line())
        rc = _verify_single_module(mod, addon_dir, with_runtime=with_runtime, root=root)
        if rc != 0:
            failures.append(f"{mod}: verify failed with exit code {rc}")

    passed = len(failures) == 0
    if getattr(args, "json_output", False):
        print(
            json.dumps(
                {
                    "passed": passed,
                    "verified_modules": verified_mods,
                    "with_runtime": with_runtime,
                    "failures": failures,
                },
                indent=2,
            )
        )
    elif failures:
        for line in failures:
            print(line, file=sys.stderr)
    else:
        mods_label = ", ".join(verified_mods) or "none (state-only)"
        print(f"[PASS] verify-changed ({mods_label})")
    return 0 if passed else 1


def _cmd_feature(args: argparse.Namespace) -> int:
    """Manage project/features.json entries."""
    from harness.state import load_features, register_feature

    root = get_repo_root()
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
            print("No features registered in project/features.json.")
            return 0
        for f in features:
            print(
                f"{f['module']} [{f['tier']}] status={f['status']} "
                f"s1={f.get('stage1_passed')} s2={f.get('stage2_passed')}"
            )
        return 0
    return 1


def _cmd_task(args: argparse.Namespace) -> int:
    """Manage project/tasks.json vertical-slice tasks."""
    from harness.state import (
        add_task,
        complete_task,
        load_tasks,
        next_unblocked_tasks,
        start_task,
    )

    root = get_repo_root()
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
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 1


def _cmd_adr(args: argparse.Namespace) -> int:
    """Create or list Architecture Decision Records."""
    from harness.state import create_adr, list_adrs

    root = get_repo_root()
    if args.adr_action == "new":
        path = create_adr(root, title=args.title, status=args.status)
        print(f"Created ADR: {path}")
        return 0
    if args.adr_action == "list":
        adrs = list_adrs(root)
        if not adrs:
            print("No ADRs found under docs/adr/.")
            return 0
        for p in adrs:
            print(p.name)
        return 0
    return 1


def _cmd_log(args: argparse.Namespace) -> int:
    """Append a structured timeline event to project/timeline.jsonl."""
    from harness.state import append_timeline

    root = get_repo_root()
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


def build_parser() -> argparse.ArgumentParser:
    """Build top-level CLI argument parser."""
    parser = argparse.ArgumentParser(prog="odoo-harness")
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Check toolchain, skills, and Docker readiness")
    p_doc.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_doc.set_defaults(func=_cmd_doctor)

    p_scaf = sub.add_parser("scaffold", help="Scaffold an OCA 19.0 module")
    p_scaf.add_argument("name", help="Snake_case module technical name")
    p_scaf.add_argument("--tier", choices=["apps", "custom"], default="custom")
    p_scaf.add_argument("--summary", default="")
    p_scaf.add_argument("--author", default="Apps Lab")
    p_scaf.add_argument("--license", default="LGPL-3", choices=["LGPL-3", "AGPL-3", "OEEL-1"])
    p_scaf.add_argument("--depends", default="base")
    p_scaf.add_argument("--dry-run", action="store_true", help="Check BA gate without writing files")
    p_scaf.add_argument(
        "--with-owl",
        action="store_true",
        help="Scaffold pure domain/ + thin OWL component/ + JS unit test layout",
    )
    p_scaf.set_defaults(func=_cmd_scaffold)

    p_lint = sub.add_parser("lint", help="Run Stage 1 static OCA 19.0 gates")
    p_lint.add_argument("paths", nargs="*", help="Module or file paths to check")
    p_lint.add_argument("--fix", action="store_true", help="Auto-fix formatting/lint issues")
    p_lint.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_lint.set_defaults(func=_cmd_lint)

    p_test = sub.add_parser("test", help="Run Stage 2 Docker Odoo 19 runtime tests")
    p_test.add_argument("module_name", help="Addon technical name")
    p_test.add_argument("--no-upgrade", action="store_true", help="Skip -u upgrade check")
    p_test.add_argument("--keep-db", action="store_true", help="Keep ephemeral test DB")
    p_test.set_defaults(func=_cmd_test)

    p_verify = sub.add_parser(
        "verify",
        help="Run Stage 1 static gates (add --with-runtime for Stage 2 on CI/deploy server)",
    )
    p_verify.add_argument("module_name", nargs="?", help="Addon technical name")
    p_verify.add_argument("--all", action="store_true", help="Verify all modules under 02_modules/")
    p_verify.add_argument(
        "--with-runtime",
        action="store_true",
        help="Also run Stage 2 Docker Odoo 19 runtime tests (CI/deploy server)",
    )
    p_verify.set_defaults(func=_cmd_verify)

    p_idx = sub.add_parser("build-index", help="Build Odoo 19 core reference index from 01_base/")
    p_idx.set_defaults(func=_cmd_build_index)

    p_spec = sub.add_parser("check-spec", help="Validate specs/<module>.md and test AC traceability")
    p_spec.add_argument("module_name", help="Addon technical name")
    p_spec.set_defaults(func=_cmd_check_spec)

    p_ba = sub.add_parser("check-ba", help="Validate specs/<module>/ 3 Mermaid diagrams & APPROVED.lock")
    p_ba.add_argument("module_name", help="Addon technical name")
    p_ba.add_argument("--no-lock", action="store_true", help="Skip APPROVED.lock checksum check")
    p_ba.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_ba.set_defaults(func=_cmd_check_ba)

    p_frz = sub.add_parser("guard-freeze", help="Check frozen harness write-lock & HARNESS_LOCK.sha256")
    p_frz.add_argument("--strict-lock", action="store_true", help="Require HARNESS_LOCK.sha256 to exist")
    p_frz.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_frz.set_defaults(func=_cmd_guard_freeze)

    p_state = sub.add_parser("check-state", help="Validate project features, tasks, timeline, and ADRs")
    p_state.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_state.set_defaults(func=_cmd_check_state)

    p_status = sub.add_parser("status", help="Show compact deterministic project state summary")
    p_status.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_status.set_defaults(func=_cmd_status)

    p_render = sub.add_parser("render-status", help="Generate project/CURRENT_STATUS.md and ROADMAP.md")
    p_render.set_defaults(func=_cmd_render_status)

    p_vc = sub.add_parser("verify-changed", help="Verify changed/staged modules under 02_modules/")
    p_vc.add_argument("--with-runtime", action="store_true", help="Also run Stage 2 Docker tests")
    p_vc.add_argument("--dry-run", action="store_true", help="Show changed modules without executing")
    p_vc.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_vc.set_defaults(func=_cmd_verify_changed)

    p_loc = sub.add_parser("check-loc", help="Check commit, PR, or feature LOC budgets")
    p_loc.add_argument("--mode", choices=["commit", "pr", "feature"], default="commit")
    p_loc.add_argument("--base", default=None, help="Base git ref for PR diff checks")
    p_loc.add_argument("--staged", action="store_true", help="Inspect staged diff (--cached)")
    p_loc.add_argument("--target", default=None, help="Addon name or path for feature mode")
    p_loc.add_argument(
        "--allow-exception",
        action="store_true",
        help="Allow hard-limit breach while forcing auto_merge=false",
    )
    p_loc.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_loc.set_defaults(func=_cmd_check_loc)

    p_feat = sub.add_parser("feature", help="Manage project/features.json")
    feat_sub = p_feat.add_subparsers(dest="feature_action", required=True)
    p_f_add = feat_sub.add_parser("add", help="Register a planned module feature")
    p_f_add.add_argument("module", help="Snake_case addon technical name")
    p_f_add.add_argument("--tier", choices=["apps", "custom"], default="custom")
    p_f_add.add_argument("--summary", default="")
    p_f_add.add_argument("--spec", default=None)
    p_f_add.set_defaults(func=_cmd_feature)
    p_f_list = feat_sub.add_parser("list", help="List tracked features")
    p_f_list.set_defaults(func=_cmd_feature)

    p_task = sub.add_parser("task", help="Manage project/tasks.json")
    task_sub = p_task.add_subparsers(dest="task_action", required=True)
    p_t_add = task_sub.add_parser("add", help="Add a vertical-slice task")
    p_t_add.add_argument("title", help="Short imperative task title")
    p_t_add.add_argument("--module", default=None)
    p_t_add.add_argument("--ac", default="", help="Comma-separated AC-XX IDs")
    p_t_add.add_argument("--blocked-by", default="", help="Comma-separated task IDs")
    p_t_add.add_argument("--issue", default=None, help="Issue reference (e.g. #12)")
    p_t_add.set_defaults(func=_cmd_task)
    p_t_list = task_sub.add_parser("list", help="List tasks")
    p_t_list.add_argument("--status", choices=["todo", "in_progress", "blocked", "done"], default=None)
    p_t_list.set_defaults(func=_cmd_task)
    p_t_next = task_sub.add_parser("next", help="Show active and unblocked ready tasks")
    p_t_next.set_defaults(func=_cmd_task)
    p_t_start = task_sub.add_parser("start", help="Mark task in_progress (checks blockers)")
    p_t_start.add_argument("task_id", help="Task ID (e.g. T-001)")
    p_t_start.set_defaults(func=_cmd_task)
    p_t_done = task_sub.add_parser("done", help="Mark task done (checks blockers & Stage 1 verify)")
    p_t_done.add_argument("task_id", help="Task ID (e.g. T-001)")
    p_t_done.add_argument("--no-require-verified", action="store_true")
    p_t_done.set_defaults(func=_cmd_task)

    p_adr = sub.add_parser("adr", help="Manage docs/adr/ decision records")
    adr_sub = p_adr.add_subparsers(dest="adr_action", required=True)
    p_a_new = adr_sub.add_parser("new", help="Create a numbered ADR")
    p_a_new.add_argument("title", help="Decision title")
    p_a_new.add_argument("--status", choices=["Proposed", "Accepted", "Deprecated", "Superseded"], default="Accepted")
    p_a_new.set_defaults(func=_cmd_adr)
    p_a_list = adr_sub.add_parser("list", help="List ADRs")
    p_a_list.set_defaults(func=_cmd_adr)

    p_log = sub.add_parser("log", help="Append an event to project/timeline.jsonl")
    p_log.add_argument("summary", help="One-line event summary")
    p_log.add_argument(
        "--event",
        choices=["milestone", "decision", "ratchet", "deploy"],
        default="milestone",
    )
    p_log.add_argument("--module", default=None)
    p_log.add_argument("--task", dest="task_id", default=None)
    p_log.add_argument("--next", dest="next_step", default=None)
    p_log.set_defaults(func=_cmd_log)

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI main function."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
