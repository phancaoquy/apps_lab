"""S3 AGY hook environment, Windows path, and audit regressions."""

from __future__ import annotations

import json
from pathlib import Path

from harness.hooks.pre_tool_guard import _repo_root, evaluate_pre_tool
from harness.hooks.pre_tool_guard.path_scope import GuardEnv, build_path_resource_attrs


def test_windows_casefold_keeps_posix_separator_for_readme_allowlist(
    tmp_path: Path,
) -> None:
    attrs, error = build_path_resource_attrs(
        "docs/README.md", GuardEnv(tmp_path, [], {}, {})
    )

    assert error is None
    assert attrs is not None
    assert attrs["path_zone"] == "repo_standards"


def test_hook_audit_logs_decision_and_resolved_repo_root(
    tmp_path: Path, monkeypatch
) -> None:
    audit = tmp_path / "audit.jsonl"
    monkeypatch.setenv("ODOO_HARNESS_HOOK_AUDIT_LOG", str(audit))
    monkeypatch.setenv("ODOO_HARNESS_AGENT", "1")
    payload = {"toolCall": {"name": "read_file", "args": {"Path": ".harness/secret"}}}

    result = evaluate_pre_tool(payload, repo_root=Path(__file__).resolve().parents[1])
    record = json.loads(audit.read_text(encoding="utf-8").splitlines()[0])

    assert result["decision"] == "deny"
    assert record["tool_name"] == "read_file"
    assert record["decision"] == "deny"
    assert record["repo_root"] == str(Path(__file__).resolve().parents[1])
    assert isinstance(record["pid"], int)
    assert record["timestamp"]


def test_hook_audit_write_failure_denies_allowed_request(
    tmp_path: Path, monkeypatch
) -> None:
    missing_log = tmp_path / "missing" / "audit.jsonl"
    monkeypatch.setenv("ODOO_HARNESS_HOOK_AUDIT_LOG", str(missing_log))
    monkeypatch.setenv("ODOO_HARNESS_AGENT", "1")

    result = evaluate_pre_tool(
        {"toolCall": {"name": "read_file", "args": {"Path": "docs/README.md"}}},
        repo_root=Path(__file__).resolve().parents[1],
    )

    assert result["decision"] == "deny"
    assert "audit log write failed closed" in result["reason"].lower()


def test_agent_cedar_dispatch_denies_unknown_tool(monkeypatch) -> None:
    monkeypatch.setenv("ODOO_HARNESS_AGENT", "1")

    result = evaluate_pre_tool(
        {"toolCall": {"name": "grep_search", "args": {"query": "docs"}}},
        repo_root=Path(__file__).resolve().parents[1],
    )

    assert result["decision"] == "deny"
    assert "unlisted" in result["reason"].lower()


def test_agent_environment_forces_cedar_even_if_disabled(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("ODOO_HARNESS_AGENT", "1")
    calls: list[str] = []
    monkeypatch.setattr(
        "harness.hooks.pre_tool_guard.evaluate_cedar_pre_tool",
        lambda *args, **kwargs: (
            calls.append("cedar") or {"decision": "deny", "reason": "test"}
        ),
    )
    monkeypatch.setattr(
        "harness.hooks.pre_tool_guard.evaluate_legacy_pre_tool",
        lambda *args, **kwargs: calls.append("legacy") or {"decision": "allow"},
    )

    result = evaluate_pre_tool({}, repo_root=tmp_path, enforce_cedar=False)

    assert result["decision"] == "deny"
    assert calls == ["cedar"]


def test_repo_root_prefers_detached_worktree_from_cwd(
    tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / "harness/core/policies").mkdir(parents=True)
    (tmp_path / "harness/core/policies/core.cedar").write_text("", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert _repo_root() == tmp_path.resolve()


def test_guard_hook_matches_all_tools_and_bootstraps_project_root() -> None:
    hooks_path = Path(__file__).resolve().parents[1] / ".agents/hooks.json"
    hooks = json.loads(hooks_path.read_text(encoding="utf-8"))
    guard = hooks["odoo-guardrails"]["PreToolUse"][0]
    command = guard["hooks"][0]["command"]

    assert guard["matcher"] == "write_file|edit_file|read_file|run_command|.*"
    assert "sys.path.insert(0," in command
    assert "harness.hooks.pre_tool_guard" in command


def test_writable_paths_narrows_write_scope_and_fails_closed(monkeypatch) -> None:
    root = Path(__file__).resolve().parents[1]
    unit = "02_modules/custom/anniversary_remind"
    allowed = f"{unit}/readme/USAGE.rst"
    sibling = f"{unit}/readme/OTHER.rst"
    monkeypatch.setenv("ODOO_HARNESS_AGENT", "1")
    monkeypatch.setenv("ODOO_HARNESS_WRITABLE_PATHS", json.dumps([allowed]))

    assert (
        evaluate_pre_tool(
            {"toolCall": {"name": "write_file", "args": {"Path": allowed}}},
            repo_root=root,
        )["decision"]
        == "allow"
    )
    assert (
        evaluate_pre_tool(
            {"toolCall": {"name": "write_file", "args": {"Path": sibling}}},
            repo_root=root,
        )["decision"]
        == "deny"
    )

    for bad_raw in ("not-json", json.dumps([]), json.dumps([f"{unit}/../escape.py"])):
        monkeypatch.setenv("ODOO_HARNESS_WRITABLE_PATHS", bad_raw)
        denied = evaluate_pre_tool(
            {"toolCall": {"name": "write_file", "args": {"Path": allowed}}},
            repo_root=root,
        )
        assert denied["decision"] == "deny"
        assert "writable_paths" in denied["reason"].lower()


def _make_sealed_copy(tmp_path: Path) -> Path:
    repo = Path(__file__).resolve().parents[1]
    sealed = tmp_path / "sealed"
    policies = sealed / "harness" / "core" / "policies"
    policies.mkdir(parents=True)
    for name in ("core.cedar", "core.cedarschema.json"):
        (policies / name).write_bytes(
            (repo / "harness" / "core" / "policies" / name).read_bytes()
        )
    (sealed / "HARNESS_LOCK.sha256").write_text("dummy\n", encoding="utf-8")
    return sealed


def _clear_worker_env(monkeypatch) -> None:
    for key in (
        "ODOO_HARNESS_AGENT",
        "ODOO_HARNESS_HOOK_AUDIT_LOG",
        "ODOO_HARNESS_WRITABLE_PATHS",
    ):
        monkeypatch.delenv(key, raising=False)


def test_interactive_sealed_allows_coordinator_and_subagent_tools(
    tmp_path: Path, monkeypatch
) -> None:
    from harness.hooks.pre_tool_guard.attr_dispatch import INTERACTIVE_COORDINATOR_TOOLS

    sealed = _make_sealed_copy(tmp_path)
    _clear_worker_env(monkeypatch)

    for tool in sorted(INTERACTIVE_COORDINATOR_TOOLS):
        res = evaluate_pre_tool(
            {"toolCall": {"name": tool, "args": {}}}, repo_root=sealed
        )
        assert res["decision"] == "allow", f"expected allow for {tool}: {res}"
    for required in (
        "invoke_subagent",
        "define_subagent",
        "manage_subagents",
        "send_message",
        "manage_task",
        "schedule",
        "run_workflow",
        "swarm",
    ):
        assert required in INTERACTIVE_COORDINATOR_TOOLS

    for tool in ("list_dir", "grep_search", "find_by_name"):
        assert (
            evaluate_pre_tool(
                {"toolCall": {"name": tool, "args": {}}}, repo_root=sealed
            )["decision"]
            == "deny"
        )
    assert (
        evaluate_pre_tool(
            {"toolCall": {"name": "call_mcp_tool", "args": "bad"}}, repo_root=sealed
        )["decision"]
        == "deny"
    )


def test_interactive_sealed_read_write_boundaries(tmp_path: Path, monkeypatch) -> None:
    sealed = _make_sealed_copy(tmp_path)
    locked_spec = sealed / "docs" / "02_specs" / "locked_u"
    locked_spec.mkdir(parents=True)
    (locked_spec / "approval_lock.json").write_text("{}", encoding="utf-8")
    _clear_worker_env(monkeypatch)

    for allowed_read in (
        "docs/06_project/STAGE3_OPEN.md",
        "docs/04_plans/active/plan.md",
        "docs/06_project/tasks.json",
        ".harness/evidence/r.json",
        ".harness/runs/r/report.json",
    ):
        res = evaluate_pre_tool(
            {"toolCall": {"name": "read_file", "args": {"Path": allowed_read}}},
            repo_root=sealed,
        )
        assert res["decision"] == "allow", f"read {allowed_read}: {res}"

    cred_path = str(Path.home() / ".dsh" / ".credentials.yaml")
    for denied_read in (
        ".harness/secret",
        "01_base/community/odoo/release.py",
        "02_modules/custom/a/tests/golden/x.json",
        "02_modules/custom/a/tests/ac/test_a.py",
        "../outside.py",
        cred_path,
    ):
        res = evaluate_pre_tool(
            {"toolCall": {"name": "read_file", "args": {"Path": denied_read}}},
            repo_root=sealed,
        )
        assert res["decision"] == "deny", f"expected deny read {denied_read}: {res}"

    for allowed_write in (
        "docs/06_project/STAGE3_OPEN.md",
        "docs/04_plans/active/plan.md",
        "docs/03_adr/ADR-0099-test.md",
        "02_modules/custom/demo/models/a.py",
    ):
        for tool in ("write_file", "edit_file"):
            res = evaluate_pre_tool(
                {"toolCall": {"name": tool, "args": {"Path": allowed_write}}},
                repo_root=sealed,
            )
            assert res["decision"] == "allow", f"{tool} {allowed_write}: {res}"

    for denied_write in (
        "harness/config.yaml",
        ".agents/hooks.json",
        "HARNESS_LOCK.sha256",
        "docs/06_project/approvals.jsonl",
        "docs/06_project/tasks.json",
        "docs/06_project/features.json",
        "docs/06_project/timeline.jsonl",
        "docs/00_raw_inputs/in.md",
        "01_base/community/a.py",
        ".harness/evidence/r.json",
        "../outside.py",
        "docs/02_specs/locked_u/locked_u.md",
    ):
        for tool in ("write_file", "edit_file"):
            res = evaluate_pre_tool(
                {"toolCall": {"name": tool, "args": {"Path": denied_write}}},
                repo_root=sealed,
            )
            assert res["decision"] == "deny", (
                f"expected deny {tool} {denied_write}: {res}"
            )


def test_interactive_sealed_command_boundaries(tmp_path: Path, monkeypatch) -> None:
    sealed = _make_sealed_copy(tmp_path)
    _clear_worker_env(monkeypatch)

    for allowed_cmd in (
        "uv run odoo-harness check-state && uv run odoo-harness check-memory",
        "uv run odoo-harness guard-freeze --strict-lock",
        "uv run odoo-harness render-status",
        "uv run odoo-harness task done T-027",
        'uv run odoo-harness log "msg"',
        "uv run pytest -q tests_harness/",
        "git status && git diff --stat",
        'git commit -m "x"',
        'git add docs/06_project/STAGE3_OPEN.md && git commit -m "docs: sync"',
    ):
        res = evaluate_pre_tool(
            {"toolCall": {"name": "run_command", "args": {"CommandLine": allowed_cmd}}},
            repo_root=sealed,
        )
        assert res["decision"] == "allow", f"expected allow cmd {allowed_cmd!r}: {res}"

    for denied_cmd in (
        "uv run odoo-harness approve task T-027",
        "uv run odoo-harness harness unlock",
        "uv run odoo-harness slp-fleet sync --apply",
        "git push",
        "git commit --no-verify",
        "rm -rf .",
        "Set-Content .ruff.toml x",
        "Get-Content 01_base/community/odoo/release.py",
    ):
        res = evaluate_pre_tool(
            {"toolCall": {"name": "run_command", "args": {"CommandLine": denied_cmd}}},
            repo_root=sealed,
        )
        assert res["decision"] == "deny", f"expected deny cmd {denied_cmd!r}: {res}"


def test_worker_and_fsm_sessions_deny_coordinator_subagents_docs_and_cli(
    tmp_path: Path, monkeypatch
) -> None:
    sealed = _make_sealed_copy(tmp_path)
    audit = tmp_path / "audit.jsonl"
    modes = (
        ("env_agent", {"ODOO_HARNESS_AGENT": "1"}, None, None),
        ("enforce_cedar", {}, True, None),
        ("fsm_ctx", {}, None, {"fsm_active": True, "state": "AADR04_EXEC_LOOP"}),
        ("audit_log", {"ODOO_HARNESS_HOOK_AUDIT_LOG": str(audit)}, None, None),
        (
            "writable_paths",
            {"ODOO_HARNESS_WRITABLE_PATHS": json.dumps(["02_modules/custom/a"])},
            None,
            None,
        ),
    )
    denied_tools = (
        "invoke_subagent",
        "define_subagent",
        "manage_subagents",
        "send_message",
        "run_workflow",
        "swarm",
        "call_mcp_tool",
        "search_web",
        "exit_plan_mode",
        "ask_question",
    )
    for label, env_map, enforce, fsm_ctx in modes:
        for key in (
            "ODOO_HARNESS_AGENT",
            "ODOO_HARNESS_HOOK_AUDIT_LOG",
            "ODOO_HARNESS_WRITABLE_PATHS",
        ):
            monkeypatch.delenv(key, raising=False)
        for key, val in env_map.items():
            monkeypatch.setenv(key, val)
        for tool in denied_tools:
            res = evaluate_pre_tool(
                {"toolCall": {"name": tool, "args": {}}},
                repo_root=sealed,
                enforce_cedar=enforce,
                fsm_context=fsm_ctx,
            )
            assert res["decision"] == "deny", f"{label}/{tool}: {res}"
            assert "unlisted or malformed" in res["reason"].lower()
        for tool in ("read_file", "write_file"):
            res = evaluate_pre_tool(
                {
                    "toolCall": {
                        "name": tool,
                        "args": {"Path": "docs/06_project/STAGE3_OPEN.md"},
                    }
                },
                repo_root=sealed,
                enforce_cedar=enforce,
                fsm_context=fsm_ctx,
            )
            assert res["decision"] == "deny", f"{label}/{tool} STAGE3_OPEN: {res}"
        for denied_cmd in ("uv run odoo-harness check-state", 'git commit -m "x"'):
            cmd_res = evaluate_pre_tool(
                {
                    "toolCall": {
                        "name": "run_command",
                        "args": {"CommandLine": denied_cmd},
                    }
                },
                repo_root=sealed,
                enforce_cedar=enforce,
                fsm_context=fsm_ctx,
            )
            assert cmd_res["decision"] == "deny", f"{label}/{denied_cmd}: {cmd_res}"


def test_shell_guard_blocks_global_git_flags_python_calls_and_continuations(
    tmp_path: Path,
) -> None:
    from harness.hooks.pre_tool_guard.interactive_guard import (
        _check_interactive_command,
    )
    from harness.hooks.pre_tool_guard.legacy_guard import (
        evaluate_legacy_pre_tool,
    )

    for command in (
        "git -C repo push origin main",
        "git --git-dir=/tmp/repo reset --hard HEAD",
        "git --no-pager clean -fd",
        "git -c core.pager=cat branch -D topic",
        "harness.cli approve task T-1",
        "python -c 'memory_lock.approve_artifact()'",
        "python -c 'unseal_harness()'",
        "git \\\npush origin main",
        "Add-Content HARNESS_LOCK.sha256 x",
        "command >> docs/06_project/approvals.jsonl",
    ):
        assert _check_interactive_command(command)["decision"] == "deny", command
        assert evaluate_legacy_pre_tool(
            {"toolCall": {"name": "run_command", "args": {"CommandLine": command}}},
            tmp_path,
        )["decision"] == "deny", command

    for command in (
        'git commit -m "message"',
        'git add docs/06_project/STAGE3_OPEN.md && git commit -m "sync"',
    ):
        assert _check_interactive_command(command)["decision"] == "allow", command


def test_legacy_payload_and_interactive_locked_requirement_guards(
    tmp_path: Path,
) -> None:
    from harness.hooks.pre_tool_guard.interactive_guard import (
        evaluate_interactive_sealed_pre_tool,
    )
    from harness.hooks.pre_tool_guard.legacy_guard import (
        evaluate_legacy_pre_tool,
    )

    assert evaluate_legacy_pre_tool({"toolCall": "bad"}, tmp_path)["decision"] == "deny"
    malformed = {"toolCall": {"name": "read_file", "args": []}}
    assert evaluate_legacy_pre_tool(malformed, tmp_path)["decision"] == "deny"
    for lock_name in ("approval_lock.json", "APPROVED.lock"):
        spec_dir = tmp_path / "docs" / "02_specs" / "sample"
        spec_dir.mkdir(parents=True, exist_ok=True)
        (spec_dir / lock_name).write_text("locked", encoding="utf-8")
        for path in (
            "docs/01_requirements/sample.md",
            "docs/02_specs/sample.md",
            "docs/02_specs/sample/sample.md",
        ):
            result = evaluate_interactive_sealed_pre_tool(
                {"toolCall": {"name": "write_file", "args": {"Path": path}}}, tmp_path
            )
            assert result["decision"] == "deny", path
        (spec_dir / lock_name).unlink()

    for command in (
        "Select-String 01_base/community/odoo/release.py",
        "sls tests/ac/test_secret.py",
    ):
        assert evaluate_interactive_sealed_pre_tool(
            {"toolCall": {"name": "run_command", "args": {"CommandLine": command}}},
            tmp_path,
        )["decision"] == "deny"
