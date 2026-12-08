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
from typing import Iterable

from harness.checks.odoo19_structural import check_addons, discover_addon_dirs
from harness.checks.spec_check import check_spec_for_addon
from harness.config import get_specs_dir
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


def find_node_bin(name: str, repo_root: Path) -> str:
    """Resolve an executable inside node_modules/.bin, falling back to PATH."""
    for base in (repo_root, _tool_root(repo_root)):
        for candidate in (
            base / "node_modules" / ".bin" / f"{name}.cmd",
            base / "node_modules" / ".bin" / name,
        ):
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


def run_static_gates(
    targets: Iterable[Path] = (),
    *,
    fix: bool = False,
    repo_root: Path | None = None,
) -> list[GateResult]:
    """Execute Stage 1 static OCA 19.0 & structural gates."""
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

    addon_args = [str(p) for p in addon_dirs]
    python_exe = _venv_bin("python", root)
    ruff_exe = _venv_bin("ruff", root)
    oca_checks_exe = _venv_bin("oca-checks-odoo-module", root)
    oca_checks_po_exe = _venv_bin("oca-checks-po", root)
    prettier_exe = _node_bin("prettier", root)
    eslint_exe = _node_bin("eslint", root)

    results: list[GateResult] = []

    ruff_check_cmd = [ruff_exe, "check", "--config", str(root / ".ruff.toml")]
    if fix:
        ruff_check_cmd.append("--fix")
    ruff_check_cmd.extend(addon_args)
    rc, dur, out, err = _run_cmd(ruff_check_cmd, cwd=root)
    results.append(
        GateResult(
            name="ruff-check",
            passed=(rc == 0),
            duration_s=dur,
            command=ruff_check_cmd,
            stdout=out,
            stderr=err,
        )
    )

    ruff_fmt_cmd = [ruff_exe, "format", "--config", str(root / ".ruff.toml")]
    if not fix:
        ruff_fmt_cmd.append("--check")
    ruff_fmt_cmd.extend(addon_args)
    rc, dur, out, err = _run_cmd(ruff_fmt_cmd, cwd=root)
    results.append(
        GateResult(
            name="ruff-format",
            passed=(rc == 0),
            duration_s=dur,
            command=ruff_fmt_cmd,
            stdout=out,
            stderr=err,
        )
    )

    pylint_cmd = [
        python_exe,
        "-m",
        "pylint",
        "--rcfile",
        str(root / ".pylintrc-mandatory"),
        *addon_args,
    ]
    rc, dur, out, err = _run_cmd(pylint_cmd, cwd=root)
    results.append(
        GateResult(
            name="pylint-odoo",
            passed=(rc == 0),
            duration_s=dur,
            command=pylint_cmd,
            stdout=out,
            stderr=err,
        )
    )

    oca_env = {"FIXIT_ODOO_VERSION": get_effective_odoo_version(root)}
    oca_cmd = [oca_checks_exe, *addon_args]
    rc, dur, out, err = _run_cmd(oca_cmd, cwd=root, extra_env=oca_env)
    results.append(
        GateResult(
            name="oca-checks-odoo-module",
            passed=(rc == 0),
            duration_s=dur,
            command=oca_cmd,
            stdout=out,
            stderr=err,
        )
    )

    start = time.monotonic()
    violations = check_addons(addon_dirs, repo_root=root)
    dur = round(time.monotonic() - start, 3)
    formatted_violations = "\n".join(v.format_line() for v in violations)
    has_errors = any(v.severity == "ERROR" for v in violations)
    results.append(
        GateResult(
            name="odoo19-structural",
            passed=not has_errors,
            duration_s=dur,
            command=[python_exe, "-m", "harness.checks.odoo19_structural", *addon_args],
            stdout=formatted_violations,
            details={
                "violation_count": len(violations),
                "violations": [v.to_dict() for v in violations],
            },
        )
    )

    prettier_files = _collect_files(addon_dirs, PRETTIER_EXTENSIONS)
    if prettier_files:
        prettier_base = [
            prettier_exe,
            "--config",
            str(root / "prettier.config.cjs"),
            "--write" if fix else "--check",
            "--ignore-unknown",
        ]
        rc, dur, out, err = _run_chunked_cmd(prettier_base, prettier_files, cwd=root)
        results.append(
            GateResult(
                name="prettier",
                passed=(rc == 0),
                duration_s=dur,
                command=[*prettier_base, f"<{len(prettier_files)} files>"],
                stdout=out,
                stderr=err,
            )
        )
    else:
        results.append(
            GateResult(
                name="prettier",
                passed=True,
                skipped=True,
                duration_s=0.0,
                command=[],
                stdout="No XML/JS/CSS/JSON/YAML files in targets.",
            )
        )

    js_files = _collect_files(addon_dirs, {".js"})
    if js_files:
        odoo_version = get_effective_odoo_version(root)
        eslint_base = [
            eslint_exe,
            "--config",
            str(root / "eslint.config.cjs"),
            *(["--fix"] if fix else []),
        ]
        rc, dur, out, err = _run_chunked_cmd(
            eslint_base,
            js_files,
            cwd=root,
            extra_env={"ODOO_VERSION": odoo_version},
        )
        results.append(
            GateResult(
                name="eslint",
                passed=(rc == 0),
                duration_s=dur,
                command=[*eslint_base, f"<{len(js_files)} files>"],
                stdout=out,
                stderr=err,
            )
        )
    else:
        results.append(
            GateResult(
                name="eslint",
                passed=True,
                skipped=True,
                duration_s=0.0,
                command=[],
                stdout="No JS files in targets.",
            )
        )

    po_files = _collect_files(addon_dirs, {".po", ".pot"})
    if po_files:
        po_base = [oca_checks_po_exe, *(["--fix"] if fix else [])]
        rc, dur, out, err = _run_chunked_cmd(po_base, po_files, cwd=root)
        results.append(
            GateResult(
                name="oca-checks-po",
                passed=(rc == 0),
                duration_s=dur,
                command=[*po_base, f"<{len(po_files)} files>"],
                stdout=out,
                stderr=err,
            )
        )
    else:
        results.append(
            GateResult(
                name="oca-checks-po",
                passed=True,
                skipped=True,
                duration_s=0.0,
                command=[],
                stdout="No .po/.pot files in targets.",
            )
        )

    specs_root = get_specs_dir(root)
    spec_addons = [d for d in addon_dirs if (specs_root / f"{d.name}.md").is_file()]
    if spec_addons:
        start = time.monotonic()
        spec_violations = []
        for d in spec_addons:
            spec_violations.extend(check_spec_for_addon(d.name, d, repo_root=root))
        dur = round(time.monotonic() - start, 3)
        results.append(
            GateResult(
                name="spec-traceability",
                passed=not any(v.severity == "ERROR" for v in spec_violations),
                duration_s=dur,
                command=[python_exe, "-m", "harness.cli", "check-spec"],
                stdout="\n".join(v.format_line() for v in spec_violations),
                details={"violation_count": len(spec_violations)},
            )
        )
    else:
        results.append(
            GateResult(
                name="spec-traceability",
                passed=True,
                skipped=True,
                duration_s=0.0,
                command=[],
                stdout="No matching module specs found.",
            )
        )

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
    repo_root: Path | None = None,
) -> list[GateResult]:
    """Run Odoo 19 Docker install + test-enable + optional upgrade verification."""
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

    results: list[GateResult] = []
    compose_base = ["docker", "compose", "-f", str(compose_file), "--profile", "test"]
    test_db = f"test_{module_name}_{int(time.time())}"

    build_cmd = [*compose_base, "build", "odoo-test"]
    rc_b, dur_b, out_b, err_b = _run_cmd(build_cmd, cwd=root, timeout=600)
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
    rc, dur, out, err = _run_cmd(up_cmd, cwd=root, timeout=120)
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
            f"/{module_name}",
            "--test-enable",
            "--stop-after-init",
            "--log-level=test",
            "--without-demo=True",
        ]
        rc, dur, out, err = _run_cmd(install_cmd, cwd=root, timeout=300)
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
            rc_u, dur_u, out_u, err_u = _run_cmd(upgrade_cmd, cwd=root, timeout=240)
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
            _run_cmd(drop_cmd, cwd=root, timeout=30)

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
    except Exception:
        pass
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
