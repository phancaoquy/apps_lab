"""Doctor, scaffold, index, search, context, and skill-projection CLI commands."""

from __future__ import annotations

import argparse
import json
import os
import sys

from harness.cli_pkg._compat import cli_mod
from harness.cli_pkg.ba_hitl_ops import _format_aadr01_violation
from harness.cli_pkg.common import _tool_exists
from harness.config import get_base_dir, get_effective_edition, get_enterprise_dir
from harness.runner import check_docker_daemon
from harness.scaffold import scaffold_module


def _cmd_doctor(args: argparse.Namespace) -> int:
    """Inspect and report workspace toolchain, skills, and Docker readiness."""
    from harness.standards import (
        detect_project_odoo_version,
        get_effective_odoo_version,
    )

    c = cli_mod()
    root = c.get_repo_root()
    cfg = c.load_harness_config(root)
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
        resolved = c.find_venv_bin(tool_name, root)
        exists = _tool_exists(resolved)
        checks.append((tool_name, "OK" if exists else "FAIL", resolved if exists else "missing"))

    odl_resolved = c.find_venv_bin("odl", root)
    odl_exists = _tool_exists(odl_resolved)
    checks.append(
        (
            "odl (inner-loop)",
            "OK" if odl_exists else "INFO",
            odl_resolved if odl_exists else "optional fast inner-loop not installed",
        )
    )

    git_bin = c.shutil.which("git")
    checks.append(("git", "OK" if git_bin else "FAIL", git_bin or "missing"))
    rg_bin = c.shutil.which("rg")
    checks.append(
        (
            "rg",
            "OK" if rg_bin else "INFO",
            rg_bin or "optional fast search not installed",
        )
    )

    for node_tool in ("prettier", "eslint"):
        resolved = c.find_node_bin(node_tool, root)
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
        proc = c.subprocess.run(
            ["docker", "compose", "-f", str(compose_file), "--profile", "test", "config", "--quiet"],
            cwd=str(root),
            check=False,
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
            prod_proc = c.subprocess.run(
                ["docker", "compose", "-f", str(compose_prod_file), "config", "--quiet"],
                cwd=str(root),
                check=False,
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
        ent_proc = c.subprocess.run(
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
            check=False,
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

    c = cli_mod()
    root = c.get_repo_root()
    odoo_ver = get_effective_odoo_version(root)
    kind = getattr(args, "kind", None)
    aadr01 = c._collect_aadr01_plugin_violations(root, args.name, require_lock=True)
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


def _cmd_build_index(args: argparse.Namespace) -> int:
    """Build compressed Odoo core reference index and SQLite FTS5 search index."""
    from harness.checks.odoo19_index import build_core_index
    from harness.search_index import sync_all_index, sync_workspace_index
    from harness.standards import get_effective_odoo_version

    root = cli_mod().get_repo_root()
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

    root = cli_mod().get_repo_root()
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

    root = cli_mod().get_repo_root()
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


def _cmd_sync_skills(args: argparse.Namespace) -> int:
    """Project Core SSOT + enabled plugin skills into gitignored .agents/skills/."""
    from harness.core.skill_sync import sync_skills

    report = sync_skills(cli_mod().get_repo_root())
    if getattr(args, "json_output", False):
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(
            f"[PASS] sync-skills: projected={len(report['projected'])} "
            f"changed={report['changed']} removed={len(report['removed'])}"
        )
    return 0
