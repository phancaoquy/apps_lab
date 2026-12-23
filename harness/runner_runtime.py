"""Docker runtime verification and evidence writing for harness.runner."""

from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import harness.runner as r
from harness.standards import get_effective_odoo_version, version_tuple


def check_docker_daemon(repo_root: Path | None = None) -> tuple[bool, str]:
    """Verify Docker CLI and daemon responsiveness."""
    root = repo_root or r.get_repo_root()
    try:
        rc, _, out, err = r._run_cmd(["docker", "info", "--format", "{{.ServerVersion}}"], cwd=root, timeout=10)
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
) -> list[r.GateResult]:
    """Run Odoo Docker install + test-enable + optional upgrade verification."""
    root = (repo_root or r.get_repo_root()).resolve()
    compose_file = root / "docker" / "docker-compose.yml"
    docker_ok, docker_msg = r.check_docker_daemon(root)
    if not docker_ok:
        return [
            r.GateResult(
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

    results: list[r.GateResult] = []
    compose_base = ["docker", "compose", "-f", str(compose_file), "--profile", "test"]
    test_db = f"test_{module_name}_{int(time.time())}"

    build_cmd = [*compose_base, "build", "odoo-test"]
    rc_b, dur_b, out_b, err_b = r._run_cmd(
        build_cmd, cwd=root, timeout=600, extra_env=docker_env
    )
    results.append(
        r.GateResult(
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
    rc, dur, out, err = r._run_cmd(up_cmd, cwd=root, timeout=120, extra_env=docker_env)
    results.append(
        r.GateResult(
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
        rc, dur, out, err = r._run_cmd(
            install_cmd, cwd=root, timeout=300, extra_env=docker_env
        )
        combined = f"{out}\n{err}"
        test_counts = [int(m.group(1)) for m in r.TEST_SUMMARY_RE.finditer(combined)]
        total_tests = sum(test_counts)
        log_failures = r.FAIL_LINE_RE.findall(combined)
        install_passed = rc == 0 and not log_failures and total_tests >= 1
        results.append(
            r.GateResult(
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
            rc_u, dur_u, out_u, err_u = r._run_cmd(
                upgrade_cmd, cwd=root, timeout=240, extra_env=docker_env
            )
            up_combined = f"{out_u}\n{err_u}"
            up_failures = r.FAIL_LINE_RE.findall(up_combined)
            results.append(
                r.GateResult(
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
            drop_rc, drop_dur, drop_out, drop_err = r._run_cmd(drop_cmd, cwd=root, timeout=30)
            results.append(
                r.GateResult(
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
        rc_c, _, out_c, _ = r._run_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=repo_root, timeout=5)
        if rc_c == 0 and out_c.strip():
            commit = out_c.strip()
        rc_s, _, out_s, _ = r._run_cmd(["git", "status", "--porcelain"], cwd=repo_root, timeout=5)
        if rc_s == 0:
            dirty = bool(out_s.strip())
    except (OSError, subprocess.SubprocessError):
        dirty = False
    return commit, dirty


def _resolve_stage2_status(gate_results: list[r.GateResult]) -> str:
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
    gate_results: list[r.GateResult],
    *,
    repo_root: Path | None = None,
) -> tuple[Path, Path]:
    """Persist structured JSON and Markdown evidence bundle under .harness/evidence/."""
    root = (repo_root or r.get_repo_root()).resolve()
    evidence_dir = root / ".harness" / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now(UTC)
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
