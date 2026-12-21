"""Public Stage 3 scheduler behavior from the accepted T-026 contract."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest
import yaml

SCRIPTS = Path(__file__).resolve().parents[1] / "harness/plugins/paseo-slp/scripts"
sys.path.insert(0, str(SCRIPTS))

from scheduler import (
    CodexScheduleHost,
    _schedule_lock,
    main,
    plan_schedule,
    recover_schedule,
    run_codex_schedule,
    run_schedule,
)

BASE = "a" * 40


def _task(task_id: str, unit: str, *, depends_on: list[str] | None = None) -> dict:
    return {
        "task_id": task_id,
        "target_unit": unit,
        "unit_path": f"02_modules/custom/{unit}",
        "writable_paths": [f"02_modules/custom/{unit}"],
        "depends_on": depends_on or [],
        "adapter": "codex",
        "model": "gpt-5",
        "prompt": "Edit the assigned unit",
    }


def test_preview_is_deterministic_and_holds_dependency_overlap_and_capacity() -> None:
    request = {
        "base_commit": BASE,
        "max_parallel_agents": 2,
        "completed_tasks": [],
        "occupied_paths": [],
        "tasks": [
            _task("T-4", "delta"),
            _task("T-3", "gamma", depends_on=["T-1"]),
            _task("T-2", "alpha"),
            _task("T-1", "alpha"),
        ],
    }
    first = plan_schedule(request)
    second = plan_schedule({**request, "tasks": list(reversed(request["tasks"]))})
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert [row["task_id"] for row in first["assignments"]] == ["T-1", "T-4"]
    assert first["pending"] == [
        {"task_id": "T-2", "reason": "scope_overlap"},
        {"task_id": "T-3", "reason": "dependency_pending", "waiting_for": ["T-1"]},
    ]


def test_preview_rejects_more_than_two_peers_and_unsupported_adapter() -> None:
    request = {
        "base_commit": BASE,
        "max_parallel_agents": 3,
        "completed_tasks": [],
        "occupied_paths": [],
        "tasks": [_task("T-1", "alpha")],
    }
    with pytest.raises(ValueError, match="two"):
        plan_schedule(request)
    request["max_parallel_agents"] = 2
    request["tasks"][0]["adapter"] = "claude"
    assert plan_schedule(request)["pending"] == [
        {"task_id": "T-1", "reason": "adapter_unsupported"}
    ]


@pytest.mark.parametrize("completed_opencode", [False, True])
def test_opencode_blocks_whole_request_before_any_run_state(
    tmp_path: Path, completed_opencode: bool,
) -> None:
    opencode = {**_task("T-O", "beta"), "adapter": "opencode"}
    request = {
        "base_commit": BASE, "max_parallel_agents": 2,
        "completed_tasks": ["T-O"] if completed_opencode else [],
        "occupied_paths": [],
        "tasks": [_task("T-C", "alpha"), opencode],
    }
    with pytest.raises(ValueError, match="adapter_disabled"):
        plan_schedule(request)

    called = []

    def worker(_worktree: Path, _assignment: dict) -> dict:
        called.append(True)
        return {}

    with pytest.raises(ValueError, match="adapter_disabled"):
        run_schedule(tmp_path, request, "mixed-run", worker)
    assert called == []
    assert not (tmp_path / ".harness").exists()


def test_preview_holds_occupied_scope() -> None:
    request = {
        "base_commit": BASE, "max_parallel_agents": 2,
        "completed_tasks": [], "occupied_paths": ["02_modules/custom/alpha/models"],
        "tasks": [_task("T-1", "alpha"), _task("T-2", "beta")],
    }
    plan = plan_schedule(request)
    assert [row["task_id"] for row in plan["assignments"]] == ["T-2"]
    assert plan["pending"] == [{"task_id": "T-1", "reason": "scope_overlap"}]


def test_cli_preview_does_not_create_worktrees_or_state(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    request = {
        "base_commit": BASE, "max_parallel_agents": 2,
        "completed_tasks": [], "occupied_paths": [], "tasks": [_task("T-1", "alpha")],
    }
    path = tmp_path / "request.json"
    path.write_text(json.dumps(request), encoding="utf-8")
    before = sorted(item.name for item in tmp_path.iterdir())
    assert main([str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["assignments"][0]["task_id"] == "T-1"
    assert sorted(item.name for item in tmp_path.iterdir()) == before


def test_run_uses_pinned_separate_worktrees_and_queues_only_verified_results(tmp_path: Path) -> None:
    source = Path(__file__).resolve().parents[1]
    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "--shared", str(source), str(repo)], check=True, capture_output=True)
    base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    config_path = repo / "harness/config.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config["stage2"]["enabled"] = False
    config["outer_loop"] = {"enabled": True, "max_parallel_agents": 2}
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    request = {
        "base_commit": base,
        "max_parallel_agents": 2,
        "completed_tasks": [],
        "occupied_paths": [],
        "tasks": [_task("T-1", "alpha"), _task("T-2", "beta")],
    }
    seen: dict[str, Path] = {}
    both_started = threading.Barrier(2)

    def worker(worktree: Path, assignment: dict) -> dict:
        seen[assignment["task_id"]] = worktree
        assert subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=worktree, text=True).strip() == base
        both_started.wait(timeout=10)
        changed = worktree / assignment["unit_path"] / "models.py"
        changed.parent.mkdir(parents=True, exist_ok=True)
        changed.write_text("VALUE = 1\n", encoding="utf-8")
        return {
            "status": "ACCEPTED" if assignment["task_id"] == "T-1" else "REJECTED",
            "task_id": assignment["task_id"],
            "target_unit": assignment["target_unit"],
            "base_commit": base,
            "changed_files": [assignment["unit_path"] + "/models.py"],
            "trusted_scoped_verify": "PASS",
            "worker_image_id": "sha256:" + "b" * 64,
        }

    report = run_schedule(repo, request, "proof-run", worker)
    assert len(seen) == 2 and seen["T-1"] != seen["T-2"]
    assert [row["task_id"] for row in report["merge_queue"]] == ["T-1"]
    assert report["results"]["T-2"]["status"] == "REJECTED"
    assert (repo / ".harness/runs/proof-run/report.json").is_file()
    assert (seen["T-1"] / "02_modules/custom/alpha/models.py").read_text() == "VALUE = 1\n"
    assert seen["T-2"].exists()
    assert report["results"]["T-2"]["cleanup"] == "manual_review"


def test_codex_binding_runs_two_peers_through_trusted_host(tmp_path: Path, monkeypatch) -> None:
    import run_peer

    source = Path(__file__).resolve().parents[1]
    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "--shared", str(source), str(repo)], check=True, capture_output=True)
    base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    config_path = repo / "harness/config.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config["stage2"]["enabled"] = False
    config["outer_loop"] = {"enabled": True, "max_parallel_agents": 2}
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    request = {
        "base_commit": base, "max_parallel_agents": 2,
        "completed_tasks": [], "occupied_paths": [],
        "tasks": [_task("T-1", "alpha"), _task("T-2", "beta")],
    }
    host_config = object()
    code_search = lambda query: query
    barrier = threading.Barrier(2)

    def fake_codex(worktree: Path, received_config, assignment: dict, received_search) -> dict:
        assert received_config is host_config
        assert received_search is code_search
        assert assignment["publish_to_worktree"] is True
        barrier.wait(timeout=10)
        changed = worktree / assignment["unit_path"] / "models.py"
        changed.parent.mkdir(parents=True, exist_ok=True)
        changed.write_text("VALUE = 1\n", encoding="utf-8")
        return {
            "status": "ACCEPTED", "task_id": assignment["task_id"],
            "target_unit": assignment["target_unit"], "base_commit": base,
            "changed_files": [assignment["unit_path"] + "/models.py"],
            "trusted_scoped_verify": "PASS", "worker_image_id": "sha256:" + "b" * 64,
        }

    monkeypatch.setattr(run_peer, "run_codex_peer", fake_codex)
    report = run_codex_schedule(repo, request, "bound-run", CodexScheduleHost(host_config, code_search))
    assert [item["task_id"] for item in report["merge_queue"]] == ["T-1", "T-2"]


@pytest.mark.parametrize("stage2_enabled", [False, True])
def test_run_refuses_live_dispatch_while_outer_loop_is_disabled(
    tmp_path: Path, stage2_enabled: bool,
) -> None:
    source = Path(__file__).resolve().parents[1]
    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "--shared", str(source), str(repo)], check=True, capture_output=True)
    base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    config_path = repo / "harness/config.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config["stage2"]["enabled"] = stage2_enabled
    config["outer_loop"] = {"enabled": False, "max_parallel_agents": 2}
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    request = {
        "base_commit": base, "max_parallel_agents": 2,
        "completed_tasks": [], "occupied_paths": [], "tasks": [_task("T-1", "alpha")],
    }
    with pytest.raises(ValueError, match="outer_loop"):
        run_schedule(repo, request, "blocked-run", lambda _root, _task: None)
    assert not (repo / ".harness/runs/blocked-run").exists()


def test_live_run_rejects_existing_scheduler_claim(tmp_path: Path) -> None:
    source = Path(__file__).resolve().parents[1]
    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "--shared", str(source), str(repo)], check=True, capture_output=True)
    base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    config_path = repo / "harness/config.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config["stage2"]["enabled"] = False
    config["outer_loop"] = {"enabled": True, "max_parallel_agents": 2}
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    runs = repo / ".harness/runs"
    runs.mkdir(parents=True)
    (runs / ".t026-scheduler.lock").write_text("stale marker\n", encoding="utf-8")
    request = {
        "base_commit": base, "max_parallel_agents": 2,
        "completed_tasks": [], "occupied_paths": [], "tasks": [_task("T-1", "alpha")],
    }
    with _schedule_lock(repo), pytest.raises(ValueError, match="another scheduler"):
        run_schedule(repo, request, "blocked-run", lambda _root, _task: None)
    assert not (runs / "blocked-run").exists()


def test_live_run_rejects_linked_state_parent(tmp_path: Path) -> None:
    source = Path(__file__).resolve().parents[1]
    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "--shared", str(source), str(repo)], check=True, capture_output=True)
    base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    config_path = repo / "harness/config.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config["stage2"]["enabled"] = False
    config["outer_loop"] = {"enabled": True, "max_parallel_agents": 2}
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (repo / ".harness").symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlink privilege unavailable: {exc}")
    request = {
        "base_commit": base, "max_parallel_agents": 2,
        "completed_tasks": [], "occupied_paths": [], "tasks": [_task("T-1", "alpha")],
    }
    with pytest.raises(ValueError, match="linked"):
        run_schedule(repo, request, "blocked-run", lambda _root, _task: None)
    assert not (outside / "runs").exists()


def test_recovery_preserves_accepted_and_marks_unknown_for_review(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    run = root / ".harness/runs/interrupted"
    run.mkdir(parents=True)
    accepted = run / "worktrees/T-1"
    unknown = run / "worktrees/T-2"
    accepted.mkdir(parents=True)
    unknown.mkdir()
    report = {
        "status": "RUNNING", "base_commit": BASE, "pending": [],
        "created_worktrees": {"T-1": str(accepted), "T-2": str(unknown)},
        "results": {"T-1": {"status": "ACCEPTED"}},
        "merge_queue": [{"task_id": "T-1", "merge_owner": "human"}],
    }
    (run / "report.json").write_text(json.dumps(report), encoding="utf-8")
    (run.parent / ".t026-scheduler.lock").write_bytes(b"\0")
    recovered = recover_schedule(root, "interrupted")
    assert recovered["results"]["T-1"] == {"status": "ACCEPTED"}
    assert recovered["results"]["T-2"] == {"status": "INTERRUPTED", "reason": "manual_review"}
    assert accepted.is_dir() and unknown.is_dir()
    assert recovered["merge_queue"] == report["merge_queue"]


@pytest.mark.parametrize("bad_field,bad_value", [
    ("task_id", "T-stale"),
    ("base_commit", "c" * 40),
    ("target_unit", "other"),
    ("trusted_scoped_verify", "FAIL"),
    ("changed_files", ["02_modules/custom/other/models.py"]),
])
def test_bad_handback_never_enters_queue(tmp_path: Path, bad_field: str, bad_value: object) -> None:
    source = Path(__file__).resolve().parents[1]
    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "--shared", str(source), str(repo)], check=True, capture_output=True)
    base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    config_path = repo / "harness/config.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config["stage2"]["enabled"] = False
    config["outer_loop"] = {"enabled": True, "max_parallel_agents": 2}
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    request = {
        "base_commit": base, "max_parallel_agents": 2,
        "completed_tasks": [], "occupied_paths": [], "tasks": [_task("T-1", "alpha")],
    }

    def worker(worktree: Path, assignment: dict) -> dict:
        changed = worktree / assignment["unit_path"] / "models.py"
        changed.parent.mkdir(parents=True, exist_ok=True)
        changed.write_text("VALUE = 1\n", encoding="utf-8")
        result = {
            "status": "ACCEPTED", "task_id": assignment["task_id"],
            "target_unit": assignment["target_unit"], "base_commit": base,
            "changed_files": [assignment["unit_path"] + "/models.py"],
            "trusted_scoped_verify": "PASS", "worker_image_id": "sha256:" + "b" * 64,
        }
        result[bad_field] = bad_value
        return result

    report = run_schedule(repo, request, "bad-handback", worker)
    assert report["merge_queue"] == []
    assert report["results"]["T-1"] == {
        "status": "REJECTED", "reason": "unverified_handback", "cleanup": "manual_review",
    }


def test_dispatch_cli_status_recover_and_code_search_fallback(tmp_path: Path, monkeypatch) -> None:
    import dispatch_cli

    run_dir = tmp_path / ".harness/runs/demo-run"
    run_dir.mkdir(parents=True)
    report = {
        "status": "RUNNING", "base_commit": BASE, "pending": [],
        "created_worktrees": {}, "results": {}, "merge_queue": [],
    }
    (run_dir / "report.json").write_text(json.dumps(report), encoding="utf-8")
    assert dispatch_cli.read_run_status(tmp_path, "demo-run")["status"] == "RUNNING"
    assert dispatch_cli.main(["status", "demo-run", "--repo-root", str(tmp_path)]) == 0
    recovered = dispatch_cli.recover_schedule(tmp_path, "demo-run")
    assert recovered["status"] == "INTERRUPTED"

    base_py = tmp_path / "01_base/community/odoo/release.py"
    base_py.parent.mkdir(parents=True)
    base_py.write_text('# secret comment\n"""doc"""\ndef version():\n    return 19\n', encoding="utf-8")
    result = dispatch_cli._stdlib_search(
        tmp_path, {"mode": "code_stripped", "path": "01_base/community/odoo/release.py"},
    )
    assert result["strip_comments"] is True and result["strip_docstrings"] is True
    assert "secret comment" not in result["text"] and "doc" not in result["text"]
    outline = dispatch_cli._stdlib_search(
        tmp_path, {"mode": "ast_outline", "path": "01_base/community/odoo/release.py"},
    )
    assert "def version()" in outline["text"]
    with pytest.raises(ValueError, match="denied"):
        dispatch_cli._stdlib_search(tmp_path, {"mode": "code_stripped", "path": "harness/config.yaml"})


def test_run_codex_peer_passes_configured_proxy_limits_and_timeout(tmp_path: Path, monkeypatch) -> None:
    import host_proxy
    import run_peer

    source = tmp_path / "repo"
    source.mkdir()
    subprocess.run(["git", "init"], cwd=source, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=source, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=source, check=True)
    target = source / "02_modules/custom/alpha/__manifest__.py"
    target.parent.mkdir(parents=True)
    target.write_text("{}\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=source, check=True)
    subprocess.run(["git", "commit", "-m", "base"], cwd=source, check=True, capture_output=True)
    base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    captured: dict = {}

    class FakeAuth:
        def __init__(self, _path):
            pass

        def headers(self):
            return {"Authorization": "Bearer test", "ChatGPT-Account-Id": "acct"}

    class FakeServer:
        def __init__(self, _path, policy=None, *_args):
            if policy is not None:
                captured["limits"] = policy._limits

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def serve_forever(self):
            pass

        def shutdown(self):
            pass

    def fake_dispatch(_pin, peer, socket_dir, request, *, timeout_seconds):
        captured["timeout_seconds"] = timeout_seconds
        handback = {
            "schema_version": 1, "task_id": "T-1", "target_unit": "alpha",
            "base_commit": base, "status": "PASS", "changed_files": [], "artifact_refs": [],
        }
        (socket_dir.parent / "handback.json").write_text(json.dumps(handback), encoding="utf-8")
        return request["name"]

    monkeypatch.setattr(run_peer, "CodexSessionAuth", FakeAuth)
    monkeypatch.setattr(run_peer, "ProxyServer", FakeServer)
    monkeypatch.setattr(run_peer, "HostIPCServer", lambda *_args: FakeServer(None))
    monkeypatch.setattr(run_peer, "dispatch_worker", fake_dispatch)
    monkeypatch.setattr(run_peer, "accept_staged_handback", lambda *_args: "ACCEPTED")
    limits = host_proxy.ProxyLimits(25, 1024, 2048, 4096)
    cfg = run_peer.CodexHostConfig(
        {"worker_image_id": "sha256:" + "a" * 64,
         "worker_cli_spec": "@openai/codex@0.155.1"},
        tmp_path / "auth.json", limits, 123,
    )
    out = run_peer.run_codex_peer(
        source, cfg,
        {"task_id": "T-1", "target_unit": "alpha", "unit_path": "02_modules/custom/alpha",
         "base_commit": base, "model": "gpt-6-luna", "prompt": "hi"},
        lambda q: q,
    )
    assert out["status"] == "ACCEPTED"
    assert captured["limits"] == limits
    assert captured["timeout_seconds"] == 123


def test_codex_peer_rejects_opencode_pin_before_auth_or_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import run_peer

    def unexpected(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("disabled image reached Codex auth or staging")

    monkeypatch.setattr(run_peer, "CodexSessionAuth", unexpected)
    monkeypatch.setattr(run_peer, "_run_peer_common", unexpected)
    pin = {
        "adapter": "opencode", "worker_cli_spec": "opencode-ai@1.19.6",
        "worker_image_id": "sha256:" + "d" * 64,
    }
    config = run_peer.CodexHostConfig(pin, tmp_path / "missing-auth.json")
    with pytest.raises(ValueError, match="adapter_disabled"):
        run_peer.run_codex_peer(tmp_path, config, {}, lambda query: query)
    assert not (tmp_path / ".harness").exists()
