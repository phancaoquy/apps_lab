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

    assert evaluate_pre_tool(
        {"toolCall": {"name": "write_file", "args": {"Path": allowed}}},
        repo_root=root,
    )["decision"] == "allow"
    assert evaluate_pre_tool(
        {"toolCall": {"name": "write_file", "args": {"Path": sibling}}},
        repo_root=root,
    )["decision"] == "deny"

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


def test_interactive_sealed_allows_narrow_coordinator_tools(
    tmp_path: Path, monkeypatch
) -> None:
    from harness.hooks.pre_tool_guard.attr_dispatch import INTERACTIVE_COORDINATOR_TOOLS

    sealed = _make_sealed_copy(tmp_path)
    for key in (
        "ODOO_HARNESS_AGENT",
        "ODOO_HARNESS_HOOK_AUDIT_LOG",
        "ODOO_HARNESS_WRITABLE_PATHS",
    ):
        monkeypatch.delenv(key, raising=False)

    for tool in sorted(INTERACTIVE_COORDINATOR_TOOLS):
        res = evaluate_pre_tool(
            {"toolCall": {"name": tool, "args": {}}}, repo_root=sealed
        )
        assert res["decision"] == "allow", f"expected allow for {tool}: {res}"

    for tool in ("list_dir", "grep_search", "find_by_name"):
        res = evaluate_pre_tool(
            {"toolCall": {"name": tool, "args": {}}}, repo_root=sealed
        )
        assert res["decision"] == "deny"

    assert (
        evaluate_pre_tool(
            {"toolCall": {"name": "read_file", "args": {"Path": ".harness/secret"}}},
            repo_root=sealed,
        )["decision"]
        == "deny"
    )
    assert (
        evaluate_pre_tool(
            {
                "toolCall": {
                    "name": "write_file",
                    "args": {"Path": "harness/config.yaml"},
                }
            },
            repo_root=sealed,
        )["decision"]
        == "deny"
    )
    assert (
        evaluate_pre_tool(
            {"toolCall": {"name": "call_mcp_tool", "args": "bad"}}, repo_root=sealed
        )["decision"]
        == "deny"
    )


def test_worker_and_fsm_sessions_deny_coordinator_tools(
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
    for label, env_map, enforce, fsm_ctx in modes:
        for key in (
            "ODOO_HARNESS_AGENT",
            "ODOO_HARNESS_HOOK_AUDIT_LOG",
            "ODOO_HARNESS_WRITABLE_PATHS",
        ):
            monkeypatch.delenv(key, raising=False)
        for key, val in env_map.items():
            monkeypatch.setenv(key, val)
        for tool in ("call_mcp_tool", "search_web", "exit_plan_mode", "ask_question"):
            res = evaluate_pre_tool(
                {"toolCall": {"name": tool, "args": {}}},
                repo_root=sealed,
                enforce_cedar=enforce,
                fsm_context=fsm_ctx,
            )
            assert res["decision"] == "deny", f"{label}/{tool}: {res}"
            assert "unlisted or malformed" in res["reason"].lower()
