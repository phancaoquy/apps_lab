"""CLI entry point for the deterministic Odoo 19.0 OCA harness."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from harness.runner import (
    GateResult,
    check_docker_daemon,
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


def _cmd_doctor(_args: argparse.Namespace) -> int:
    """Inspect and report workspace toolchain, skills, and Docker readiness."""
    root = get_repo_root()
    checks: list[tuple[str, bool, str]] = []

    checks.append(("python", True, sys.version.split()[0]))

    for tool_name in ("ruff", "pylint", "oca-checks-odoo-module", "pre-commit"):
        exe = root / ".venv" / "Scripts" / f"{tool_name}.exe"
        exists = exe.is_file() or shutil.which(tool_name) is not None
        checks.append((tool_name, exists, str(exe) if exe.is_file() else "missing"))

    for node_tool in ("prettier", "eslint"):
        cmd = root / "node_modules" / ".bin" / f"{node_tool}.cmd"
        exists = cmd.is_file() or shutil.which(node_tool) is not None
        checks.append((node_tool, exists, str(cmd) if cmd.is_file() else "missing"))

    release_file = root / "01_base" / "odoo" / "release.py"
    checks.append(("01_base (Odoo 19)", release_file.is_file(), "present" if release_file.is_file() else "missing"))

    skills_root = root / ".agents" / "skills"
    missing_skills = [s for s in CURATED_SKILLS if not (skills_root / s / "SKILL.md").is_file()]
    checks.append(
        (
            "odoo skills",
            len(missing_skills) == 0,
            "all 10 present" if not missing_skills else f"missing: {', '.join(missing_skills)}",
        )
    )

    hooks_file = root / ".agents" / "hooks.json"
    checks.append(("antigravity hooks", hooks_file.is_file(), "present" if hooks_file.is_file() else "missing"))

    compose_file = root / "docker" / "docker-compose.yml"
    compose_ok = False
    if compose_file.is_file():
        proc = subprocess.run(
            ["docker", "compose", "-f", str(compose_file), "--profile", "test", "config", "--quiet"],
            cwd=str(root),
            capture_output=True,
            text=True,
        )
        compose_ok = proc.returncode == 0
    checks.append(("docker compose cfg", compose_ok, "valid" if compose_ok else "invalid"))

    docker_ok, docker_msg = check_docker_daemon(root)
    checks.append(
        (
            "docker daemon",
            docker_ok,
            docker_msg
            if docker_ok
            else "stopped (optional locally; Stage 2 runs on deploy server)",
        )
    )

    print("Odoo 19.0 Deterministic Harness Doctor")
    print("=" * 60)
    hard_fail = False
    for label, ok, detail in checks:
        status = "OK" if ok else ("INFO" if label == "docker daemon" else "FAIL")
        if status == "FAIL":
            hard_fail = True
        print(f"  [{status:4s}] {label:<24s} {detail}")
    return 1 if hard_fail else 0


def _cmd_scaffold(args: argparse.Namespace) -> int:
    """Scaffold a new OCA 19.0 module under 02_modules/<tier>/<name>."""
    depends = tuple(d.strip() for d in args.depends.split(",") if d.strip())
    module_dir = scaffold_module(
        args.name,
        tier=args.tier,
        summary=args.summary,
        author=args.author,
        license_name=args.license,
        depends=depends,
        repo_root=get_repo_root(),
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
    results = run_static_gates(targets, fix=args.fix)
    _print_gate_results(results)
    return 0 if all(g.passed for g in results) else 1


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


def _cmd_verify(args: argparse.Namespace) -> int:
    """Run Stage 1 + Stage 2 verification and persist an evidence bundle."""
    root = get_repo_root()
    module_dir = resolve_module_dir(args.module_name, root)
    if module_dir is None:
        print(f"Module {args.module_name!r} not found under 02_modules/apps or 02_modules/custom.", file=sys.stderr)
        return 1

    all_results = run_static_gates([module_dir], fix=False, repo_root=root)
    static_ok = all(g.passed for g in all_results)
    exit_code = 0

    if not static_ok:
        exit_code = 1
    elif args.with_runtime:
        runtime_results = run_runtime_gate(args.module_name, upgrade=True, repo_root=root)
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
                    "Stage 2 runtime verification is deferred to deploy server "
                    "(pass --with-runtime on server)."
                ),
                details={"mode": "deploy_server_only"},
            )
        )

    _print_gate_results(all_results)
    json_path, md_path = write_evidence(args.module_name, all_results, repo_root=root)
    print(f"Evidence written to: {md_path} ({json_path.name})")
    return exit_code


def build_parser() -> argparse.ArgumentParser:
    """Build top-level CLI argument parser."""
    parser = argparse.ArgumentParser(prog="odoo-harness")
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Check toolchain, skills, and Docker readiness")
    p_doc.set_defaults(func=_cmd_doctor)

    p_scaf = sub.add_parser("scaffold", help="Scaffold an OCA 19.0 module")
    p_scaf.add_argument("name", help="Snake_case module technical name")
    p_scaf.add_argument("--tier", choices=["apps", "custom"], default="custom")
    p_scaf.add_argument("--summary", default="")
    p_scaf.add_argument("--author", default="Apps Lab")
    p_scaf.add_argument("--license", default="LGPL-3", choices=["LGPL-3", "AGPL-3"])
    p_scaf.add_argument("--depends", default="base")
    p_scaf.set_defaults(func=_cmd_scaffold)

    p_lint = sub.add_parser("lint", help="Run Stage 1 static OCA 19.0 gates")
    p_lint.add_argument("paths", nargs="*", help="Module or file paths to check")
    p_lint.add_argument("--fix", action="store_true", help="Auto-fix formatting/lint issues")
    p_lint.set_defaults(func=_cmd_lint)

    p_test = sub.add_parser("test", help="Run Stage 2 Docker Odoo 19 runtime tests")
    p_test.add_argument("module_name", help="Addon technical name")
    p_test.add_argument("--no-upgrade", action="store_true", help="Skip -u upgrade check")
    p_test.add_argument("--keep-db", action="store_true", help="Keep ephemeral test DB")
    p_test.set_defaults(func=_cmd_test)

    p_verify = sub.add_parser(
        "verify",
        help="Run Stage 1 static gates (add --with-runtime for Stage 2 on deploy server)",
    )
    p_verify.add_argument("module_name", help="Addon technical name")
    p_verify.add_argument(
        "--with-runtime",
        action="store_true",
        help="Also run Stage 2 Docker Odoo 19 runtime tests (deploy server)",
    )
    p_verify.set_defaults(func=_cmd_verify)

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI main function."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
