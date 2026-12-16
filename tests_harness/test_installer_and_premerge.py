"""Tests for Harness installer/updater, 3-way conflict staging, and premerge CLI."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

from harness.cli import (
    _cmd_premerge,
    _ensure_utf8_stdio,
    _print_gate_results,
    build_parser,
)
from harness.hooks.post_edit_lint import _run_odl_inner_loop
from harness.installer import (
    HARNESS_BEGIN,
    HARNESS_END,
    InstallOptions,
    install_or_update,
)
from harness.runner import TEST_SUMMARY_RE, GateResult

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_mini_source(src: Path) -> None:
    (src / "harness").mkdir(parents=True)
    (src / "scripts").mkdir(parents=True)
    (src / "AGENTS.md").write_text(
        "# Repo\n\n"
        f"{HARNESS_BEGIN}\n"
        "Upstream rule v1\n"
        f"{HARNESS_END}\n",
        encoding="utf-8",
    )
    (src / "harness" / "core.py").write_text("VAL = 1\n", encoding="utf-8")
    (src / "scripts" / "harness-install-files.txt").write_text(
        "AGENTS.md\n"
        "harness/core.py\n"
        "scripts/harness-install-files.txt\n",
        encoding="utf-8",
    )


def test_install_and_idempotent_update(tmp_path: Path) -> None:
    """Fresh install writes provenance and second run is completely unchanged."""
    src = tmp_path / "src"
    dst = tmp_path / "consumer"
    _make_mini_source(src)

    dry = install_or_update(
        src, dst, opts=InstallOptions(mode="merge", dry_run=True)
    )
    assert dry.ok is True
    assert not (dst / "AGENTS.md").exists()
    assert len(dry.added) == 3

    res1 = install_or_update(src, dst, opts=InstallOptions(mode="merge"))
    assert res1.ok is True
    assert set(res1.added) == {
        "AGENTS.md",
        "harness/core.py",
        "scripts/harness-install-files.txt",
    }
    assert (dst / ".harness-core" / "manifest.json").is_file()
    assert (dst / "01_base" / "community").is_dir()
    assert (dst / "01_base" / "enterprise").is_dir()
    assert (dst / "02_modules" / "apps").is_dir()
    assert (dst / "02_modules" / "custom").is_dir()

    res2 = install_or_update(
        src, dst, opts=InstallOptions(mode="merge", is_update=True)
    )
    assert res2.ok is True
    assert res2.added == []
    assert res2.updated == []
    assert len(res2.unchanged) == 3


def test_update_fast_forward_agents_merge_and_conflict_modes(tmp_path: Path) -> None:
    """Verify fast-forward, AGENTS.md block preservation, and merge/force conflicts."""
    src = tmp_path / "src"
    dst = tmp_path / "consumer"
    _make_mini_source(src)
    install_or_update(src, dst, opts=InstallOptions(mode="merge"))

    # Consumer customizes AGENTS.md outside managed markers and modifies harness/core.py
    (dst / "AGENTS.md").write_text(
        "# Consumer Prefix\n\n"
        f"{HARNESS_BEGIN}\nUpstream rule v1\n{HARNESS_END}\n\n"
        "## Consumer Notes\nKeep this section.\n",
        encoding="utf-8",
    )
    (dst / "harness" / "core.py").write_text("VAL = 'local_edit'\n", encoding="utf-8")

    # Upstream updates both AGENTS.md block and harness/core.py
    (src / "AGENTS.md").write_text(
        f"# Repo\n\n{HARNESS_BEGIN}\nUpstream rule v2\n{HARNESS_END}\n",
        encoding="utf-8",
    )
    (src / "harness" / "core.py").write_text("VAL = 2\n", encoding="utf-8")

    # Merge mode updates AGENTS.md safely while staging conflict for harness/core.py
    res_merge = install_or_update(
        src, dst, opts=InstallOptions(mode="merge", is_update=True)
    )
    assert res_merge.ok is False
    assert res_merge.conflicts == ["harness/core.py"]
    assert "AGENTS.md" in res_merge.updated
    merged_agents = (dst / "AGENTS.md").read_text(encoding="utf-8")
    assert "# Consumer Prefix" in merged_agents
    assert "Keep this section." in merged_agents
    assert "Upstream rule v2" in merged_agents
    assert (dst / "harness" / "core.py").read_text(encoding="utf-8") == (
        "VAL = 'local_edit'\n"
    )
    assert (
        dst / ".harness-core" / "incoming" / "harness" / "core.py"
    ).read_text(encoding="utf-8") == "VAL = 2\n"

    # Force mode backs up local edit and overwrites cleanly
    shutil.rmtree(dst / ".harness-core" / "incoming")
    res_force = install_or_update(
        src, dst, opts=InstallOptions(mode="force", is_update=True)
    )
    assert res_force.ok is True
    assert res_force.conflicts == []
    assert "harness/core.py" in res_force.backed_up
    assert (dst / "harness" / "core.py").read_text(encoding="utf-8") == "VAL = 2\n"
    backups = list((dst / ".harness-core" / "backups").rglob("core.py"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "VAL = 'local_edit'\n"


def test_real_repo_dry_run_install_and_cli_parsing(tmp_path: Path) -> None:
    """Real repo manifest dry-run installs cleanly and CLI parses new commands."""
    report = install_or_update(
        REPO_ROOT,
        tmp_path / "new_odoo_project",
        opts=InstallOptions(mode="merge", dry_run=True),
    )
    assert report.ok is True
    assert len(report.added) >= 30
    assert "harness/cli.py" in report.added
    assert not (tmp_path / "new_odoo_project").exists()

    parser = build_parser()
    ns_pre = parser.parse_args(["premerge", "--skip-tests", "--pr-base", "origin/main"])
    assert ns_pre.command == "premerge"
    assert ns_pre.skip_tests is True
    assert ns_pre.pr_base == "origin/main"

    ns_upd = parser.parse_args(
        ["update", str(tmp_path), "--mode", "force", "--dry-run"]
    )
    assert ns_upd.command == "update"
    assert ns_upd.mode == "force"
    assert ns_upd.dry_run is True


def test_print_gate_results_handles_unicode_on_cp1252_stream(monkeypatch) -> None:
    """Ensure _print_gate_results handles Unicode safely on cp1252 streams."""
    out_buf = io.BytesIO()
    err_buf = io.BytesIO()
    out_wrap = io.TextIOWrapper(out_buf, encoding="cp1252", errors="strict")
    err_wrap = io.TextIOWrapper(err_buf, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", out_wrap)
    monkeypatch.setattr(sys, "stderr", err_wrap)

    _print_gate_results(
        [
            GateResult(
                name="ruff",
                passed=False,
                duration_s=0.1,
                command=["ruff"],
                stdout="err: a \u2192 b \u2713",
                stderr="warn: x \u2192 y",
            )
        ]
    )
    out_wrap.flush()
    err_wrap.flush()

    assert "err: a" in out_buf.getvalue().decode("cp1252")
    assert "warn: x" in err_buf.getvalue().decode("cp1252")


def test_ensure_utf8_stdio_reconfigures_streams(monkeypatch) -> None:
    """Ensure _ensure_utf8_stdio sets UTF-8 with errors='replace' on stdio."""
    calls: list[dict[str, str]] = []

    class _DummyStream:
        def reconfigure(self, **kwargs: str) -> None:
            calls.append(kwargs)

    monkeypatch.setattr(sys, "stdout", _DummyStream())
    monkeypatch.setattr(sys, "stderr", _DummyStream())

    _ensure_utf8_stdio()
    assert calls == [
        {"encoding": "utf-8", "errors": "replace"},
        {"encoding": "utf-8", "errors": "replace"},
    ]


def test_premerge_sets_utf8_env_for_subprocesses(monkeypatch) -> None:
    """Ensure _cmd_premerge sets PYTHONUTF8=1 and PYTHONIOENCODING=utf-8."""
    recorded_envs: list[dict[str, str]] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        env = kwargs.get("env")
        assert isinstance(env, dict)
        recorded_envs.append(env)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok \u2192 done", stderr="")

    monkeypatch.setattr("harness.cli.subprocess.run", _fake_run)
    ns = build_parser().parse_args(["premerge", "--skip-tests", "--skip-lint"])
    rc = _cmd_premerge(ns)

    assert rc == 0
    assert len(recorded_envs) >= 4
    for env in recorded_envs:
        assert env.get("PYTHONUTF8") == "1"
        assert env.get("PYTHONIOENCODING") == "utf-8"


def test_runner_test_summary_regex_matches_odoo19_formats() -> None:
    """Verify TEST_SUMMARY_RE matches Odoo 19 post-tests/at-tests/tests summaries."""
    assert TEST_SUMMARY_RE.findall(
        "odoo.service.server: 3 post-tests in 18.39s, 437 queries"
    ) == ["3"]
    assert TEST_SUMMARY_RE.findall(
        "odoo.service.server: 2 at-tests in 0.42s, 10 queries"
    ) == ["2"]
    assert TEST_SUMMARY_RE.findall("odoo.service.server: 5 tests in 1.20s") == ["5"]
    assert TEST_SUMMARY_RE.findall("0 failed, 0 error(s) of 3 tests") == []


def test_odl_inner_loop_fail_open_and_doctor_json(monkeypatch, tmp_path: Path) -> None:
    """Verify _run_odl_inner_loop fail-open + command args, and doctor --json."""
    proc = subprocess.run(
        [sys.executable, "-m", "harness.cli", "doctor", "--json"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    payload = json.loads(proc.stdout)
    by_name = {c["name"]: c for c in payload["checks"]}
    assert "odl (inner-loop)" in by_name
    assert by_name["odl (inner-loop)"]["status"] == "OK"
    assert by_name["git"]["status"] == "OK"
    assert by_name["rg"]["status"] in {"OK", "INFO"}

    target = tmp_path / "demo.py"
    target.write_text("x = 1\n", encoding="utf-8")

    monkeypatch.setattr(
        "harness.hooks.post_edit_lint._resolve_odl_bin", lambda _r: None
    )
    assert _run_odl_inner_loop(target, tmp_path) is None

    seen_cmds: list[list[str]] = []

    def _fake_run(
        cmd: list[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        seen_cmds.append(cmd)
        return subprocess.CompletedProcess(
            cmd,
            1,
            stdout=f"{target}:1:1: E8101: sample (sample)",
            stderr="",
        )

    monkeypatch.setattr(
        "harness.hooks.post_edit_lint._resolve_odl_bin", lambda _r: "odl"
    )
    monkeypatch.setattr("harness.hooks.post_edit_lint.subprocess.run", _fake_run)
    res = _run_odl_inner_loop(target, REPO_ROOT)
    assert res is not None and res.startswith("[odl (inner-loop)]")
    assert seen_cmds and seen_cmds[0][:3] == ["odl", "check", "--version"]
