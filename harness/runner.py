"""Deterministic gate runners, Docker runtime verification, and evidence generation."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from harness.checks.anti_gaming import check_anti_gaming
from harness.checks.naming_conventions import check_naming_conventions
from harness.checks.odoo19_structural import check_addons, discover_addon_dirs
from harness.checks.spec_check import check_spec_for_addon
from harness.config import get_specs_dir
from harness.standards import get_effective_odoo_version, version_tuple

PRETTIER_EXTENSIONS = {
    ".css",
    ".htm",
    ".html",
    ".js",
    ".json",
    ".jsx",
    ".less",
    ".md",
    ".scss",
    ".toml",
    ".ts",
    ".xml",
    ".yaml",
    ".yml",
}
TEST_SUMMARY_RE = re.compile(
    r"(\d+)\s+(?:(?:at|post)-)?tests?\s+in\s+[\d.]+s",
    re.IGNORECASE,
)
FAIL_LINE_RE = re.compile(
    r"(At least one test failed|^\d{4}-\d{2}-\d{2}.*\b(ERROR|CRITICAL)\b|^FAIL:)",
    re.MULTILINE,
)


@dataclass
class GateResult:
    """Outcome of a single deterministic verification gate."""

    name: str
    passed: bool
    duration_s: float
    command: list[str]
    stdout: str = ""
    stderr: str = ""
    skipped: bool = False
    details: dict[str, object] | None = None

    def to_dict(self) -> dict[str, object]:
        """Serialize gate result to dictionary."""
        return asdict(self)


def get_repo_root() -> Path:
    """Return active workspace root (supporting isolated git worktrees)."""
    cwd = Path.cwd().resolve()
    if (cwd / "pyproject.toml").is_file() and (cwd / "harness").is_dir():
        return cwd
    return Path(__file__).resolve().parent.parent


def _tool_root(repo_root: Path) -> Path:
    """Return directory containing .venv / node_modules (worktree-safe)."""
    if (repo_root / ".venv").is_dir():
        return repo_root
    exe_path = Path(sys.executable).resolve()
    for parent in exe_path.parents:
        if (parent / ".venv").is_dir() or (parent / "node_modules").is_dir():
            return parent
    return Path(__file__).resolve().parent.parent


def find_venv_bin(name: str, repo_root: Path) -> str:
    """Resolve an executable inside .venv/Scripts or .venv/bin, falling back to PATH."""
    for base in (repo_root, _tool_root(repo_root)):
        for candidate in (
            base / ".venv" / "Scripts" / f"{name}.exe",
            base / ".venv" / "Scripts" / name,
            base / ".venv" / "bin" / name,
        ):
            if candidate.is_file():
                return str(candidate)
    return shutil.which(name) or name


def _worktree_tool_root(repo_root: Path) -> Path | None:
    """Locate shared tools in the main checkout of a linked Git worktree."""
    if not (repo_root / ".git").is_file():
        return None
    try:
        proc = subprocess.run(
            [
                "git", "-C", str(repo_root), "rev-parse",
                "--path-format=absolute", "--git-common-dir",
            ],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    common = Path(proc.stdout.strip())
    return common.parent if common.is_absolute() and common.name == ".git" else None


def find_node_bin(name: str, repo_root: Path) -> str:
    """Resolve an executable inside node_modules/.bin, falling back to PATH."""
    for base in (repo_root, _tool_root(repo_root)):
        for candidate in (
            base / "node_modules" / ".bin" / f"{name}.cmd",
            base / "node_modules" / ".bin" / name,
        ):
            if candidate.is_file():
                return str(candidate)
    shared_root = _worktree_tool_root(repo_root)
    if shared_root is not None:
        for suffix in (".cmd", ""):
            candidate = shared_root / "node_modules" / ".bin" / f"{name}{suffix}"
            if candidate.is_file():
                return str(candidate)
    return shutil.which(name) or name


def _venv_bin(name: str, repo_root: Path) -> str:
    return find_venv_bin(name, repo_root)


def _node_bin(name: str, repo_root: Path) -> str:
    return find_node_bin(name, repo_root)


def _run_cmd(
    cmd: list[str],
    *,
    cwd: Path,
    timeout: int = 120,
    extra_env: dict[str, str] | None = None,
) -> tuple[int, float, str, str]:
    """Run subprocess with UTF-8 output and capture stdout/stderr."""
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if extra_env:
        env.update(extra_env)
    start = time.monotonic()
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        check=False,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    elapsed = round(time.monotonic() - start, 3)
    return proc.returncode, elapsed, proc.stdout, proc.stderr


def resolve_module_dir(module_name: str, repo_root: Path | None = None) -> Path | None:
    """Find an addon directory by module name under 02_modules/apps or 02_modules/custom."""
    root = repo_root or get_repo_root()
    for tier in ("apps", "custom"):
        candidate = root / "02_modules" / tier / module_name
        if (candidate / "__manifest__.py").is_file():
            return candidate
    return None


def _is_vendored_asset(rel_posix: str) -> bool:
    return (
        rel_posix.startswith(("static/lib/", "static/src/lib/"))
        or "/static/lib/" in rel_posix
        or "/static/src/lib/" in rel_posix
        or rel_posix.endswith(".min.js")
    )


def _collect_files(addon_dirs: list[Path], extensions: set[str]) -> list[Path]:
    """Collect non-vendored files matching given extensions across addon dirs."""
    files: list[Path] = []
    for addon_dir in addon_dirs:
        for file_path in sorted(addon_dir.rglob("*")):
            if not file_path.is_file() or file_path.suffix.lower() not in extensions:
                continue
            rel = file_path.relative_to(addon_dir).as_posix()
            if _is_vendored_asset(rel):
                continue
            files.append(file_path)
    return files


def _compact_arg(path: Path, cwd: Path) -> str:
    try:
        return path.resolve().relative_to(cwd.resolve()).as_posix()
    except ValueError:
        return str(path)


def _chunk_file_args(
    base_cmd: list[str],
    files: list[Path],
    cwd: Path,
    max_chars: int = 6000,
) -> list[list[str]]:
    """Split file arguments into command chunks under Windows CLI length limits."""
    if not files:
        return []
    base_len = sum(len(part) + 1 for part in base_cmd)
    chunks: list[list[str]] = []
    current: list[str] = []
    current_len = base_len
    for path in files:
        arg = _compact_arg(path, cwd)
        arg_len = len(arg) + 1
        if current and (current_len + arg_len) > max_chars:
            chunks.append([*base_cmd, *current])
            current = [arg]
            current_len = base_len + arg_len
        else:
            current.append(arg)
            current_len += arg_len
    if current:
        chunks.append([*base_cmd, *current])
    return chunks


def _run_chunked_cmd(
    base_cmd: list[str],
    files: list[Path],
    *,
    cwd: Path,
    max_chars: int = 6000,
    extra_env: dict[str, str] | None = None,
) -> tuple[int, float, str, str]:
    """Execute command across batched file chunks and aggregate outputs."""
    worst_rc = 0
    total_dur = 0.0
    outs: list[str] = []
    errs: list[str] = []
    for cmd in _chunk_file_args(base_cmd, files, cwd, max_chars=max_chars):
        rc, dur, out, err = _run_cmd(cmd, cwd=cwd, extra_env=extra_env)
        total_dur += dur
        if rc != 0 and worst_rc == 0:
            worst_rc = rc
        if out.strip():
            outs.append(out.strip())
        if err.strip():
            errs.append(err.strip())
    return worst_rc, round(total_dur, 3), "\n".join(outs), "\n".join(errs)


@dataclass(frozen=True)
class _GateContext:
    root: Path
    addon_dirs: list[Path]
    addon_args: list[str]
    fix: bool
    python_exe: str


def _run_violation_gate(
    name: str,
    cmd: list[str],
    violations: list[Any],
) -> GateResult:
    start = time.monotonic()
    dur = round(time.monotonic() - start, 3)
    formatted = "\n".join(v.format_line() for v in violations)
    has_errors = any(v.severity == "ERROR" for v in violations)
    return GateResult(
        name=name,
        passed=not has_errors,
        duration_s=dur,
        command=cmd,
        stdout=formatted,
        details={
            "violation_count": len(violations),
            "violations": [v.to_dict() for v in violations],
        },
    )


def _gate_ruff_check(ctx: _GateContext) -> GateResult:
    cmd = [_venv_bin("ruff", ctx.root), "check", "--config", str(ctx.root / ".ruff.toml")]
    if ctx.fix:
        cmd.append("--fix")
    cmd.extend(ctx.addon_args)
    rc, dur, out, err = _run_cmd(cmd, cwd=ctx.root)
    return GateResult(name="ruff-check", passed=(rc == 0), duration_s=dur, command=cmd, stdout=out, stderr=err)


def _gate_naming_conventions(ctx: _GateContext) -> GateResult:
    start = time.monotonic()
    violations = check_naming_conventions(ctx.addon_dirs, repo_root=ctx.root)
    gate = _run_violation_gate(
        "naming-conventions",
        [ctx.python_exe, "-m", "harness.checks.naming_conventions", *ctx.addon_args],
        violations,
    )
    gate.duration_s = round(time.monotonic() - start, 3)
    return gate


def _gate_anti_gaming(ctx: _GateContext) -> GateResult:
    start = time.monotonic()
    violations = check_anti_gaming(ctx.addon_dirs, repo_root=ctx.root)
    gate = _run_violation_gate(
        "anti-gaming",
        [ctx.python_exe, "-m", "harness.checks.anti_gaming", *ctx.addon_args],
        violations,
    )
    gate.duration_s = round(time.monotonic() - start, 3)
    return gate


def _gate_structural(ctx: _GateContext) -> GateResult:
    start = time.monotonic()
    violations = check_addons(ctx.addon_dirs, repo_root=ctx.root)
    gate = _run_violation_gate(
        "odoo19-structural",
        [ctx.python_exe, "-m", "harness.checks.odoo19_structural", *ctx.addon_args],
        violations,
    )
    gate.duration_s = round(time.monotonic() - start, 3)
    return gate


def _gate_ruff_format(ctx: _GateContext) -> GateResult:
    cmd = [_venv_bin("ruff", ctx.root), "format", "--config", str(ctx.root / ".ruff.toml")]
    if not ctx.fix:
        cmd.append("--check")
    cmd.extend(ctx.addon_args)
    rc, dur, out, err = _run_cmd(cmd, cwd=ctx.root)
    return GateResult(name="ruff-format", passed=(rc == 0), duration_s=dur, command=cmd, stdout=out, stderr=err)


def _gate_oca_po(ctx: _GateContext) -> GateResult:
    po_files = _collect_files(ctx.addon_dirs, {".po", ".pot"})
    if not po_files:
        return GateResult(
            name="oca-checks-po",
            passed=True,
            skipped=True,
            duration_s=0.0,
            command=[],
            stdout="No .po/.pot files in targets.",
        )
    po_base = [_venv_bin("oca-checks-po", ctx.root), *(["--fix"] if ctx.fix else [])]
    rc, dur, out, err = _run_chunked_cmd(po_base, po_files, cwd=ctx.root)
    return GateResult(
        name="oca-checks-po",
        passed=(rc == 0),
        duration_s=dur,
        command=[*po_base, f"<{len(po_files)} files>"],
        stdout=out,
        stderr=err,
    )


def _gate_oca_module(ctx: _GateContext) -> GateResult:
    oca_env = {"FIXIT_ODOO_VERSION": get_effective_odoo_version(ctx.root)}
    cmd = [_venv_bin("oca-checks-odoo-module", ctx.root), *ctx.addon_args]
    rc, dur, out, err = _run_cmd(cmd, cwd=ctx.root, extra_env=oca_env)
    return GateResult(
        name="oca-checks-odoo-module",
        passed=(rc == 0),
        duration_s=dur,
        command=cmd,
        stdout=out,
        stderr=err,
    )


def _gate_pylint_odoo(ctx: _GateContext) -> GateResult:
    odoo_ver = get_effective_odoo_version(ctx.root)
    cmd = [
        ctx.python_exe,
        "-m",
        "pylint",
        "--rcfile",
        str(ctx.root / ".pylintrc-mandatory"),
        f"--valid-odoo-versions={odoo_ver}",
        *ctx.addon_args,
    ]
    rc, dur, out, err = _run_cmd(cmd, cwd=ctx.root)
    return GateResult(name="pylint-odoo", passed=(rc == 0), duration_s=dur, command=cmd, stdout=out, stderr=err)


def _gate_prettier(ctx: _GateContext) -> GateResult:
    prettier_files = _collect_files(ctx.addon_dirs, PRETTIER_EXTENSIONS)
    if not prettier_files:
        return GateResult(
            name="prettier",
            passed=True,
            skipped=True,
            duration_s=0.0,
            command=[],
            stdout="No XML/JS/CSS/JSON/YAML files in targets.",
        )
    base = [
        _node_bin("prettier", ctx.root),
        "--config",
        str(ctx.root / "prettier.config.cjs"),
        "--write" if ctx.fix else "--check",
        "--ignore-unknown",
    ]
    rc, dur, out, err = _run_chunked_cmd(base, prettier_files, cwd=ctx.root)
    return GateResult(
        name="prettier",
        passed=(rc == 0),
        duration_s=dur,
        command=[*base, f"<{len(prettier_files)} files>"],
        stdout=out,
        stderr=err,
    )


def _gate_eslint(ctx: _GateContext) -> GateResult:
    js_files = _collect_files(ctx.addon_dirs, {".js"})
    if not js_files:
        return GateResult(
            name="eslint",
            passed=True,
            skipped=True,
            duration_s=0.0,
            command=[],
            stdout="No JS files in targets.",
        )
    odoo_version = get_effective_odoo_version(ctx.root)
    base = [
        _node_bin("eslint", ctx.root),
        "--config",
        str(ctx.root / "eslint.config.cjs"),
        *(["--fix"] if ctx.fix else []),
    ]
    rc, dur, out, err = _run_chunked_cmd(
        base,
        js_files,
        cwd=ctx.root,
        extra_env={"ODOO_VERSION": odoo_version},
    )
    return GateResult(
        name="eslint",
        passed=(rc == 0),
        duration_s=dur,
        command=[*base, f"<{len(js_files)} files>"],
        stdout=out,
        stderr=err,
    )


def _gate_spec_traceability(ctx: _GateContext) -> GateResult:
    specs_root = get_specs_dir(ctx.root)
    spec_addons = [d for d in ctx.addon_dirs if (specs_root / f"{d.name}.md").is_file()]
    if not spec_addons:
        return GateResult(
            name="spec-traceability",
            passed=True,
            skipped=True,
            duration_s=0.0,
            command=[],
            stdout="No matching module specs found.",
        )
    start = time.monotonic()
    spec_violations = []
    for d in spec_addons:
        spec_violations.extend(check_spec_for_addon(d.name, d, repo_root=ctx.root))
    dur = round(time.monotonic() - start, 3)
    return GateResult(
        name="spec-traceability",
        passed=not any(v.severity == "ERROR" for v in spec_violations),
        duration_s=dur,
        command=[ctx.python_exe, "-m", "harness.cli", "check-spec"],
        stdout="\n".join(v.format_line() for v in spec_violations),
        details={"violation_count": len(spec_violations)},
    )


def _gate_verify_fast(ctx: _GateContext) -> GateResult:
    from harness.core.checks.anti_gaming import check_unit_anti_gaming
    from harness.core.verify.fast_tier import dispatch_verify_fast

    start = time.monotonic()
    all_viols: list[dict[str, object]] = []
    for addon_dir in ctx.addon_dirs:
        all_viols.extend(check_unit_anti_gaming(addon_dir))
        plug_v, _ = dispatch_verify_fast(ctx.root, addon_dir.name, addon_dir, "AADR04_EXEC_LOOP")
        all_viols.extend(plug_v)
    dur = round(time.monotonic() - start, 3)
    lines = [
        f"{v.get('path', '')}:{v.get('line') or 1}: "
        f"[{str(v.get('severity', 'ERROR')).upper()}:{v.get('rule_id', 'VERIFY-FAST')}] "
        f"{v.get('message', '')}"
        for v in all_viols
    ]
    has_err = any(str(v.get("severity", "ERROR")).upper() == "ERROR" for v in all_viols)
    return GateResult(
        name="verify-fast",
        passed=not has_err,
        duration_s=dur,
        command=[ctx.python_exe, "-m", "harness.core.verify.fast_tier"],
        stdout="\n".join(lines),
        details={"violation_count": len(all_viols)},
    )


ORDERED_STATIC_GATES = (
    ("ruff-check", _gate_ruff_check),
    ("naming-conventions", _gate_naming_conventions),
    ("anti-gaming", _gate_anti_gaming),
    ("odoo19-structural", _gate_structural),
    ("verify-fast", _gate_verify_fast),
    ("ruff-format", _gate_ruff_format),
    ("oca-checks-po", _gate_oca_po),
    ("oca-checks-odoo-module", _gate_oca_module),
    ("pylint-odoo", _gate_pylint_odoo),
    ("prettier", _gate_prettier),
    ("eslint", _gate_eslint),
    ("spec-traceability", _gate_spec_traceability),
)


def run_static_gates(
    targets: Iterable[Path] = (),
    *,
    fix: bool = False,
    repo_root: Path | None = None,
    fail_fast: bool = False,
    only_gates: set[str] | None = None,
) -> list[GateResult]:
    """Execute Stage 1 static Odoo / OCA & structural gates (cost-ordered)."""
    root = (repo_root or get_repo_root()).resolve()
    addon_dirs = discover_addon_dirs(targets, repo_root=root)
    if not addon_dirs:
        return [
            GateResult(
                name="addon-discovery",
                passed=True,
                skipped=True,
                duration_s=0.0,
                command=[],
                stdout="No Odoo addon directories found under targets.",
            )
        ]

    ctx = _GateContext(
        root=root,
        addon_dirs=addon_dirs,
        addon_args=[str(p) for p in addon_dirs],
        fix=fix,
        python_exe=_venv_bin("python", root),
    )
    results: list[GateResult] = []
    for gate_name, fn in ORDERED_STATIC_GATES:
        if only_gates is not None and gate_name not in only_gates:
            continue
        res = fn(ctx)
        results.append(res)
        if fail_fast and not res.passed:
            break
    return results


def check_docker_daemon(repo_root: Path | None = None) -> tuple[bool, str]:
    """Verify Docker CLI and daemon responsiveness."""
    root = repo_root or get_repo_root()
    try:
        rc, _, out, err = _run_cmd(["docker", "info", "--format", "{{.ServerVersion}}"], cwd=root, timeout=10)
    except FileNotFoundError:
        return False, "docker CLI not found in PATH."
    except subprocess.TimeoutExpired:
        return False, "docker info timed out."
    if rc != 0:
        return False, (err or out).strip() or "Docker daemon is not running."
    return True, out.strip()


def run_runtime_gate(
    module_name: str,
    *,
    upgrade: bool = True,
    keep_db: bool = False,
    test_tags: str | None = None,
    repo_root: Path | None = None,
) -> list[GateResult]:
    """Run Odoo Docker install + test-enable + optional upgrade verification."""
    root = (repo_root or get_repo_root()).resolve()
    compose_file = root / "docker" / "docker-compose.yml"
    docker_ok, docker_msg = check_docker_daemon(root)
    if not docker_ok:
        return [
            GateResult(
                name="docker-daemon",
                passed=False,
                duration_s=0.0,
                command=["docker", "info"],
                stderr=f"Docker daemon unavailable: {docker_msg}",
                details={"env_error": True},
            )
        ]

    odoo_ver = get_effective_odoo_version(root)
    docker_env = {
        "ODOO_BASE_IMAGE": os.environ.get("ODOO_BASE_IMAGE") or f"odoo:{odoo_ver}"
    }
    without_demo_flag = (
        "--without-demo=True"
        if version_tuple(odoo_ver) >= (19, 0)
        else "--without-demo=all"
    )

    results: list[GateResult] = []
    compose_base = ["docker", "compose", "-f", str(compose_file), "--profile", "test"]
    test_db = f"test_{module_name}_{int(time.time())}"

    build_cmd = [*compose_base, "build", "odoo-test"]
    rc_b, dur_b, out_b, err_b = _run_cmd(
        build_cmd, cwd=root, timeout=600, extra_env=docker_env
    )
    results.append(
        GateResult(
            name="docker-test-build",
            passed=(rc_b == 0),
            duration_s=dur_b,
            command=build_cmd,
            stdout=out_b,
            stderr=err_b,
        )
    )
    if rc_b != 0:
        return results

    up_cmd = [*compose_base, "up", "-d", "--wait", "db-test"]
    rc, dur, out, err = _run_cmd(up_cmd, cwd=root, timeout=120, extra_env=docker_env)
    results.append(
        GateResult(
            name="docker-db-test-up",
            passed=(rc == 0),
            duration_s=dur,
            command=up_cmd,
            stdout=out,
            stderr=err,
        )
    )
    if rc != 0:
        return results

    try:
        install_cmd = [
            *compose_base,
            "run",
            "--rm",
            "odoo-test",
            "odoo",
            "-c",
            "/etc/odoo/odoo.test.conf",
            "--db_host=db-test",
            "-d",
            test_db,
            "-i",
            module_name,
            "--test-tags",
            test_tags or f"/{module_name}",
            "--test-enable",
            "--stop-after-init",
            "--log-level=test",
            without_demo_flag,
        ]
        rc, dur, out, err = _run_cmd(
            install_cmd, cwd=root, timeout=300, extra_env=docker_env
        )
        combined = f"{out}\n{err}"
        test_counts = [int(m.group(1)) for m in TEST_SUMMARY_RE.finditer(combined)]
        total_tests = sum(test_counts)
        log_failures = FAIL_LINE_RE.findall(combined)
        install_passed = rc == 0 and not log_failures and total_tests >= 1
        results.append(
            GateResult(
                name="odoo19-install-and-test",
                passed=install_passed,
                duration_s=dur,
                command=install_cmd,
                stdout=out,
                stderr=err,
                details={
                    "odoo_version": odoo_ver,
                    "test_db": test_db,
                    "tests_executed": total_tests,
                    "log_failures": len(log_failures),
                },
            )
        )

        if install_passed and upgrade:
            upgrade_cmd = [
                *compose_base,
                "run",
                "--rm",
                "odoo-test",
                "odoo",
                "-c",
                "/etc/odoo/odoo.test.conf",
                "--db_host=db-test",
                "-d",
                test_db,
                "-u",
                module_name,
                "--stop-after-init",
                "--log-level=warn",
            ]
            rc_u, dur_u, out_u, err_u = _run_cmd(
                upgrade_cmd, cwd=root, timeout=240, extra_env=docker_env
            )
            up_combined = f"{out_u}\n{err_u}"
            up_failures = FAIL_LINE_RE.findall(up_combined)
            results.append(
                GateResult(
                    name="odoo19-upgrade",
                    passed=(rc_u == 0 and not up_failures),
                    duration_s=dur_u,
                    command=upgrade_cmd,
                    stdout=out_u,
                    stderr=err_u,
                    details={"log_failures": len(up_failures)},
                )
            )
    finally:
        if not keep_db:
            drop_cmd = [
                *compose_base,
                "exec",
                "-T",
                "db-test",
                "psql",
                "-U",
                "odoo",
                "-d",
                "postgres",
                "-c",
                f'DROP DATABASE IF EXISTS "{test_db}" WITH (FORCE);',
            ]
            drop_rc, drop_dur, drop_out, drop_err = _run_cmd(drop_cmd, cwd=root, timeout=30)
            results.append(
                GateResult(
                    name="odoo19-database-cleanup",
                    passed=drop_rc == 0,
                    duration_s=drop_dur,
                    command=drop_cmd,
                    stdout=drop_out,
                    stderr=drop_err,
                    details={"test_db": test_db, "cleanup_confirmed": drop_rc == 0},
                )
            )

    return results


def _git_metadata(repo_root: Path) -> tuple[str, bool]:
    """Return (short_commit_sha, is_dirty) for evidence provenance."""
    commit = "unknown"
    dirty = False
    try:
        rc_c, _, out_c, _ = _run_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=repo_root, timeout=5)
        if rc_c == 0 and out_c.strip():
            commit = out_c.strip()
        rc_s, _, out_s, _ = _run_cmd(["git", "status", "--porcelain"], cwd=repo_root, timeout=5)
        if rc_s == 0:
            dirty = bool(out_s.strip())
    except (OSError, subprocess.SubprocessError):
        dirty = False
    return commit, dirty


def _resolve_stage2_status(gate_results: list[GateResult]) -> str:
    runtime_gates = [
        g
        for g in gate_results
        if g.name in {"odoo19-runtime-stage2", "odoo19-install-and-test", "odoo19-upgrade", "docker-daemon"}
    ]
    if not runtime_gates or any(g.name == "odoo19-runtime-stage2" and g.skipped for g in runtime_gates):
        return "DEFERRED_TO_CI_OR_SERVER"
    return "PASS" if all(g.passed for g in runtime_gates) else "FAIL"


def write_evidence(
    module_name: str,
    gate_results: list[GateResult],
    *,
    repo_root: Path | None = None,
) -> tuple[Path, Path]:
    """Persist structured JSON and Markdown evidence bundle under .harness/evidence/."""
    root = (repo_root or get_repo_root()).resolve()
    evidence_dir = root / ".harness" / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    all_passed = all(g.passed for g in gate_results)
    git_commit, git_dirty = _git_metadata(root)
    stage2_status = _resolve_stage2_status(gate_results)

    payload = {
        "module": module_name,
        "timestamp_utc": now.isoformat(),
        "git_commit": git_commit,
        "git_dirty": git_dirty,
        "stage2_status": stage2_status,
        "passed": all_passed,
        "gates": [g.to_dict() for g in gate_results],
    }

    json_path = evidence_dir / f"{module_name}-{stamp}.json"
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    md_lines = [
        f"# Verification Evidence: `{module_name}`",
        "",
        f"- **Timestamp (UTC)**: {now.isoformat()}",
        f"- **Git Commit**: `{git_commit}` ({'dirty' if git_dirty else 'clean'})",
        f"- **Stage 2 Status**: `{stage2_status}`",
        f"- **Overall Status**: {'PASS' if all_passed else 'FAIL'}",
        "",
        "| Gate | Status | Duration (s) | Notes |",
        "|---|---|---:|---|",
    ]
    for gate in gate_results:
        status = "SKIP" if gate.skipped else ("PASS" if gate.passed else "FAIL")
        note = ""
        if gate.details:
            note = ", ".join(f"{k}={v}" for k, v in gate.details.items() if k != "violations")
        md_lines.append(f"| `{gate.name}` | {status} | {gate.duration_s:.2f} | {note} |")

    failed = [g for g in gate_results if not g.passed]
    if failed:
        md_lines.extend(["", "## Failure Diagnostics", ""])
        for gate in failed:
            md_lines.append(f"### `{gate.name}`")
            excerpt = (gate.stdout or gate.stderr or "").strip()
            if excerpt:
                md_lines.extend(["```text", excerpt[-4000:], "```", ""])

    md_path = evidence_dir / f"latest-{module_name}.md"
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return json_path, md_path
