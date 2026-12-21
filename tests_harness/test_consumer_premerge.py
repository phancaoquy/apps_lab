"""Consumer premerge scope and shared JavaScript tool regressions."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from harness import cli, runner


@pytest.mark.parametrize("has_tests", [False, True])
@pytest.mark.parametrize("has_arch", [False, True])
@pytest.mark.parametrize("has_formal_tools", [False, True])
def test_premerge_runs_only_available_central_gates(
    tmp_path,
    monkeypatch,
    capsys,
    has_tests,
    has_arch,
    has_formal_tools,
):
    if has_tests:
        (tmp_path / "tests_harness").mkdir()
    if has_arch:
        diagram = tmp_path / "docs/05_workflows/agentic_arch/03_orchestrator_fsm.mmd"
        diagram.parent.mkdir(parents=True)
        diagram.write_text("stateDiagram-v2\n", encoding="utf-8")
    commands = []

    def run(cmd, **kwargs):
        commands.append(cmd)
        assert kwargs["cwd"] == str(tmp_path)
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr(cli, "get_repo_root", lambda: tmp_path)
    monkeypatch.setattr(cli, "find_venv_bin", lambda name, root: name)
    monkeypatch.setattr(
        cli.shutil, "which", lambda name: name if has_formal_tools else None
    )
    monkeypatch.setattr(cli.subprocess, "run", run)
    args = cli.build_parser().parse_args(
        ["premerge", "--json", "--pr-base", "origin/main"]
    )
    assert cli._cmd_premerge(args) == 0
    result = json.loads(capsys.readouterr().out)
    names = [step["step"] for step in result["steps"]]
    assert ("pytest" in names) is has_tests
    assert ("validate-contract" in names) is has_arch
    assert ("verify-arch" in names) is (has_arch and has_formal_tools)
    assert ("verify-arch-z3" in names) is (has_arch and not has_formal_tools)
    assert {
        "doctor",
        "check-state",
        "check-memory",
        "guard-freeze",
        "lint",
        "check-loc-pr",
    } <= set(names)
    if has_tests:
        assert commands[0] == ["python", "-m", "pytest", "tests_harness/", "-v"]


def test_consumer_premerge_propagates_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_repo_root", lambda: tmp_path)
    monkeypatch.setattr(cli, "find_venv_bin", lambda name, root: name)
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(
            cmd, 1, stdout="failed", stderr=""
        ),
    )
    assert cli._cmd_premerge(cli.build_parser().parse_args(["premerge", "--json"])) == 1
    assert json.loads(capsys.readouterr().out)["passed"] is False


def test_node_tools_resolve_from_real_linked_worktree(tmp_path, monkeypatch):
    repo = tmp_path / "consumer"
    repo.mkdir()
    worktree = tmp_path / "detached"
    for args in (
        ["init", "-b", "main"],
        [
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "--allow-empty",
            "-m",
            "init",
        ],
        ["worktree", "add", "--detach", str(worktree), "HEAD"],
    ):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    tool = repo / "node_modules/.bin/eslint.cmd"
    tool.parent.mkdir(parents=True)
    tool.write_text("@echo off\n", encoding="utf-8")
    monkeypatch.setattr(runner, "_tool_root", lambda root: root)
    try:
        assert runner.find_node_bin("eslint", worktree) == str(tool)
        local = worktree / "node_modules/.bin/eslint.cmd"
        local.parent.mkdir(parents=True)
        local.write_text("@echo off\n", encoding="utf-8")
        assert runner.find_node_bin("eslint", worktree) == str(local)
    finally:
        subprocess.run(
            ["git", "-C", str(repo), "worktree", "remove", "--force", str(worktree)],
            check=True,
            capture_output=True,
        )


def test_node_tools_keep_path_fallback_on_git_timeout(tmp_path, monkeypatch):
    (tmp_path / ".git").write_text("gitdir: unavailable\n", encoding="utf-8")
    monkeypatch.setattr(runner, "_tool_root", lambda root: root)
    monkeypatch.setattr(runner.shutil, "which", lambda name: f"/tools/{name}")

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("git", 10)

    monkeypatch.setattr(runner.subprocess, "run", timeout)
    assert runner.find_node_bin("prettier", tmp_path) == "/tools/prettier"


def test_doctor_reports_missing_js_tools_without_weakening_gate(monkeypatch, capsys):
    root = Path(__file__).resolve().parents[1]
    monkeypatch.setattr(cli, "get_repo_root", lambda: root)
    monkeypatch.setattr(
        cli, "find_node_bin", lambda name, root: f"missing-harness-{name}"
    )
    assert cli._cmd_doctor(cli.build_parser().parse_args(["doctor", "--json"])) == 1
    checks = {row["name"]: row for row in json.loads(capsys.readouterr().out)["checks"]}
    for name in ("eslint", "prettier"):
        assert checks[name]["status"] == "FAIL"
        assert "npm install" in checks[name]["detail"]
