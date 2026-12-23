"""Phase 0 AADR-00 S2b verification tests for Core pre_tool_guard/ & AC-11."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from harness.core.plugin_loader import scan_core_imports

REPO_ROOT = Path(__file__).resolve().parents[1]


def _setup_sandbox_repo(tmp_path: Path, *, unit: str = "demo_mod", tier: str = "apps") -> Path:
    (tmp_path / "harness" / "core" / "policies").mkdir(parents=True, exist_ok=True)
    for fname in ("core.cedar", "core.cedarschema.json"):
        (tmp_path / "harness" / "core" / "policies" / fname).write_text(
            (REPO_ROOT / "harness" / "core" / "policies" / fname).read_text(encoding="utf-8"),
            encoding="utf-8",
            newline="\n",
        )
    (tmp_path / "harness" / "config.yaml").write_text(
        (REPO_ROOT / "harness" / "config.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
        newline="\n",
    )
    # Synthetic stack plugin registering unit_path_globs without hardcoding in Core
    plugin_dir = tmp_path / "harness" / "plugins" / "mock-stack"
    plugin_dir.mkdir(parents=True, exist_ok=True)
    (plugin_dir / "plugin.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "id": "mock-stack",
                "version": "1.0.0",
                "kind": "stack",
                "unit_path_globs": ["02_modules/apps/*", "02_modules/custom/*"],
                "repro_test_globs": ["tests/test_bug_*.py"],
            }
        ),
        encoding="utf-8",
    )
    # Enable mock-stack in config.yaml
    cfg_data = yaml.safe_load((tmp_path / "harness" / "config.yaml").read_text(encoding="utf-8"))
    cfg_data["enabled_plugins"] = ["mock-stack"]
    (tmp_path / "harness" / "config.yaml").write_text(yaml.safe_dump(cfg_data), encoding="utf-8", newline="\n")

    # Unit code + spec
    unit_dir = tmp_path / "02_modules" / tier / unit
    (unit_dir / "models").mkdir(parents=True, exist_ok=True)
    (unit_dir / "models" / "item.py").write_text("x = 1\n", encoding="utf-8")
    (unit_dir / "tests" / "golden").mkdir(parents=True, exist_ok=True)
    (unit_dir / "tests" / "golden" / "exp.json").write_text("{}\n", encoding="utf-8")
    (unit_dir / "tests" / "ac").mkdir(parents=True, exist_ok=True)
    (unit_dir / "tests" / "ac" / "test_ac01.py").write_text("assert True\n", encoding="utf-8")
    (unit_dir / "tests" / "test_item.py").write_text("def test_ok(): assert True\n", encoding="utf-8")
    (unit_dir / "tests" / "test_bug_01.py").write_text("def test_bug(): assert False\n", encoding="utf-8")

    # Sibling unit
    sib_dir = tmp_path / "02_modules" / tier / "other_mod" / "models"
    sib_dir.mkdir(parents=True, exist_ok=True)
    (sib_dir / "sib.py").write_text("y = 2\n", encoding="utf-8")

    # Spec + ac_contract
    spec_dir = tmp_path / "docs" / "02_specs" / unit
    spec_dir.mkdir(parents=True, exist_ok=True)
    (spec_dir / f"{unit}.md").write_text("# Spec\n", encoding="utf-8")
    (spec_dir / "ac_contract.json").write_text(
        json.dumps(
            {
                "unit": unit,
                "write_scope": {
                    "target_unit_path": f"02_modules/{tier}/{unit}",
                    "allowed_paths": [f"02_modules/{tier}/{unit}/**"],
                    "exclude_paths": [],
                },
            }
        ),
        encoding="utf-8",
    )
    (spec_dir / "approval_lock.json").write_text("{}\n", encoding="utf-8")
    (spec_dir / "approval_lock.json.sig").write_text("sig\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(
    "bad_cmd",
    [
        "pytest -k test_* 02_modules/apps/demo_mod/tests/test_item.py",
        "pytest -k foo[bar] 02_modules/apps/demo_mod/tests/test_item.py",
        "odoo-harness search *",
        "odoo-harness verify --scoped demo_mod --ac *",
        r"odoo-harness search \';id;echo'pwn'",
        'odoo-harness search ""',
        "odoo-harness search 'a\nb'",
        "odoo-harness status; whoami",
        "odoo-harness status && ls",
        "odoo-harness search `whoami`",
        "git diff --stat HEAD -- 02_modules/apps/demo_mod",
        "git diff --stat -- 02_modules/apps/demo_mod",
        "git status -- 02_modules/apps/demo_mod",
        "odoo-harness lint --mode=json 02_modules/apps/demo_mod",
        "odoo-harness debug start demo_mod",
        "uv run --quiet pytest 02_modules/apps/demo_mod/tests/test_item.py",
        "python -c 'print(1)'",
    ],
)
def test_ac11_run_command_negative_corpus_fails_closed(tmp_path: Path, bad_cmd: str) -> None:
    from harness.hooks.pre_tool_guard import evaluate_pre_tool

    root = _setup_sandbox_repo(tmp_path)
    ctx = {
        "fsm_active": True,
        "state": "AADR04_EXEC_LOOP",
        "hitl1_locked": True,
        "locked_target_unit": "demo_mod",
        "task_id": "T-1",
        "debug_gate_state": "NONE",
        "active_stage": {"allowed_skills": ["agentic-state-output"]},
    }
    res = evaluate_pre_tool(
        {"toolCall": {"name": "run_command", "args": {"CommandLine": bad_cmd}}},
        repo_root=root,
        enforce_cedar=True,
        fsm_context=ctx,
    )
    assert res["decision"] == "deny", f"Command must fail closed: {bad_cmd}"


@pytest.mark.parametrize(
    "bad_path",
    [
        r"\\?\C:\Windows\win.ini",
        r"\\.\PhysicalDrive0",
        "02_modules/apps/demo_mod/models/item.py:stream",
        "02_modules/apps/demo_mod/models/item.py.",
        "02_modules/apps/demo_mod/models/item.py ",
        ":(icase)02_modules/apps/demo_mod/tests/ac/test_ac01.py",
        r"02_modules\apps\demo_mod\TESTS\AC\test_ac01.py",
        "02_modules/apps/demo_mod/tests/golden/exp.json",
        "02_modules/apps/other_mod/models/sib.py",
        "../outside.py",
    ],
)
def test_ac11_ntfs_and_scope_paths_fail_closed(tmp_path: Path, bad_path: str) -> None:
    from harness.hooks.pre_tool_guard import evaluate_pre_tool

    root = _setup_sandbox_repo(tmp_path)
    ctx = {
        "fsm_active": True,
        "state": "AADR04_EXEC_LOOP",
        "hitl1_locked": True,
        "locked_target_unit": "demo_mod",
        "task_id": "T-1",
        "debug_gate_state": "NONE",
        "active_stage": {"allowed_skills": ["agentic-state-output"]},
    }
    res = evaluate_pre_tool(
        {"toolCall": {"name": "edit_file", "args": {"Path": bad_path}}},
        repo_root=root,
        enforce_cedar=True,
        fsm_context=ctx,
    )
    assert res["decision"] == "deny", f"Path must fail closed: {bad_path}"


def test_ac11_allowlisted_commands_classification_and_fail_closed_controls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from harness.hooks.pre_tool_guard import attr_dispatch, evaluate_pre_tool

    root = _setup_sandbox_repo(tmp_path)
    ctx = {
        "fsm_active": True,
        "state": "AADR04_EXEC_LOOP",
        "hitl1_locked": True,
        "locked_target_unit": "demo_mod",
        "task_id": "T-1",
        "debug_gate_state": "NONE",
        "active_stage": {"allowed_skills": ["agentic-state-output"]},
    }

    # Positive allowlisted paths & commands
    ok_cmd = evaluate_pre_tool(
        {
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "uv run odoo-harness verify --scoped demo_mod --format goal"},
            }
        },
        repo_root=root,
        enforce_cedar=True,
        fsm_context=ctx,
    )
    assert ok_cmd["decision"] == "allow", ok_cmd

    ok_diff = evaluate_pre_tool(
        {
            "toolCall": {
                "name": "run_command",
                "args": {
                    "CommandLine": "git diff --stat -- 02_modules/apps/demo_mod :!**/tests/golden/** :!**/tests/ac/**"
                },
            }
        },
        repo_root=root,
        enforce_cedar=True,
        fsm_context=ctx,
    )
    assert ok_diff["decision"] == "allow", ok_diff

    ok_edit = evaluate_pre_tool(
        {"toolCall": {"name": "edit_file", "args": {"Path": "02_modules/apps/demo_mod/models/item.py"}}},
        repo_root=root,
        enforce_cedar=True,
        fsm_context=ctx,
    )
    assert ok_edit["decision"] == "allow", ok_edit

    # Unlisted tool name -> fail-closed deny
    bad_tool = evaluate_pre_tool(
        {"toolCall": {"name": "delete_everything", "args": {}}},
        repo_root=root,
        enforce_cedar=True,
        fsm_context=ctx,
    )
    assert bad_tool["decision"] == "deny"

    # Simulated 50ms timeout -> fail-closed deny
    monkeypatch.setattr(attr_dispatch, "CEDAR_TIMEOUT_MS", 0)
    timed_out = evaluate_pre_tool(
        {"toolCall": {"name": "edit_file", "args": {"Path": "02_modules/apps/demo_mod/models/item.py"}}},
        repo_root=root,
        enforce_cedar=True,
        fsm_context=ctx,
    )
    assert timed_out["decision"] == "deny"

    # Plugin hook provider crash -> fail-closed deny
    monkeypatch.setattr(attr_dispatch, "CEDAR_TIMEOUT_MS", 50)
    monkeypatch.setattr(
        attr_dispatch,
        "_run_plugin_providers",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("provider boom")),
    )
    crashed = evaluate_pre_tool(
        {"toolCall": {"name": "edit_file", "args": {"Path": "02_modules/apps/demo_mod/models/item.py"}}},
        repo_root=root,
        enforce_cedar=True,
        fsm_context=ctx,
    )
    assert crashed["decision"] == "deny"
    assert scan_core_imports(REPO_ROOT) == []


def test_ac11_posix_case_folding_denylists_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from harness.hooks.pre_tool_guard import evaluate_pre_tool, path_scope

    monkeypatch.setattr(path_scope, "_default_case_insensitive", lambda: False)
    root = _setup_sandbox_repo(tmp_path)
    fsm_ctx = {
        "fsm_active": True,
        "state": "AADR04_EXEC_LOOP",
        "hitl1_locked": True,
        "locked_target_unit": "demo_mod",
        "task_id": "T-1",
        "debug_gate_state": "NONE",
        "active_stage": {"allowed_skills": ["agentic-state-output"]},
    }
    for bad_path in (
        r"02_modules\apps\demo_mod\TESTS\AC\test_ac01.py",
        "02_modules/apps/demo_mod/TESTS/GOLDEN/exp.json",
        "HARNESS/cli.py",
    ):
        res = evaluate_pre_tool(
            {"toolCall": {"name": "edit_file", "args": {"Path": bad_path}}},
            repo_root=root,
            enforce_cedar=True,
            fsm_context=fsm_ctx,
        )
        assert res["decision"] == "deny", f"FSM edit must fail closed: {bad_path}"

    interactive_ctx = {"fsm_active": False}
    for bad_read in (
        "02_modules/apps/demo_mod/TESTS/AC/test_ac01.py",
        "02_modules/apps/demo_mod/TESTS/GOLDEN/exp.json",
    ):
        res = evaluate_pre_tool(
            {"toolCall": {"name": "read_file", "args": {"Path": bad_read}}},
            repo_root=root,
            enforce_cedar=True,
            fsm_context=interactive_ctx,
        )
        assert res["decision"] == "deny", f"Interactive read must fail closed: {bad_read}"

    assert (
        path_scope.match_glob(
            "02_modules/apps/demo_mod/Models/a.py",
            "02_modules/apps/demo_mod/models/**",
        )
        is False
    )


def test_default_fsm_ctx_locks_on_unsigned_or_legacy_approval(tmp_path: Path) -> None:
    from harness.hooks.pre_tool_guard.attr_dispatch import _default_fsm_ctx

    spec = tmp_path / "docs" / "02_specs" / "demo_mod"
    spec.mkdir(parents=True)
    (spec / "approval_lock.json").write_text("{}", encoding="utf-8")
    assert _default_fsm_ctx(tmp_path, "demo_mod")["hitl1_locked"] is True
    (spec / "approval_lock.json").unlink()
    (spec / "APPROVED.lock").write_text("locked", encoding="utf-8")
    assert _default_fsm_ctx(tmp_path, "demo_mod")["hitl1_locked"] is True


def test_plugin_provider_cannot_override_core_context_or_outlive_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from harness.core.plugin_loader import Handler, Plugin
    from harness.hooks.pre_tool_guard import attr_dispatch

    plugin = Plugin("test-provider", Path("."), {})
    handler = Handler("test-provider", "PreToolUse", "provider.py:provide", 0, None)
    monkeypatch.setattr(attr_dispatch, "ordered_handlers", lambda *_: [handler])
    monkeypatch.setattr(
        attr_dispatch,
        "_resolve_provider_fn",
        lambda *_: lambda _event: {"context": {"fsm_active": True}},
    )
    with pytest.raises(RuntimeError, match="Core context override"):
        attr_dispatch._run_plugin_providers(
            [plugin], {}, frozenset(), frozenset({"fsm_active"})
        )
    with pytest.raises(RuntimeError, match="exceeded 50ms budget"):
        attr_dispatch._run_plugin_providers([plugin], {}, frozenset(), start_ns=0)


def test_assigned_writable_paths_constrain_scoped_command_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from harness.core.plugin_loader import Plugin
    from harness.hooks.pre_tool_guard import run_command_parser as parser

    root = _setup_sandbox_repo(tmp_path)
    context = {
        "repo_root": root,
        "plugins": [Plugin("p", root, {})],
        "fsm_ctx": {"locked_target_unit": "demo_mod"},
        "unit_targets": {"demo_mod": "02_modules/apps/demo_mod"},
        "forbidden": [],
    }
    rule = {
        "scoped_mutating": True,
        "allow_paths": ["02_modules/apps/demo_mod/**"],
        "mutating_paths": ["02_modules/apps/demo_mod/**"],
    }
    monkeypatch.setenv("ODOO_HARNESS_WRITABLE_PATHS", '["02_modules/apps/demo_mod/models"]')
    assert parser._validate_rule_paths(
        ["02_modules/apps/demo_mod/models/item.py"], rule, "demo_mod", context
    )[1]
    assert not parser._validate_rule_paths(
        ["02_modules/apps/demo_mod/tests/test_item.py"], rule, "demo_mod", context
    )[1]
    monkeypatch.setenv("ODOO_HARNESS_WRITABLE_PATHS", "not-json")
    paths_ok, eff_ok, _ = parser._validate_rule_paths(
        ["02_modules/apps/demo_mod/models/item.py"], rule, "demo_mod", context
    )
    assert not paths_ok and not eff_ok

    no_path_rule = {
        "cmd": "custom",
        "allow_subcommand": ["run"],
        "scoped_mutating": True,
        "mutating_paths": ["02_modules/apps/demo_mod"],
    }
    monkeypatch.setenv("ODOO_HARNESS_WRITABLE_PATHS", '["02_modules/apps/demo_mod"]')
    attrs = parser._match_rule("custom", ["run"], no_path_rule, context)
    assert attrs is not None and attrs["in_effective_write_scope"] is True
    no_path_rule["mutating_paths"] = ["02_modules/apps/other_mod/**"]
    attrs = parser._match_rule("custom", ["run"], no_path_rule, context)
    assert attrs is not None and attrs["in_effective_write_scope"] is False
