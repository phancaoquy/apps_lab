"""Focused security and validation tests for the host agy adapter."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "harness/plugins/paseo-slp/scripts"
sys.path.insert(0, str(SCRIPTS))

import agy_runtime as agy

BASE = "a" * 40
UNIT = "02_modules/custom/alpha"


def _config(
    tmp_path: Path, *, models: frozenset[str] = frozenset({"gemini-test"})
) -> agy.AgyHostConfig:
    executable = tmp_path / "agy.exe"
    executable.write_text("fake executable", encoding="utf-8")
    venv = tmp_path / ".venv"
    venv.mkdir()
    return agy.AgyHostConfig(executable, venv, models)


def _valid_assignment(**changes: object) -> dict[str, object]:
    return {
        "task_id": "T-AGY-01",
        "target_unit": "alpha",
        "unit_path": UNIT,
        "writable_paths": [UNIT],
        "adapter": "agy",
        "model": "gemini-test",
        "prompt": "Edit the assigned unit.",
        "base_commit": BASE,
        **changes,
    }


def test_agy_config_accepts_pinned_version_account_and_bounded_timeouts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = _config(tmp_path)
    account = "Signed in as test@example.invalid"
    monkeypatch.setattr(
        agy, "_git", lambda _root, *args: "" if args[0] == "ls-tree" else "commit"
    )

    def fake_run(
        args: list[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        stdout = "1.6.1\n" if args[-1] == "--version" else account + "\n"
        return subprocess.CompletedProcess(args, 0, stdout, "")

    monkeypatch.setattr(agy, "_run", fake_run)
    config = agy.AgyHostConfig(
        config.agy_executable,
        config.venv_dir,
        config.allowed_models,
        account_sha256=hashlib.sha256(account.encode()).hexdigest(),
    )
    identity = agy._validate_config(config, _valid_assignment(), tmp_path)
    assert identity == hashlib.sha256(account.encode()).hexdigest()

    for invalid in (
        agy.AgyHostConfig(config.agy_executable, config.venv_dir, frozenset()),
        agy.AgyHostConfig(
            config.agy_executable,
            config.venv_dir,
            config.allowed_models,
            timeout_seconds=90,
            print_timeout_seconds=90,
        ),
        agy.AgyHostConfig(
            config.agy_executable,
            config.venv_dir,
            config.allowed_models,
            agy_version="1.6.2",
        ),
    ):
        with pytest.raises(ValueError):
            agy._validate_config(invalid, _valid_assignment(), tmp_path)


def test_agy_rejects_account_drift_and_missing_headless_sign_in(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(
        agy, "_git", lambda _root, *args: "" if args[0] == "ls-tree" else "commit"
    )
    account_state = {"signed_in": True}

    def fake_run(
        args: list[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        if args[-1] == "--version":
            return subprocess.CompletedProcess(args, 0, "1.6.1\n", "")
        output = (
            "Signed in as other@example.invalid\n"
            if account_state["signed_in"]
            else "Not signed in\n"
        )
        return subprocess.CompletedProcess(args, 0, output, "")

    monkeypatch.setattr(agy, "_run", fake_run)
    config = agy.AgyHostConfig(
        config.agy_executable,
        config.venv_dir,
        config.allowed_models,
        account_sha256=hashlib.sha256(
            b"Signed in as expected@example.invalid"
        ).hexdigest(),
    )
    with pytest.raises(ValueError, match="account changed"):
        agy._validate_config(config, _valid_assignment(), tmp_path)
    account_state["signed_in"] = False
    with pytest.raises(ValueError, match="cached sign-in missing"):
        agy._validate_config(
            agy.AgyHostConfig(
                config.agy_executable, config.venv_dir, config.allowed_models
            ),
            _valid_assignment(),
            tmp_path,
        )


def test_agy_forbidden_assignment_is_rejected_before_worktree_creation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = _config(tmp_path)
    git_calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(agy, "_git", lambda *args: git_calls.append(args) or "commit")

    for field, value in (
        ("args", ["--dangerously-skip-permissions"]),
        ("model", "not-approved"),
        ("environment", {"AGY_API_KEY": "secret"}),
    ):
        with pytest.raises(ValueError):
            agy.run_agy_peer(tmp_path, config, _valid_assignment(**{field: value}))
    assert git_calls == []


def test_agy_trust_anchor_copy_is_hash_checked_and_rejects_symlinks(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    peer = tmp_path / "peer"
    anchors = {
        ".agents/hooks.json": b"{}\n",
        "harness/core/policies/core.cedar": b"policy\n",
        "harness/core/policies/core.cedarschema.json": b"{}\n",
        "harness/hooks/pre_tool_guard/__init__.py": b"# guard\n",
    }
    for rel, content in anchors.items():
        path = source / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    expected = agy._anchors(source)
    agy._copy_anchors(source, peer, expected)
    agy._check_anchors(peer, expected)

    (peer / "harness/core/policies/core.cedar").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="trust anchor mismatch"):
        agy._check_anchors(peer, expected)


@pytest.mark.parametrize(
    "relative",
    ["HARNESS_LOCK.sha256", "docs/06_project/approvals.jsonl", "harness/config.yaml"],
)
def test_agy_optional_trust_anchors_are_hashed_when_present(
    tmp_path: Path, relative: str
) -> None:
    source = tmp_path / "source"
    source.mkdir()
    required = {
        ".agents/hooks.json": b"{}\n",
        "harness/core/policies/core.cedar": b"policy\n",
        "harness/core/policies/core.cedarschema.json": b"{}\n",
        "harness/hooks/pre_tool_guard/__init__.py": b"# guard\n",
    }
    for name, content in required.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    optional = source / relative
    optional.parent.mkdir(parents=True, exist_ok=True)
    optional.write_bytes(b"anchor\n")

    assert relative in agy._anchors(source)


@pytest.mark.parametrize(
    "relative",
    ["HARNESS_LOCK.sha256", "docs/06_project/approvals.jsonl", "harness/config.yaml"],
)
def test_agy_optional_symlink_trust_anchor_is_rejected(
    tmp_path: Path, relative: str
) -> None:
    source = tmp_path / "source"
    source.mkdir()
    required = {
        ".agents/hooks.json": b"{}\n",
        "harness/core/policies/core.cedar": b"policy\n",
        "harness/core/policies/core.cedarschema.json": b"{}\n",
        "harness/hooks/pre_tool_guard/__init__.py": b"# guard\n",
    }
    for name, content in required.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    target = source / "target"
    target.write_text("anchor\n", encoding="utf-8")
    optional = source / relative
    optional.parent.mkdir(parents=True, exist_ok=True)
    try:
        optional.symlink_to(target)
    except OSError as exc:
        pytest.skip(f"symlinks unavailable: {exc}")

    with pytest.raises(ValueError, match="missing or linked trust anchor"):
        agy._anchors(source)


def test_agy_changed_paths_preserves_status_and_rename_paths(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "test@example.invalid"],
        check=True,
    )
    old = repo / "02_modules/old.py"
    old.parent.mkdir(parents=True)
    old.write_text("old\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-m", "base"],
        check=True,
        capture_output=True,
    )
    renamed = repo / "02_modules/new.py"
    old.rename(renamed)
    renamed.write_text("new content\n", encoding="utf-8")
    extra = repo / "02_modules/extra.py"
    extra.write_text("extra\n", encoding="utf-8")

    changed = agy._changed_paths(repo)

    assert changed == {"02_modules/new.py", "02_modules/old.py", "02_modules/extra.py"}


@pytest.mark.parametrize(
    ("status", "new_path", "old_path"),
    [
        ("R  ", "02_modules/new name.py", "02_modules/old name.py"),
        ("C  ", "02_modules/copied\\name.py", "02_modules/source\\path.py"),
    ],
)
def test_agy_changed_paths_parses_rename_and_copy_nul_records(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    new_path: str,
    old_path: str,
) -> None:
    raw = (
        " M 02_modules/modified file.py\0"
        + f"{status}{new_path}\0{old_path}\0"
    )
    monkeypatch.setattr(agy, "_git_raw", lambda *_args: raw)

    changed = agy._changed_paths(tmp_path)

    assert changed == {
        "02_modules/modified file.py",
        new_path.replace("\\", "/"),
        old_path.replace("\\", "/"),
    }


def test_agy_tool_audit_requires_one_matching_healthy_record_per_call(
    tmp_path: Path,
) -> None:
    peer = tmp_path / "peer"
    peer.mkdir()
    stream = "\n".join(
        json.dumps(event)
        for event in (
            {"event": "init", "init": {"tools": ["read_file", "write_file"]}},
            {
                "event": "step_update",
                "step_update": {
                    "step_index": 2,
                    "step_type": "tool",
                    "state": "ACTIVE",
                    "tool_name": "read_file",
                },
            },
            {
                "event": "step_update",
                "step_update": {
                    "step_index": 2,
                    "step_type": "tool",
                    "state": "DONE",
                    "tool_name": "read_file",
                },
            },
            {"event": "result", "result": {"response": "done"}},
        )
    )
    audit = tmp_path / "audit.jsonl"
    healthy = {
        "tool_name": "read_file",
        "decision": "allow",
        "reason": "allowed",
        "repo_root": str(peer.resolve()),
    }
    audit.write_text(json.dumps(healthy) + "\n", encoding="utf-8")
    assert agy.correlate_tool_audit(stream, audit, peer) == (
        ["read_file"],
        ["read_file", "write_file"],
        "done",
    )

    for bad_record in (
        {**healthy, "tool_name": "write_file"},
        {**healthy, "repo_root": str(tmp_path)},
        {**healthy, "reason": "audit write failed closed"},
        {**healthy, "decision": "deny"},
    ):
        audit.write_text(json.dumps(bad_record) + "\n", encoding="utf-8")
        with pytest.raises(ValueError):
            agy.correlate_tool_audit(stream, audit, peer)
    audit.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="count mismatch"):
        agy.correlate_tool_audit(stream, audit, peer)


def test_agy_handback_accepts_only_identical_exact_objects() -> None:
    expected = {
        "task_id": "T-AGY",
        "target_unit": "unit",
        "base_commit": "a" * 40,
    }
    wanted = {
        "schema_version": 1,
        **expected,
        "status": "PASS",
        "changed_files": ["02_modules/custom/unit/README.md"],
        "artifact_refs": [],
    }
    one = json.dumps(wanted)
    changed_set = set(wanted["changed_files"])
    assert agy._handoff_response(one + "\n" + one, expected, changed_set) == wanted
    with pytest.raises(ValueError, match="contract mismatch"):
        agy._handoff_response(one + '\n{"status":"PASS"}', expected, changed_set)


def test_agy_rejects_linked_or_aliased_base_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for tree in (
        "120000 blob a\t02_modules/custom/alpha/link.py\0",
        "100644 blob a\t02_modules/custom/alpha/../escape.py\0",
        "100644 blob a\tDocs/README.md\0"
        + "100644 blob b\tdocs/readme.md\0",
    ):
        monkeypatch.setattr(agy, "_git", lambda *_args, _t=tree: _t)
        with pytest.raises(ValueError, match="unsafe base path"):
            agy._check_base_tree(tmp_path, BASE)


def test_agy_hook_invocation_denies_errors_bad_json_and_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"mode": "exit"}

    def fake_run(*_args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        if calls["mode"] == "timeout":
            raise subprocess.TimeoutExpired("hook", kwargs["timeout"])
        stdout = "not-json" if calls["mode"] == "bad-json" else '{"decision":"allow"}'
        return subprocess.CompletedProcess(
            "hook", 7 if calls["mode"] == "exit" else 0, stdout, ""
        )

    monkeypatch.setattr(agy.subprocess, "run", fake_run)
    for mode in ("exit", "bad-json", "timeout"):
        calls["mode"] = mode
        with pytest.raises(ValueError):
            context = agy.HookContext("hook", tmp_path, {})
            agy._invoke_hook(context, "{}", timeout=1)


def test_hook_audit_write_failure_returns_deny(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from harness.hooks.pre_tool_guard import evaluate_pre_tool

    monkeypatch.setenv(
        "ODOO_HARNESS_HOOK_AUDIT_LOG", str(tmp_path / "missing" / "audit.jsonl")
    )
    result = evaluate_pre_tool({}, repo_root=tmp_path)
    assert result["decision"] == "deny"
    assert "audit log write failed closed" in result["reason"].lower()


def test_agy_environment_strips_inherited_secrets_and_sets_writable_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = _config(tmp_path)
    for key in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "GITHUB_TOKEN"):
        monkeypatch.setenv(key, "secret-value")
    env = agy._environment(tmp_path / "peer", config, tmp_path / "audit.jsonl", [UNIT])
    for key in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "GITHUB_TOKEN"):
        assert key not in env
    assert json.loads(env["ODOO_HARNESS_WRITABLE_PATHS"]) == [UNIT]
    assert env["ODOO_HARNESS_AGENT"] == "1"


def test_agy_rejects_missing_empty_or_escaping_writable_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = _config(tmp_path)
    git_calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(agy, "_git", lambda *args: git_calls.append(args) or "commit")
    for bad_paths in (
        None,
        [],
        ["02_modules/custom/other"],
        [f"{UNIT}/../other"],
        ["/abs/path"],
    ):
        assignment = _valid_assignment()
        if bad_paths is None:
            assignment.pop("writable_paths")
        else:
            assignment["writable_paths"] = bad_paths
        with pytest.raises(ValueError, match="writable"):
            agy.run_agy_peer(tmp_path, config, assignment)
    assert git_calls == []


def test_agy_requires_account_hash_pin_even_when_signed_in(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = _config(tmp_path)
    monkeypatch.setattr(
        agy, "_git", lambda _root, *args: "" if args[0] == "ls-tree" else "commit"
    )
    monkeypatch.setattr(
        agy,
        "_run",
        lambda args, **_kwargs: subprocess.CompletedProcess(
            args,
            0,
            "1.6.1\n"
            if args[-1] == "--version"
            else "Signed in as user@example.invalid\n",
            "",
        ),
    )
    with pytest.raises(ValueError, match="account changed"):
        agy._validate_config(config, _valid_assignment(), tmp_path)
