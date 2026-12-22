"""CLI entry point for the deterministic Odoo / OCA harness."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TextIO

from harness.checks.odoo19_structural import discover_addon_dirs
from harness.config import (
    get_base_dir,
    get_effective_edition,
    get_enterprise_dir,
    get_specs_dir,
    load_harness_config,
)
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
    "odoo-auto-develop",
    "odoo-ui-design",
    "odoo-testing",
    "odoo-security-review",
    "odoo-report-design",
]


def _tool_exists(resolved: str) -> bool:
    """Return True if resolved tool path exists on disk or on PATH."""
    return Path(resolved).is_file() or shutil.which(resolved) is not None


def _cmd_doctor(args: argparse.Namespace) -> int:
    """Inspect and report workspace toolchain, skills, and Docker readiness."""
    from harness.standards import detect_project_odoo_version, get_effective_odoo_version

    root = get_repo_root()
    cfg = load_harness_config(root)
    edition = get_effective_edition(root, cfg)
    odoo_ver = get_effective_odoo_version(root, cfg)
    detected = detect_project_odoo_version(root)
    checks: list[tuple[str, str, str]] = []

    checks.append(("python", "OK", sys.version.split()[0]))
    checks.append(
        (
            "odoo version",
            "OK",
            f"{odoo_ver} (detected={detected.version}, owl={detected.owl_version or 'n/a'}, js={detected.unit_test_framework or 'n/a'})",
        )
    )
    checks.append(("odoo edition", "OK", edition))

    for tool_name in ("ruff", "pylint", "oca-checks-odoo-module", "oca-checks-po", "oca-gen-addon-readme", "pre-commit"):
        resolved = find_venv_bin(tool_name, root)
        exists = _tool_exists(resolved)
        checks.append((tool_name, "OK" if exists else "FAIL", resolved if exists else "missing"))

    odl_resolved = find_venv_bin("odl", root)
    odl_exists = _tool_exists(odl_resolved)
    checks.append(
        (
            "odl (inner-loop)",
            "OK" if odl_exists else "INFO",
            odl_resolved if odl_exists else "optional fast inner-loop not installed",
        )
    )

    git_bin = shutil.which("git")
    checks.append(("git", "OK" if git_bin else "FAIL", git_bin or "missing"))
    rg_bin = shutil.which("rg")
    checks.append(
        (
            "rg",
            "OK" if rg_bin else "INFO",
            rg_bin or "optional fast search not installed",
        )
    )

    for node_tool in ("prettier", "eslint"):
        resolved = find_node_bin(node_tool, root)
        exists = _tool_exists(resolved)
        checks.append(
            (
                node_tool,
                "OK" if exists else "FAIL",
                resolved if exists else (
                    "missing (install Harness devDependencies in "
                    f"{root / 'package.json'} with npm install)"
                ),
            )
        )

    from harness.checks.odoo19_index import resolve_core_index_path

    index_file = resolve_core_index_path(root, odoo_ver)
    index_ok = index_file is not None
    checks.append(
        (
            f"odoo {odoo_ver} core index",
            "OK" if index_ok else "FAIL",
            str(index_file) if index_file is not None else "missing (run: uv run odoo-harness build-index)",
        )
    )

    base_dir = get_base_dir(root, cfg)
    release_file = base_dir / "odoo" / "release.py"
    base_present = release_file.is_file()
    base_label = f"01_base/community (Odoo {odoo_ver})"
    if base_present:
        checks.append((base_label, "OK", "present"))
    elif index_ok:
        checks.append((base_label, "INFO", f"absent (using compressed odoo {odoo_ver} core index)"))
    else:
        checks.append((base_label, "FAIL", "missing (and core index missing)"))

    ent_dir = get_enterprise_dir(root, cfg)
    ent_present = ent_dir.is_dir() and any(
        (child / "__manifest__.py").is_file()
        for child in ent_dir.iterdir()
        if child.is_dir()
    )
    if ent_present:
        checks.append(("01_base/enterprise", "OK", str(ent_dir)))
    elif edition == "enterprise":
        checks.append(
            ("01_base/enterprise", "FAIL", "enterprise edition enabled but no Enterprise addons found")
        )
    else:
        checks.append(("01_base/enterprise", "INFO", "not installed (community edition)"))

    from harness.core.skill_governance import audit_ssot_and_projection

    skill_issues = audit_ssot_and_projection(root)
    core_skills_count = len(list((root / "harness" / "core" / "skills").iterdir())) if (root / "harness" / "core" / "skills").is_dir() else 0
    checks.append(
        (
            "skills (2-zone SSOT)",
            "OK" if not skill_issues else "FAIL",
            f"{core_skills_count} Core + enabled plugin skills projected cleanly"
            if not skill_issues
            else skill_issues[0]["message"],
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

    skills_root = root / ".agents" / "skills"
    ste_skill_ok = (skills_root / "ste80-humanizer" / "SKILL.md").is_file()
    checks.append(
        (
            "english (ste80-humanizer)",
            "OK" if ste_skill_ok else "WARN",
            "guide-only (P < 1.0), SKILL.md present"
            if ste_skill_ok
            else "missing ste80-humanizer SKILL.md",
        )
    )

    from harness.checks.memory_lock import is_harness_unsealed
    from harness.checks.state_check import check_project_state

    state_violations = [v for v in check_project_state(root) if v.severity == "ERROR"]
    unsealed = is_harness_unsealed(root)
    state_ok_msg = (
        "OK (harness UNSEALED — run 'approve harness' to seal before FSM)"
        if unsealed
        else "valid (features/tasks/timeline/ADRs)"
    )
    checks.append(
        (
            "project state",
            "OK" if not state_violations else "FAIL",
            state_ok_msg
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

    from harness.search_index import get_index_stats

    s_stats = get_index_stats(root)
    checks.append(
        (
            "search index",
            "OK" if s_stats.exists else "INFO",
            (
                f"{s_stats.total_files} files, {s_stats.total_symbols} symbols "
                f"({s_stats.size_kb} KiB)"
            )
            if s_stats.exists
            else "not built yet (run: uv run odoo-harness build-index)",
        )
    )

    hard_fail = any(status == "FAIL" for _, status, _ in checks)
    if getattr(args, "json_output", False):
        print(
            json.dumps(
                {
                    "ok": not hard_fail,
                    "odoo_version": odoo_ver,
                    "edition": edition,
                    "checks": [{"name": k, "status": s, "detail": d} for k, s, d in checks],
                },
                indent=2,
            )
        )
        return 1 if hard_fail else 0

    print(f"Odoo {odoo_ver} Deterministic Harness Doctor")
    print("=" * 60)
    for label, status, detail in checks:
        print(f"  [{status:4s}] {label:<24s} {detail}")
    return 1 if hard_fail else 0


def _cmd_scaffold(args: argparse.Namespace) -> int:
    """Scaffold a new OCA module under 02_modules/<tier>/<name> (requires BA gate)."""
    from harness.checks.ba_diagram_gate import check_ba_gate
    from harness.standards import get_effective_odoo_version

    root = get_repo_root()
    odoo_ver = get_effective_odoo_version(root)
    kind = getattr(args, "kind", None)
    aadr01 = _collect_aadr01_plugin_violations(root, args.name, require_lock=True)
    if aadr01 is not None:
        aadr01_viols, worst_rc = aadr01
        if aadr01_viols or worst_rc != 0:
            for item in aadr01_viols:
                print(_format_aadr01_violation(item), file=sys.stderr)
            if not aadr01_viols:
                print(
                    f"{args.name}: AADR-01 BA gate failed (exit {worst_rc})",
                    file=sys.stderr,
                )
            return worst_rc or 1
    else:
        ba_violations = check_ba_gate(args.name, root, require_lock=True, kind=kind)
        if any(v.severity == "ERROR" for v in ba_violations):
            for item in ba_violations:
                print(item.format_line(), file=sys.stderr)
            return 1

    if getattr(args, "dry_run", False):
        target_dir = root / "02_modules" / args.tier / args.name
        print(f"[DRY-RUN] BA gate passed; would scaffold OCA {odoo_ver} module at: {target_dir}")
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
    print(f"Scaffolded OCA {odoo_ver} module at: {module_dir}")
    return 0


def _ensure_utf8_stdio() -> None:
    """Reconfigure stdout and stderr to UTF-8 with replacement on Windows."""
    for stream in (sys.stdout, sys.stderr):
        reconfig = getattr(stream, "reconfigure", None)
        if callable(reconfig):
            try:
                reconfig(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def _safe_print(text: str, *, file: TextIO | None = None) -> None:
    """Print text safely even if the stream uses a narrow encoding like cp1252."""
    target = sys.stdout if file is None else file
    try:
        print(text, file=target)
    except UnicodeEncodeError:
        enc = getattr(target, "encoding", None) or "ascii"
        sanitized = text.encode(enc, errors="replace").decode(enc, errors="replace")
        print(sanitized, file=target)


def _print_gate_results(results: list[GateResult]) -> None:
    """Print gate execution summary and failure details."""
    for gate in results:
        status = "SKIP" if gate.skipped else ("PASS" if gate.passed else "FAIL")
        print(f"[{status:4s}] {gate.name} ({gate.duration_s:.2f}s)")
        if not gate.passed:
            if gate.stdout.strip():
                _safe_print(gate.stdout.strip())
            if gate.stderr.strip():
                _safe_print(gate.stderr.strip(), file=sys.stderr)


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
    """Run Stage 2 Docker Odoo runtime tests for a module."""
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
    fail_fast: bool = False,
    scoped: bool = False,
    ac_id: str | None = None,
    output_format: str = "text",
    read_only: bool = False,
) -> int:
    """Verify one addon module and persist its evidence bundle (unless read_only)."""
    from harness.checks.circuit_breaker import build_proof_state, record_goal_outcome
    from harness.checks.impact_graph import ImpactOptions, analyze_impact

    only_gates: set[str] | None = None
    if scoped:
        impact = analyze_impact(root, ImpactOptions(module=module_name))
        if impact.changed_files:
            only_gates = set(impact.required_gates)

    all_results = run_static_gates(
        [module_dir],
        fix=False,
        repo_root=root,
        fail_fast=fail_fast,
        only_gates=only_gates,
    )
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

    json_path: Path | None = None
    md_path: Path | None = None
    if not read_only:
        json_path, md_path = write_evidence(module_name, all_results, repo_root=root)
    if output_format == "goal":
        circuit = (
            None
            if read_only
            else record_goal_outcome(
                root,
                scope_key=module_name,
                passed=(exit_code == 0),
                goal_key=(next((g.name for g in all_results if not g.passed), "")),
            )
        )
        proof = build_proof_state(
            all_results,
            scope_key=module_name,
            circuit=circuit,
            ac_id=ac_id,
        )
        print(json.dumps(proof))
    elif output_format == "json":
        print(
            json.dumps(
                {
                    "module": module_name,
                    "passed": exit_code == 0,
                    "read_only": read_only,
                    "gates": [g.to_dict() for g in all_results],
                    "evidence_md": str(md_path) if md_path else None,
                    "evidence_json": str(json_path) if json_path else None,
                },
                indent=2,
            )
        )
    else:
        _print_gate_results(all_results)
        if md_path and json_path:
            print(f"Evidence written to: {md_path} ({json_path.name})")

    if read_only:
        return exit_code

    from harness.state import extract_spec_ac_ids, features_path, record_verification_result

    if features_path(root).is_file():
        try:
            rel_module = module_dir.resolve().relative_to((root / "02_modules").resolve())
            tier = rel_module.parts[0]
        except Exception:
            tier = module_dir.parent.name
        if tier in ("apps", "custom"):
            spec_file = get_specs_dir(root) / f"{module_name}.md"
            ac_ids = extract_spec_ac_ids(spec_file) if spec_file.is_file() else None
            rel_evidence = (
                md_path.resolve().relative_to(root.resolve()).as_posix()
                if md_path is not None and md_path.resolve().is_relative_to(root.resolve())
                else (md_path.as_posix() if md_path is not None else "")
            )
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
    is_agent = os.environ.get("ODOO_HARNESS_AGENT") == "1"
    if is_agent and args.with_runtime:
        print(
            "Worker agent cannot run Stage 2 --with-runtime; use read-only Fast Tier --scoped.",
            file=sys.stderr,
        )
        return 2
    fmt = getattr(args, "output_format", "text")
    fail_fast = bool(getattr(args, "fail_fast", False)) or fmt == "goal"
    scoped = bool(getattr(args, "scoped", False))
    ac_id = getattr(args, "ac_id", None)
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
                fail_fast=fail_fast,
                scoped=scoped,
                ac_id=ac_id,
                output_format=fmt,
                read_only=is_agent,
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
        fail_fast=fail_fast,
        scoped=scoped,
        ac_id=ac_id,
        output_format=fmt,
        read_only=is_agent,
    )


def _cmd_build_index(args: argparse.Namespace) -> int:
    """Build compressed Odoo core reference index and SQLite FTS5 search index."""
    from harness.checks.odoo19_index import build_core_index
    from harness.search_index import sync_all_index, sync_workspace_index
    from harness.standards import get_effective_odoo_version

    root = get_repo_root()
    if not getattr(args, "workspace_only", False):
        out_path, count = build_core_index(root)
        odoo_ver = get_effective_odoo_version(root)
        size_kb = out_path.stat().st_size / 1024
        print(f"Built Odoo {odoo_ver} core index ({count} modules, {size_kb:.1f} KiB): {out_path}")

    if not getattr(args, "no_search", False):
        stats = (
            sync_workspace_index(root)
            if getattr(args, "workspace_only", False)
            else sync_all_index(root)
        )
        print(
            f"Synced SQLite FTS5 index ({stats.total_files} files, "
            f"{stats.total_symbols} symbols, updated={stats.updated_files}, "
            f"removed={stats.removed_files}, {stats.size_kb} KiB in {stats.duration_s}s)"
        )
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    """Query SQLite FTS5 + B-Tree symbol index or fail-closed ICodeSearch sanitizer."""
    from harness.core.adapters.code_search import (
        CodeSearchDeniedError,
        CodeSearchParseError,
        ICodeSearch,
        is_excluded_path,
    )
    from harness.search_index import SearchQueryOptions, search_index

    root = get_repo_root()
    is_agent = os.environ.get("ODOO_HARNESS_AGENT") == "1"
    mode = getattr(args, "mode", "fts")
    if mode != "fts":
        search = ICodeSearch(root)
        req: dict[str, object] = {"mode": mode, "limit": args.limit}
        if mode in {"ast_outline", "code_stripped"}:
            req["path"] = args.query
        else:
            req["query"] = args.query
        try:
            res = search.query(req)
        except (CodeSearchDeniedError, CodeSearchParseError, FileNotFoundError, ValueError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(res, indent=2, ensure_ascii=False) if getattr(args, "json_output", False) else res.get("text", res))
        return 0
    opts = SearchQueryOptions(
        scope=args.scope,
        kind=args.kind,
        module=args.module,
        limit=args.limit,
        auto_sync_workspace=False if is_agent else not getattr(args, "no_sync", False),
        sync_base=False if is_agent else bool(getattr(args, "sync_base", False)),
    )
    payload = search_index(root, args.query, options=opts)
    if is_agent and isinstance(payload.get("hits"), list):
        filtered = [h for h in payload["hits"] if not is_excluded_path(str(h.get("path", "")))]
        payload["hits"] = filtered
        payload["total"] = len(filtered)
    if getattr(args, "json_output", False):
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    if payload.get("hint"):
        print(f"[INFO] {payload['hint']}")
    hits = payload.get("hits", [])
    if not hits:
        print(f"No matches for {args.query!r} (scope={args.scope}, kind={args.kind}).")
        return 0
    for hit in hits:
        print(
            f"[{hit['scope']}:{hit['kind']}] {hit['path']}:{hit['line']} "
            f"— {hit['title']}"
        )
        if hit.get("snippet"):
            print(f"    {hit['snippet']}")
    return 0


def _cmd_context(args: argparse.Namespace) -> int:
    """Pack compact deterministic context for a module (spec, tasks, ADRs, timeline)."""
    from harness.context_packer import pack_module_context, render_context_markdown

    root = get_repo_root()
    ctx = pack_module_context(
        args.module_name,
        root,
        timeline_limit=args.timeline_limit,
    )
    if getattr(args, "json_output", False):
        print(json.dumps(ctx, indent=2, ensure_ascii=False))
        return 0
    print(render_context_markdown(ctx))
    return 0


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
    import importlib.util

    from harness.core.plugin_loader import load_enabled_plugins, ordered_handlers

    plugins = load_enabled_plugins(effective_root)
    pmap = {p.plugin_id: p for p in plugins}
    handlers = ordered_handlers(plugins, "AADR-01")
    if not handlers:
        return None
    all_viols: list[dict[str, object]] = []
    worst_rc = 0
    for h in handlers:
        pdir = pmap[h.plugin_id].plugin_dir
        rel_file, fn_name = h.entrypoint.split(":", 1)
        spec = importlib.util.spec_from_file_location(
            f"aadr01_{h.plugin_id}", (pdir / rel_file).resolve()
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        res = getattr(mod, fn_name)(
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

    root = get_repo_root()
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
    """Lint docs/02_specs/<module_name>.md Acceptance Criteria quality & coverage."""
    from harness.checks.ac_lint import check_ac_quality

    root = get_repo_root()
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

    root = get_repo_root()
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

    root = get_repo_root()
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
    from harness.checks.memory_lock import approve_artifact

    root = get_repo_root()
    if (plugin_rc := _try_plugin_approve(root, args)) is not None:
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


def _cmd_sync_skills(args: argparse.Namespace) -> int:
    """Project Core SSOT + enabled plugin skills into gitignored .agents/skills/."""
    from harness.core.skill_sync import sync_skills

    report = sync_skills(get_repo_root())
    if getattr(args, "json_output", False):
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(
            f"[PASS] sync-skills: projected={len(report['projected'])} "
            f"changed={report['changed']} removed={len(report['removed'])}"
        )
    return 0


def _cmd_verify_arch(args: argparse.Namespace) -> int:
    """Run enabled Phase 0 formal verifier plugins (tla_tlc, cedar_policy, z3_smt)."""
    from harness.checks.memory_lock import (
        _m2_arch_inputs,
        _m3_arch_inputs,
        _m2_schema_hashes,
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

    root = get_repo_root()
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
    """Validate docs/06_project state files and docs/03_adr/."""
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
    """Generate deterministic docs/06_project/CURRENT_STATUS.md and ROADMAP.md."""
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
    from harness.checks.freeze_lock import (
        check_harness_write_lock,
        verify_harness_lock_file,
        verify_pending_seal_commit,
    )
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
        pending_changes = check_harness_write_lock(root)
        hash_violations = verify_harness_lock_file(root)
        if (
            not hash_violations
            and [item.path for item in pending_changes] == ["HARNESS_LOCK.sha256"]
            and verify_pending_seal_commit(root)
        ):
            pending_changes = []
        freeze_viols = pending_changes + hash_violations
        for v in freeze_viols:
            if v.severity == "ERROR":
                failures.append(v.format_line())

    state_viols = [v for v in check_project_state(root) if v.severity == "ERROR"]
    failures.extend(v.format_line() for v in state_viols)

    fmt = getattr(args, "output_format", "text")
    fail_fast = bool(getattr(args, "fail_fast", False)) or fmt == "goal"
    scoped = bool(getattr(args, "scoped", False))
    read_only = (
        os.environ.get("PRE_COMMIT") == "1"
        or os.environ.get("ODOO_HARNESS_AGENT") == "1"
        or bool(getattr(args, "read_only", False))
    )
    specs_root = get_specs_dir(root)
    verified_mods: list[str] = []
    for addon_dir in changed_addons:
        mod = addon_dir.name
        verified_mods.append(mod)
        if (specs_root / f"{mod}.md").is_file():
            for v in check_spec_for_addon(mod, addon_dir, repo_root=root):
                if v.severity == "ERROR":
                    failures.append(v.format_line())
        if (specs_root / mod).is_dir() or (specs_root / f"{mod}.md").is_file():
            aadr01 = _collect_aadr01_plugin_violations(root, mod, require_lock=True)
            if aadr01 is not None:
                aadr01_viols, worst_rc = aadr01
                for v in aadr01_viols:
                    failures.append(_format_aadr01_violation(v))
                if worst_rc != 0 and not aadr01_viols:
                    failures.append(
                        f"{mod}: AADR-01 BA gate failed (exit {worst_rc})"
                    )
            else:
                for v in check_ba_gate(mod, root, require_lock=True):
                    if v.severity == "ERROR":
                        failures.append(v.format_line())
        rc = _verify_single_module(
            mod,
            addon_dir,
            with_runtime=with_runtime,
            root=root,
            fail_fast=fail_fast,
            scoped=scoped,
            read_only=read_only,
            output_format=fmt if fmt != "goal" else "text",
        )
        if rc != 0:
            failures.append(f"{mod}: verify failed with exit code {rc}")

    passed = len(failures) == 0
    if fmt == "goal":
        print(
            json.dumps(
                {
                    "status": "PASS" if passed else "FAIL",
                    "verified_modules": verified_mods,
                    "remaining_goals": len(failures),
                    "active_goal": failures[0] if failures else None,
                }
            )
        )
    elif getattr(args, "json_output", False) or fmt == "json":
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
    """Manage docs/06_project/features.json entries."""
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


def _cmd_impact(args: argparse.Namespace) -> int:
    """Analyze git diff or module dependencies and emit scoped impact chain."""
    from harness.checks.impact_graph import ImpactOptions, analyze_impact

    root = get_repo_root()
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
    from harness.checks.debug_gate import (
        debug_propose,
        debug_repro,
        debug_start,
        debug_verify,
        list_debug_sessions,
    )

    root = get_repo_root()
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
            res = debug_propose(
                root,
                args.bug_id,
                root_cause=args.root_cause,
                fix_plan=args.fix_plan,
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
            print("No ADRs found under docs/03_adr/.")
            return 0
        for p in adrs:
            print(p.name)
        return 0
    return 1


def _cmd_log(args: argparse.Namespace) -> int:
    """Append a structured timeline event to docs/06_project/timeline.jsonl."""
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

    p_scaf = sub.add_parser("scaffold", help="Scaffold a version-appropriate OCA module")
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
    p_scaf.add_argument(
        "--kind",
        choices=["workflow", "data_only", "small_feature", "bugfix", "tinker"],
        default=None,
        help="Override BA work kind (workflow, data_only, small_feature, bugfix, tinker)",
    )
    p_scaf.set_defaults(func=_cmd_scaffold)

    p_lint = sub.add_parser("lint", help="Run Stage 1 static Odoo / OCA gates")
    p_lint.add_argument("paths", nargs="*", help="Module or file paths to check")
    p_lint.add_argument("--fix", action="store_true", help="Auto-fix formatting/lint issues")
    p_lint.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_lint.set_defaults(func=_cmd_lint)

    p_test = sub.add_parser("test", help="Run Stage 2 Docker Odoo runtime tests")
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
        help="Also run Stage 2 Docker Odoo runtime tests (CI/deploy server)",
    )
    p_verify.add_argument("--fail-fast", action="store_true", help="Short-circuit on first failing gate")
    p_verify.add_argument("--scoped", action="store_true", help="Scope static gates using impact_graph")
    p_verify.add_argument("--ac", dest="ac_id", default=None, help="Target AC-XX identifier for Proof State")
    p_verify.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json", "goal"],
        default="text",
        help="Output format (text, json, or Lean Proof State goal)",
    )
    p_verify.set_defaults(func=_cmd_verify)

    p_idx = sub.add_parser(
        "build-index",
        help="Build Odoo core index & SQLite FTS5 search DB",
    )
    p_idx.add_argument(
        "--workspace-only",
        action="store_true",
        help="Only sync workspace modules/specs/docs into SQLite FTS5",
    )
    p_idx.add_argument(
        "--no-search",
        action="store_true",
        help="Skip SQLite FTS5 search index build",
    )
    p_idx.set_defaults(func=_cmd_build_index)

    p_search = sub.add_parser(
        "search",
        help="BM25 + symbol search via SQLite FTS5 (.harness/search_index.sqlite3)",
    )
    p_search.add_argument("query", help="Model name, XML ID, symbol, or keywords")
    p_search.add_argument(
        "--mode",
        choices=["fts", "ast_outline", "code_stripped", "fulltext", "regex"],
        default="fts",
        help="Search/sanitizer mode",
    )
    p_search.add_argument(
        "--scope",
        choices=["all", "base", "enterprise", "modules", "docs", "standards"],
        default="all",
    )
    p_search.add_argument(
        "--kind",
        choices=[
            "all",
            "model",
            "xml_id",
            "owl_component",
            "js_export",
            "class",
            "func",
            "ac",
            "adr",
            "py",
            "xml",
            "js",
            "doc",
        ],
        default="all",
    )
    p_search.add_argument("--module", default=None, help="Filter by module name")
    p_search.add_argument("--limit", type=int, default=10)
    p_search.add_argument(
        "--sync-base",
        action="store_true",
        help="Build/sync 01_base into SQLite FTS5 before querying",
    )
    p_search.add_argument(
        "--no-sync",
        action="store_true",
        help="Skip incremental workspace sync before querying",
    )
    p_search.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_search.set_defaults(func=_cmd_search)

    p_ctx = sub.add_parser(
        "context",
        help="Pack compact deterministic module context (spec, tasks, ADRs, timeline)",
    )
    p_ctx.add_argument("module_name", help="Addon technical name")
    p_ctx.add_argument("--timeline-limit", type=int, default=8)
    p_ctx.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_ctx.set_defaults(func=_cmd_context)

    p_spec = sub.add_parser("check-spec", help="Validate docs/02_specs/<module>.md and test AC traceability")
    p_spec.add_argument("module_name", help="Addon technical name")
    p_spec.set_defaults(func=_cmd_check_spec)

    p_ba = sub.add_parser("check-ba", help="Validate docs/02_specs/<module>/ BA artifacts & APPROVED.lock")
    p_ba.add_argument("module_name", help="Addon technical name")
    p_ba.add_argument("--tid", default=None, help="Task ID for linked worktree resolution")
    p_ba.add_argument("--no-lock", action="store_true", help="Skip APPROVED.lock checksum check")
    p_ba.add_argument(
        "--kind",
        choices=["workflow", "data_only", "small_feature", "bugfix", "tinker"],
        default=None,
        help="Override BA work kind",
    )
    p_ba.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_ba.set_defaults(func=_cmd_check_ba)

    p_ac = sub.add_parser("check-ac", help="Lint docs/02_specs/<module>.md Acceptance Criteria quality")
    p_ac.add_argument("module_name", help="Addon technical name")
    p_ac.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_ac.set_defaults(func=_cmd_check_ac)

    p_cls = sub.add_parser("classify", help="Classify module or diff into HITL tier (T0-T3)")
    p_cls.add_argument("module_name", nargs="?", default=None, help="Optional addon technical name")
    p_cls.add_argument(
        "--kind",
        choices=["workflow", "data_only", "small_feature", "bugfix", "tinker"],
        default=None,
        help="Override work kind",
    )
    p_cls.add_argument("--base", default=None, help="Base git ref for diff classification")
    p_cls.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_cls.set_defaults(func=_cmd_classify)

    p_mem = sub.add_parser("check-memory", help="Verify approval ledger, immutability, and dedup")
    p_mem.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_mem.set_defaults(func=_cmd_check_memory)

    p_app = sub.add_parser(
        "approve",
        help="Human-only: sign & hash-lock spec/architecture/design/adr/feature/task/harness",
    )
    p_app.add_argument(
        "artifact_type",
        choices=["spec", "architecture", "design", "adr", "feature", "task", "harness"],
    )
    p_app.add_argument("target_id", nargs="?", default=None, help="Module, ADR ID, or Task ID")
    p_app.add_argument("--by", default=None, help="GitHub username of approver")
    p_app.add_argument("--tid", default=None, help="Optional task ID for active worktree resolution")
    p_app.add_argument(
        "--kind",
        choices=["workflow", "data_only", "small_feature", "bugfix", "tinker"],
        default=None,
        help="Optional work kind for spec approval",
    )
    p_app.add_argument("--note", default=None, help="Optional approval note")
    p_app.add_argument("--force", action="store_true", help="Force recording re-approval")
    p_app.add_argument("--m2-evidence", default=None, help="Evidence bundle required to record M2 acceptance")
    p_app.add_argument("--m3-evidence", default=None, help="Evidence bundle required to record M3 acceptance")
    p_app.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_app.set_defaults(func=_cmd_approve)

    p_ss = sub.add_parser("sync-skills", help="Project Core + enabled plugin skills into .agents/skills/")
    p_ss.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_ss.set_defaults(func=_cmd_sync_skills)

    p_va = sub.add_parser("verify-arch", help="Run formal Phase 0 verifier plugins (P-TLA, P-CEDAR, P-Z3)")
    p_va.add_argument(
        "--verifier",
        choices=["all", "tla_tlc", "cedar_policy", "z3_smt"],
        default="all",
        help="Verifier plugin to run",
    )
    p_va.add_argument("--sabotage", action="store_true", help="Run sabotage regression check")
    p_va.add_argument("--evidence-dir", default=None, help="Write M2 formal results and evidence bundle to this run directory")
    p_va.add_argument("--trace-task-id", default=None, help="Task ID for a complete lifecycle trace when writing M2 evidence")
    p_va.add_argument("--milestone", choices=["M2", "M3"], default="M2", help="Milestone evidence profile")
    p_va.add_argument("--format", dest="output_format", choices=["goal", "json", "text"], default="goal")
    p_va.set_defaults(func=_cmd_verify_arch)

    p_frz = sub.add_parser("guard-freeze", help="Check frozen harness write-lock & HARNESS_LOCK.sha256")
    p_frz.add_argument("--strict-lock", action="store_true", help="Require HARNESS_LOCK.sha256 to exist")
    p_frz.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_frz.set_defaults(func=_cmd_guard_freeze)

    p_acc = sub.add_parser(
        "check-acceptance",
        help="Validate golden-sample JSON diffs, xml_id feature maps, or CDP UI smoke",
    )
    p_acc.add_argument(
        "--golden",
        nargs=2,
        metavar=("EXPECTED", "ACTUAL"),
        help="Compare two JSON files with field-level diff output",
    )
    p_acc.add_argument("--feature-map", default=None, help="Path to feature_map.json")
    p_acc.add_argument("--run-cdp", action="store_true", help="Execute CDP UI smoke check")
    p_acc.add_argument("--odoo-url", default="http://127.0.0.1:8069", help="Odoo base URL")
    p_acc.add_argument("--db", dest="db_name", default="odoo_test", help="Odoo test database name")
    p_acc.add_argument("--chrome-port", type=int, default=9222, help="Headless Chrome CDP port")
    p_acc.add_argument("--out-dir", default=None, help="Optional directory to save CDP PNG")
    p_acc.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_acc.set_defaults(func=_cmd_check_acceptance)

    p_state = sub.add_parser("check-state", help="Validate project features, tasks, timeline, and ADRs")
    p_state.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_state.set_defaults(func=_cmd_check_state)

    p_status = sub.add_parser("status", help="Show compact deterministic project state summary")
    p_status.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_status.set_defaults(func=_cmd_status)

    p_render = sub.add_parser("render-status", help="Generate docs/06_project/CURRENT_STATUS.md and ROADMAP.md")
    p_render.set_defaults(func=_cmd_render_status)

    p_vc = sub.add_parser("verify-changed", help="Verify changed/staged modules under 02_modules/")
    p_vc.add_argument("--with-runtime", action="store_true", help="Also run Stage 2 Docker tests")
    p_vc.add_argument("--dry-run", action="store_true", help="Show changed modules without executing")
    p_vc.add_argument("--fail-fast", action="store_true", help="Short-circuit on first failing gate")
    p_vc.add_argument("--scoped", action="store_true", help="Scope static gates using impact_graph")
    p_vc.add_argument(
        "--read-only",
        action="store_true",
        help="Skip writing evidence, features.json, and timeline.jsonl",
    )
    p_vc.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json", "goal"],
        default="text",
        help="Output format (text, json, or goal)",
    )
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

    p_feat = sub.add_parser("feature", help="Manage docs/06_project/features.json")
    feat_sub = p_feat.add_subparsers(dest="feature_action", required=True)
    p_f_add = feat_sub.add_parser("add", help="Register a planned module feature")
    p_f_add.add_argument("module", help="Snake_case addon technical name")
    p_f_add.add_argument("--tier", choices=["apps", "custom"], default="custom")
    p_f_add.add_argument("--summary", default="")
    p_f_add.add_argument("--spec", default=None)
    p_f_add.set_defaults(func=_cmd_feature)
    p_f_list = feat_sub.add_parser("list", help="List tracked features")
    p_f_list.set_defaults(func=_cmd_feature)

    p_task = sub.add_parser("task", help="Manage docs/06_project/tasks.json")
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
    p_t_next.add_argument("--json", dest="json_output", action="store_true", help="Emit deterministic JSON")
    p_t_next.set_defaults(func=_cmd_task)
    p_t_start = task_sub.add_parser("start", help="Mark task in_progress (checks blockers)")
    p_t_start.add_argument("task_id", help="Task ID (e.g. T-001)")
    p_t_start.set_defaults(func=_cmd_task)
    p_t_done = task_sub.add_parser("done", help="Mark task done (checks blockers & Stage 1 verify)")
    p_t_done.add_argument("task_id", help="Task ID (e.g. T-001)")
    p_t_done.add_argument("--no-require-verified", action="store_true")
    p_t_done.set_defaults(func=_cmd_task)
    p_t_split = task_sub.add_parser(
        "split",
        help="Deterministically split module spec into 1-writer-per-scope tasks",
    )
    p_t_split.add_argument("module", help="Addon technical name")
    p_t_split.add_argument("--with-owl", action="store_true", help="Include OWL UI slice")
    p_t_split.add_argument("--dry-run", action="store_true", help="Preview slices without writing tasks.json")
    p_t_split.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_t_split.set_defaults(func=_cmd_task)

    p_imp = sub.add_parser("impact", help="Analyze change impact chain and minimal verification scope")
    p_imp.add_argument("module_name", nargs="?", default=None, help="Optional addon technical name")
    p_imp.add_argument("--base", default=None, help="Base git ref for diff analysis")
    p_imp.add_argument("--mermaid", action="store_true", help="Emit Mermaid impact flowchart")
    p_imp.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_imp.set_defaults(func=_cmd_impact)

    p_dbg = sub.add_parser("debug", help="AC-mapped bug diagnosis gate (start->repro RED->propose->verify)")
    dbg_sub = p_dbg.add_subparsers(dest="debug_action", required=True)
    p_ds = dbg_sub.add_parser("start", help="Open a new debug session")
    p_ds.add_argument("bug_id", help="Unique bug identifier (e.g. BUG-001)")
    p_ds.add_argument("--module", required=True, help="Target addon module name")
    p_ds.add_argument("--ac", required=True, help="Comma-separated AC-XX IDs")
    p_ds.add_argument("--symptom", required=True, help="Observable bug symptom")
    p_ds.add_argument("--json", dest="json_output", action="store_true")
    p_ds.set_defaults(func=_cmd_debug)

    p_dr = dbg_sub.add_parser("repro", help="Run minimal reproduction command (must fail RED)")
    p_dr.add_argument("bug_id", nargs="?", default=None, help="Bug identifier (omit inside FSM AADR04_DEBUG_GATE)")
    p_dr.add_argument("--cmd", default=None, help="Minimal CLI/test command confirming bug fails")
    p_dr.add_argument("--json", dest="json_output", action="store_true")
    p_dr.set_defaults(func=_cmd_debug)

    p_dp = dbg_sub.add_parser("propose", help="Record root cause & AC-aligned fix plan (unlocks code edits)")
    p_dp.add_argument("bug_id", help="Bug identifier")
    p_dp.add_argument("--root-cause", required=True, help="Confirmed root cause")
    p_dp.add_argument("--fix-plan", required=True, help="AC-aligned fix plan")
    p_dp.add_argument("--json", dest="json_output", action="store_true")
    p_dp.set_defaults(func=_cmd_debug)

    p_dv = dbg_sub.add_parser("verify", help="Verify repro command passes GREEN")
    p_dv.add_argument("bug_id", help="Bug identifier")
    p_dv.add_argument("--json", dest="json_output", action="store_true")
    p_dv.set_defaults(func=_cmd_debug)

    p_dst = dbg_sub.add_parser("status", help="List tracked debug sessions")
    p_dst.add_argument("--active", action="store_true", help="Only unresolved sessions")
    p_dst.add_argument("--json", dest="json_output", action="store_true")
    p_dst.set_defaults(func=_cmd_debug)

    p_adr = sub.add_parser("adr", help="Manage docs/03_adr/ decision records")
    adr_sub = p_adr.add_subparsers(dest="adr_action", required=True)
    p_a_new = adr_sub.add_parser("new", help="Create a numbered ADR")
    p_a_new.add_argument("title", help="Decision title")
    p_a_new.add_argument("--status", choices=["Proposed", "Accepted", "Deprecated", "Superseded"], default="Accepted")
    p_a_new.set_defaults(func=_cmd_adr)
    p_a_list = adr_sub.add_parser("list", help="List ADRs")
    p_a_list.set_defaults(func=_cmd_adr)

    p_log = sub.add_parser("log", help="Append an event to docs/06_project/timeline.jsonl")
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

    p_pre = sub.add_parser("premerge", help="Run unified Stage 1 pre-merge gate")
    p_pre.add_argument("--skip-tests", action="store_true", help="Skip pytest harness suite")
    p_pre.add_argument("--skip-lint", action="store_true", help="Skip 02_modules/ static lint")
    p_pre.add_argument("--pr-base", default=None, help="Run PR diff LOC check against base ref")
    p_pre.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_pre.set_defaults(func=_cmd_premerge)

    for cmd_name, help_msg, upd in (
        ("install", "Install Harness Core into a consumer Odoo repository", False),
        ("update", "Update managed Harness Core with 3-way conflict protection", True),
    ):
        p_inst = sub.add_parser(cmd_name, help=help_msg)
        p_inst.add_argument("target_dir", help="Target consumer repository directory")
        p_inst.add_argument("--mode", choices=["merge", "force"], default="merge")
        p_inst.add_argument("--version", default="auto", help="Target Odoo version or 'auto'")
        p_inst.add_argument("--plugins", default=None, help="Comma-separated plugin IDs to install/enable")
        p_inst.add_argument("--dry-run", action="store_true", help="Preview without modifying target")
        p_inst.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
        p_inst.set_defaults(func=lambda a, _u=upd: _cmd_install(a, is_update=_u))

    _add_standards_and_project_parsers(sub)
    _add_decisions_parser(sub)
    _add_validate_contract_parser(sub)
    _add_review_parser(sub)
    _add_fsm_parser(sub)
    _add_harness_lifecycle_parser(sub)
    _mount_plugin_clis(sub)
    return parser


def _run_stage_validate(root: Path, stage: str, unit: str | None) -> int:
    import importlib.util

    from harness.core.fsm.store import StateStore
    from harness.core.plugin_loader import load_enabled_plugins, ordered_handlers

    task = StateStore.from_repo(root).find_task_for_unit(unit or "") if unit else None
    stage_root = (root / str(task["worktree_path"])).resolve() if task and task.get("worktree_path") else root
    task_id = str(task["task_id"]) if task else None

    if stage == "AADR-05":
        from harness.core.verify.runner import validate_aadr05_stage

        return validate_aadr05_stage(stage_root, unit or "")
    if stage == "AADR-06":
        from harness.core.fsm.store import StateStore
        from harness.core.review.decide import validate_aadr06

        return int(validate_aadr06(stage_root, task_id or "", unit or "").get("exit_code", 1)) if task_id else 1

    event = {"AADR-02": "DesignValidate"}.get(stage, stage)
    plugins = load_enabled_plugins(stage_root)
    pmap = {p.plugin_id: p for p in plugins}
    worst = 0
    for h in ordered_handlers(plugins, event):
        rel_py, fn_name = h.entrypoint.split(":", 1)
        spec = importlib.util.spec_from_file_location(f"vc_{h.plugin_id}", (pmap[h.plugin_id].plugin_dir / rel_py).resolve())
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        res = getattr(mod, fn_name)(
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
    from harness.core.validate_contract import load_schema_registry, validate_artifact, validate_pipeline_config

    root = get_repo_root()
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
    from harness.core.review.decide import ReviewDecisionInput, record_review_decision
    from harness.core.review.render import render_review_report

    root = get_repo_root()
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
    from harness.core.fsm.engine import FsmStartOpts, fsm_start, fsm_status
    from harness.core.fsm.recovery import UnlockOpts, fsm_abort, fsm_unlock

    root = get_repo_root()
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
    from harness.checks.memory_lock import _m2_arch_inputs, canonical_sha256, m2_trace_checkpoint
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
    from harness.core.decisions_store import DecisionInput, DeprecationSpec, append_decision, deprecate_decision, read_decisions

    root = get_repo_root()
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
    from harness.checks.memory_lock import is_harness_unsealed, unseal_harness

    root = get_repo_root()
    action = getattr(args, "harness_action", "status")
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


def _mount_plugin_clis(sub: argparse._SubParsersAction) -> None:
    """Mount enabled plugin cli_commands[] when workspace config and plugins dir exist."""
    root = get_repo_root()
    if (root / "harness" / "config.yaml").is_file() and (root / "harness" / "plugins").is_dir():
        from harness.core.plugin_loader import load_enabled_plugins, mount_cli_commands

        mount_cli_commands(sub, load_enabled_plugins(root, frozenset(sub.choices.keys())))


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
    root = get_repo_root()
    py_exe = find_venv_bin("python", root)
    harness_exe = find_venv_bin("odoo-harness", root)
    steps: list[tuple[str, list[str]]] = []
    if not getattr(args, "skip_tests", False) and (root / "tests_harness").is_dir():
        steps.append(("pytest", [py_exe, "-m", "pytest", "tests_harness/", "-v"]))
    steps.extend(
        [
            ("doctor", [harness_exe, "doctor"]),
            ("check-state", [harness_exe, "check-state"]),
            ("check-memory", [harness_exe, "check-memory"]),
        ]
    )
    if (root / "docs/05_workflows/agentic_arch/03_orchestrator_fsm.mmd").is_file():
        verifier = "all" if shutil.which("cedar") and shutil.which("java") else "z3_smt"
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
        proc = subprocess.run(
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

    root = get_repo_root()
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
    return 0 if report.ok else 1


def _cmd_detect_version(args: argparse.Namespace) -> int:
    """Detect Odoo/OWL/test runner version for the workspace or --target directory."""
    from harness.standards import detect_project_odoo_version

    target = Path(args.target).resolve() if getattr(args, "target", None) else get_repo_root()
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

    root = get_repo_root()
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

    root = get_repo_root()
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


def main(argv: list[str] | None = None) -> int:
    """CLI main function."""
    _ensure_utf8_stdio()
    parser = build_parser()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    args, extras = parser.parse_known_args(raw_argv)
    if extras and not getattr(args, "_plugin_passthrough", False):
        args = parser.parse_args(raw_argv)
    if getattr(args, "_plugin_passthrough", False):
        cmd_tok = getattr(args, "_plugin_cmd", None)
        idx = raw_argv.index(cmd_tok) if cmd_tok in raw_argv else -1
        args.plugin_args = raw_argv[idx + 1 :] if idx >= 0 else extras
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
