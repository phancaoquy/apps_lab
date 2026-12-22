"""Focused tests for agy scheduling and dispatch routing."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "harness/plugins/paseo-slp/scripts"
sys.path.insert(0, str(SCRIPTS))

import scheduler

BASE = "a" * 40


def _task(task_id: str, unit: str, adapter: str = "agy") -> dict:
    return {
        "task_id": task_id,
        "target_unit": unit,
        "unit_path": f"02_modules/custom/{unit}",
        "writable_paths": [f"02_modules/custom/{unit}"],
        "depends_on": [],
        "adapter": adapter,
        "model": "gemini-test",
        "prompt": "edit assigned unit",
    }


def test_agy_preview_keeps_two_peer_cap_and_disjoint_paths() -> None:
    request = {
        "base_commit": BASE,
        "max_parallel_agents": 2,
        "completed_tasks": [],
        "occupied_paths": [],
        "tasks": [_task("T-A", "alpha"), _task("T-B", "beta"), _task("T-C", "gamma")],
    }
    plan = scheduler.plan_schedule(request)
    assert [row["task_id"] for row in plan["assignments"]] == ["T-A", "T-B"]
    assert plan["pending"] == [{"task_id": "T-C", "reason": "peer_limit"}]
    assert plan["mode"] == "preview"


def test_agy_preview_rejects_command_overrides_before_scheduling() -> None:
    task = _task("T-A", "alpha")
    task["args"] = ["--dangerously-skip-permissions"]
    request = {
        "base_commit": BASE,
        "max_parallel_agents": 1,
        "completed_tasks": [],
        "occupied_paths": [],
        "tasks": [task],
    }
    with pytest.raises(ValueError, match="overrides"):
        scheduler.plan_schedule(request)


def test_agy_receipt_requires_pinned_version_and_hashes() -> None:
    assignment = _task("T-A", "alpha")
    receipt = {
        "status": "ACCEPTED",
        "task_id": "T-A",
        "target_unit": "alpha",
        "base_commit": BASE,
        "trusted_scoped_verify": "PASS",
        "agy_version": "1.6.1",
        "hooks_sha256": "b" * 64,
        "cedar_sha256": "c" * 64,
        "changed_files": ["02_modules/custom/alpha/models.py"],
    }
    assert scheduler._accepted_result(receipt, assignment, BASE)
    for field, value in (
        ("agy_version", "1.6.2"),
        ("hooks_sha256", "bad"),
        ("cedar_sha256", None),
    ):
        assert not scheduler._accepted_result(
            {**receipt, field: value}, assignment, BASE
        )


def test_codex_receipt_still_requires_worker_image_id() -> None:
    assignment = _task("T-C", "alpha", "codex")
    receipt = {
        "status": "ACCEPTED",
        "task_id": "T-C",
        "target_unit": "alpha",
        "base_commit": BASE,
        "trusted_scoped_verify": "PASS",
        "worker_image_id": "sha256:" + "d" * 64,
        "changed_files": ["02_modules/custom/alpha/models.py"],
    }
    assert scheduler._accepted_result(receipt, assignment, BASE)
    assert not scheduler._accepted_result(
        {key: value for key, value in receipt.items() if key != "worker_image_id"},
        assignment,
        BASE,
    )


def test_multi_adapter_schedule_routes_agy_and_keeps_opencode_disabled(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import run_peer

    calls = []
    monkeypatch.setattr(
        run_peer,
        "run_agy_peer",
        lambda path, config, assignment, search: (
            calls.append((config, assignment["adapter"])) or {"status": "ACCEPTED"}
        ),
        raising=False,
    )
    monkeypatch.setattr(
        scheduler,
        "run_schedule",
        lambda root, request, run_id, worker: worker(
            tmp_path, {**request["tasks"][0], "base_commit": BASE}
        ),
    )
    request = {
        "base_commit": BASE,
        "max_parallel_agents": 1,
        "completed_tasks": [],
        "occupied_paths": [],
        "tasks": [_task("T-A", "alpha")],
    }
    host = scheduler.MultiAdapterScheduleHost(None, None, lambda query: query, object())
    assert scheduler.run_multi_adapter_schedule(
        tmp_path, request, "test-agy", host
    ) == {"status": "ACCEPTED"}
    assert calls == [(host.agy, "agy")]
    request["tasks"][0]["adapter"] = "opencode"
    with pytest.raises(ValueError, match="adapter_disabled"):
        scheduler.run_multi_adapter_schedule(tmp_path, request, "test-opencode", host)


def test_agy_dispatch_routes_without_codex_manifest_and_rejects_overrides(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dispatch_cli

    request_path = tmp_path / "request.json"
    request = {
        "base_commit": BASE,
        "max_parallel_agents": 1,
        "completed_tasks": [],
        "occupied_paths": [],
        "tasks": [_task("T-A", "alpha")],
    }
    request_path.write_text(json.dumps(request), encoding="utf-8")
    captured = {}
    executable = tmp_path / "agy"
    executable.write_text("", encoding="utf-8")
    monkeypatch.setattr(
        dispatch_cli, "make_code_search", lambda root: lambda query: query
    )
    monkeypatch.setattr(
        dispatch_cli, "_prepare_wsl_candidate_tmpdir", lambda root: None
    )
    monkeypatch.setattr(
        dispatch_cli,
        "run_multi_adapter_schedule",
        lambda root, req, run_id, host: captured.update(host=host) or {"status": "ok"},
    )
    missing_pin_args = dispatch_cli._build_parser().parse_args(
        [
            "run",
            str(request_path),
            "--run-id",
            "agy-no-pin",
            "--repo-root",
            str(tmp_path),
            "--agy-allowed-model",
            "gemini-test",
            "--agy-executable",
            str(executable),
        ]
    )
    with pytest.raises(ValueError, match="account hash pin"):
        dispatch_cli._run_dispatch(tmp_path, missing_pin_args)

    args = dispatch_cli._build_parser().parse_args(
        [
            "run",
            str(request_path),
            "--run-id",
            "agy-only",
            "--repo-root",
            str(tmp_path),
            "--agy-allowed-model",
            "gemini-test",
            "--agy-executable",
            str(executable),
            "--agy-account-sha256",
            "e" * 64,
        ]
    )
    assert dispatch_cli._run_dispatch(tmp_path, args) == {"status": "ok"}
    assert captured["host"].codex is None
    assert captured["host"].agy.allowed_models == frozenset({"gemini-test"})

    request["tasks"][0]["args"] = ["--dangerously-skip-permissions"]
    request_path.write_text(json.dumps(request), encoding="utf-8")
    with pytest.raises(ValueError, match="overrides"):
        dispatch_cli._run_dispatch(tmp_path, args)
