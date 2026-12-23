"""Lint, test, verify, verify-arch, acceptance, LOC, impact, and debug CLI commands."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from harness.checks.check_types import discover_addon_dirs
from harness.cli_pkg._compat import cli_mod
from harness.cli_pkg.ba_hitl_ops import _format_aadr01_violation
from harness.cli_pkg.common import _print_gate_results
from harness.runner import (
    GateResult,
    resolve_module_dir,
    run_runtime_gate,
    run_static_gates,
    write_evidence,
)


def _cmd_lint(args: argparse.Namespace) -> int:
    """Run Stage 1 static gates across specified paths or all custom addons."""
    targets = [Path(p) for p in args.paths]
    results = run_static_gates(targets, fix=args.fix, repo_root=cli_mod().get_repo_root())
    passed = all(g.passed for g in results)
    if getattr(args, "json_output", False):
        print(json.dumps({"passed": passed, "gates": [g.to_dict() for g in results]}, indent=2))
        return 0 if passed else 1
    _print_gate_results(results)
    return 0 if passed else 1


def _cmd_test(args: argparse.Namespace) -> int:
    """Run Stage 2 Docker Odoo runtime tests for a module."""
    root = cli_mod().get_repo_root()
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

    from harness.state import (
        extract_spec_ac_ids,
        features_path,
        record_verification_result,
    )

    if features_path(root).is_file():
        try:
            rel_module = module_dir.resolve().relative_to((root / "02_modules").resolve())
            tier = rel_module.parts[0]
        except ValueError:
            tier = module_dir.parent.name
        if tier in ("apps", "custom"):
            spec_file = cli_mod().get_specs_dir(root) / f"{module_name}.md"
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
    c = cli_mod()
    root = c.get_repo_root()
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
            rc = c._verify_single_module(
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
    return c._verify_single_module(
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


def _cmd_check_loc(args: argparse.Namespace) -> int:
    """Validate commit, PR, or feature LOC budgets against harness/config.yaml."""
    from harness.core.checks.loc_budget import (
        DiffCheckOptions,
        check_diff_loc,
        check_feature_loc,
    )

    root = cli_mod().get_repo_root()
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


def _discover_changed_addons(root: Path) -> list[Path]:
    """Find staged, unstaged, or untracked addon dirs under 02_modules/."""
    c = cli_mod()
    changed_paths: set[str] = set()
    for git_args in (
        ["diff", "--cached", "--name-only"],
        ["diff", "--name-only"],
        ["ls-files", "--others", "--exclude-standard"],
    ):
        proc = c.subprocess.run(
            ["git", *git_args],
            cwd=str(root),
            check=False,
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

    c = cli_mod()
    root = c.get_repo_root()
    with_runtime = bool(getattr(args, "with_runtime", False)) or os.environ.get("PRECOMMIT_WITH_RUNTIME") == "1"
    changed_addons = c._discover_changed_addons(root)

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
    specs_root = c.get_specs_dir(root)
    verified_mods: list[str] = []
    for addon_dir in changed_addons:
        mod = addon_dir.name
        verified_mods.append(mod)
        if (specs_root / f"{mod}.md").is_file():
            for v in check_spec_for_addon(mod, addon_dir, repo_root=root):
                if v.severity == "ERROR":
                    failures.append(v.format_line())
        if (specs_root / mod).is_dir() or (specs_root / f"{mod}.md").is_file():
            aadr01 = c._collect_aadr01_plugin_violations(root, mod, require_lock=True)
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
        rc = c._verify_single_module(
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



from harness.cli_pkg.verify_ops_extra import (
    _cmd_check_acceptance as _cmd_check_acceptance,
)
from harness.cli_pkg.verify_ops_extra import (
    _cmd_debug as _cmd_debug,
)
from harness.cli_pkg.verify_ops_extra import (
    _cmd_impact as _cmd_impact,
)
from harness.cli_pkg.verify_ops_extra import (
    _cmd_verify_arch as _cmd_verify_arch,
)
