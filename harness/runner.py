"""Deterministic gate runners, Docker runtime verification, and evidence generation."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from harness.checks.check_types import Violation
from harness.checks.naming_conventions import check_naming_conventions
from harness.checks.odoo19_structural import check_addons, discover_addon_dirs
from harness.checks.spec_check import check_spec_for_addon
from harness.config import get_specs_dir
from harness.core.checks.anti_gaming import check_lean_sorry
from harness.runner_commands import _chunk_file_args as _chunk_file_args
from harness.runner_commands import _collect_files, _run_chunked_cmd
from harness.standards import get_effective_odoo_version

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
    violations = [
        Violation(
            rule_id=str(item["rule_id"]),
            severity=str(item["severity"]),
            path=str(item["path"]),
            line=int(item["line"]),
            message=str(item["message"]),
        )
        for addon_dir in ctx.addon_dirs
        for item in check_lean_sorry(addon_dir, repo_root=ctx.root)
    ]
    gate = _run_violation_gate(
        "anti-gaming",
        [ctx.python_exe, "-m", "harness.core.checks.anti_gaming", *ctx.addon_args],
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
    spec_addons = [
        d for d in ctx.addon_dirs
        if (specs_root / d.name / f"{d.name}.md").is_file()
        or (specs_root / f"{d.name}.md").is_file()
    ]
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
    from harness.runner_runtime import check_docker_daemon as run

    return run(repo_root)


def run_runtime_gate(
    module_name: str,
    *,
    upgrade: bool = True,
    keep_db: bool = False,
    test_tags: str | None = None,
    repo_root: Path | None = None,
) -> list[GateResult]:
    """Run Odoo Docker install and tests."""
    from harness.runner_runtime import run_runtime_gate as run

    return run(module_name, upgrade=upgrade, keep_db=keep_db, test_tags=test_tags, repo_root=repo_root)


def write_evidence(
    module_name: str,
    gate_results: list[GateResult],
    *,
    repo_root: Path | None = None,
) -> tuple[Path, Path]:
    """Write Stage 1 evidence files."""
    from harness.runner_runtime import write_evidence as run

    return run(module_name, gate_results, repo_root=repo_root)
