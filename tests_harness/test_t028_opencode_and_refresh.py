"""Tests for Stage 3 B1 (OpenCode OCI adapter) and B2 (Codex host session refresh)."""

from __future__ import annotations

import base64
import importlib.util
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "harness/plugins/paseo-slp/scripts"
WORKER = ROOT / "harness/plugins/paseo-slp/worker"
sys.path.insert(0, str(SCRIPTS))

import host_auth
import host_proxy
import oci_runtime
import scheduler


def _load_bridge_opencode():
    spec = importlib.util.spec_from_file_location("t028_bridge_opencode", WORKER / "bridge_opencode.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _jwt(exp: int) -> str:
    body = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    return f"hdr.{body}.sig"


def _write_codex_auth(path: Path, access: str, account: str = "acct-1") -> None:
    path.write_text(
        json.dumps({"auth_mode": "chatgpt", "tokens": {"access_token": access, "account_id": account}}),
        encoding="utf-8",
    )


def test_b2_codex_session_refresh_success_error_and_cooldown(tmp_path: Path) -> None:
    auth_file = tmp_path / "auth.json"
    expired = _jwt(1)
    fresh = _jwt(int(time.time()) + 3600)
    _write_codex_auth(auth_file, expired)
    calls: list[Path] = []

    def refresher(target: Path) -> None:
        calls.append(target)
        _write_codex_auth(target, fresh)

    source = host_auth.CodexSessionAuth(auth_file, refresher=refresher, refresh_cooldown_seconds=60)
    headers = source.headers()
    assert headers == {"Authorization": f"Bearer {fresh}", "ChatGPT-Account-Id": "acct-1"}
    assert calls == [auth_file]

    # Cooldown prevents immediate second refresh
    _write_codex_auth(auth_file, expired)
    with pytest.raises(ValueError, match="cooldown"):
        source.headers()
    assert len(calls) == 1

    # Account switch across refresh fails closed
    def switch_acct(target: Path) -> None:
        _write_codex_auth(target, fresh, account="acct-2")

    switcher = host_auth.CodexSessionAuth(auth_file, refresher=switch_acct, refresh_cooldown_seconds=0)
    with pytest.raises(ValueError, match="account changed"):
        switcher.headers()

    # Refresher failure fails closed
    _write_codex_auth(auth_file, expired)

    def broken(_target: Path) -> None:
        raise RuntimeError("cli failed")

    failing = host_auth.CodexSessionAuth(auth_file, refresher=broken, refresh_cooldown_seconds=0)
    with pytest.raises(ValueError, match="refresh failed"):
        failing.headers()

    # Still-expired token after refresh fails closed
    _write_codex_auth(auth_file, expired)
    noop = host_auth.CodexSessionAuth(auth_file, refresher=lambda _p: None, refresh_cooldown_seconds=0)
    with pytest.raises(ValueError, match="expired"):
        noop.headers()


def test_b2_codex_refresh_serializes_concurrent_callers(tmp_path: Path) -> None:
    auth_file = tmp_path / "auth.json"
    _write_codex_auth(auth_file, _jwt(1))
    fresh = _jwt(int(time.time()) + 3600)
    count = 0
    guard = threading.Lock()

    def refresher(target: Path) -> None:
        nonlocal count
        with guard:
            count += 1
        _write_codex_auth(target, fresh)

    source = host_auth.CodexSessionAuth(auth_file, refresher=refresher, refresh_cooldown_seconds=30)
    results: list[dict[str, str]] = []
    threads = [threading.Thread(target=lambda: results.append(source.headers())) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    assert count == 1
    assert len(results) == 4
    assert all(r["Authorization"] == f"Bearer {fresh}" for r in results)


def test_b2_make_codex_cli_refresher_validates_and_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="non-empty"):
        host_auth.make_codex_cli_refresher(())
    with pytest.raises(ValueError, match="positive"):
        host_auth.make_codex_cli_refresher(("codex", "login", "status"), timeout_seconds=0)
    seen: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        seen.append(cmd)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(host_auth.subprocess, "run", fake_run)
    fn = host_auth.make_codex_cli_refresher(("codex", "login", "status"), timeout_seconds=12)
    fn(tmp_path / "auth.json")
    assert seen == [["codex", "login", "status"]]


def test_b1_opencode_auth_proxy_and_oci_runtime(tmp_path: Path) -> None:
    auth_file = tmp_path / "opencode.json"
    auth_file.write_text(
        json.dumps({"openrouter": {"type": "api", "key": "or-secret-value"}, "bad": {"type": "oauth"}}),
        encoding="utf-8",
    )
    assert host_auth.OpenCodeAuth(auth_file, provider="openrouter").api_key() == "or-secret-value"
    with pytest.raises(ValueError, match="unavailable"):
        host_auth.OpenCodeAuth(auth_file, provider="missing").api_key()
    with pytest.raises(ValueError, match="unavailable"):
        host_auth.OpenCodeAuth(auth_file, provider="bad").api_key()

    pol = host_proxy.ProxyPolicy(
        endpoint=host_auth.OPENROUTER_CHAT_ENDPOINT,
        credentials="or-secret-value",
        limits=host_proxy.ProxyLimits(2, 512, 512, 2048),
        resolve=lambda _: ["8.8.8.8"],
    )
    req = {"method": "POST", "url": host_auth.OPENROUTER_CHAT_ENDPOINT, "headers": {}, "body": "{}"}
    assert pol.handle(req, lambda *_: (200, '{"ok":true}')) == {"status": 200, "body": '{"ok":true}'}
    assert pol.handle({**req, "url": "https://example.com/v1/chat/completions"}, lambda *_: (200, "x"))["status"] == 403

    cmd = oci_runtime.worker_command({
        "adapter": "opencode",
        "task_id": "T-OC",
        "target_unit": "alpha",
        "unit_path": "02_modules/custom/alpha",
        "base_commit": "a" * 40,
        "endpoint": host_auth.OPENROUTER_CHAT_ENDPOINT,
        "model": "qwen/qwen3-coder",
        "prompt": "Fix alpha",
    })
    assert cmd[:2] == ["--endpoint", host_auth.OPENROUTER_CHAT_ENDPOINT]
    with pytest.raises(ValueError, match="unsupported worker adapter"):
        oci_runtime.worker_command({"adapter": "claude"})
    with pytest.raises(ValueError, match="invalid worker assignment"):
        oci_runtime.worker_command({
            "adapter": "opencode",
            "task_id": "T-OC",
            "target_unit": "alpha",
            "unit_path": "02_modules/custom/alpha",
            "base_commit": "a" * 40,
            "endpoint": "https://example.com/v1/chat/completions",
            "model": "m",
            "prompt": "p",
        })


def test_b1_bridge_opencode_paths_config_and_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bridge = _load_bridge_opencode()
    cfg = bridge.build_opencode_config(12345, "qwen/qwen3-coder")
    assert cfg["provider"]["s3"]["options"]["baseURL"] == "http://127.0.0.1:12345/v1"
    assert "openrouter" not in json.dumps(cfg).lower()

    bad = bridge.BridgeRequest(host_auth.OPENROUTER_CHAT_ENDPOINT, "POST", "/v1/models", {}, b"{}")
    assert bridge.forward_inference(tmp_path / "missing.sock", bad)[0] == 403
    ok_chat = bridge.BridgeRequest(host_auth.OPENROUTER_CHAT_ENDPOINT, "POST", "/v1/chat/completions", {}, b"{}")
    assert bridge.forward_inference(tmp_path / "missing.sock", ok_chat)[0] == 502
    assert bridge.query_code_search(tmp_path / "missing.sock", "raw", "01_base/community/odoo/release.py")["status"] == 403

    calls = []

    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(bridge.subprocess, "run", fake_run)
    assert bridge.run_opencode(host_auth.OPENROUTER_CHAT_ENDPOINT, "m1", "edit") == 0
    assert calls[0][0][:4] == ["opencode", "run", "--model", "s3/m1"]
    assert calls[0][1]["cwd"] == "/workspace"
    assert "OPENROUTER_API_KEY" not in calls[0][1]["env"]


def test_b1_multi_adapter_scheduler_codex_and_opencode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import run_peer

    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "--shared", str(ROOT), str(repo)], check=True, capture_output=True)
    base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    cfg_path = repo / "harness/config.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["outer_loop"] = {"enabled": True, "max_parallel_agents": 2}
    cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    request = {
        "base_commit": base,
        "max_parallel_agents": 2,
        "completed_tasks": [],
        "occupied_paths": [],
        "tasks": [
            {
                "task_id": "T-C", "target_unit": "alpha", "unit_path": "02_modules/custom/alpha",
                "writable_paths": ["02_modules/custom/alpha"], "depends_on": [],
                "adapter": "codex", "model": "gpt-6-luna", "prompt": "edit alpha",
            },
            {
                "task_id": "T-O", "target_unit": "beta", "unit_path": "02_modules/custom/beta",
                "writable_paths": ["02_modules/custom/beta"], "depends_on": [],
                "adapter": "opencode", "model": "qwen/qwen3-coder", "prompt": "edit beta",
            },
        ],
    }
    plan = scheduler.plan_schedule(request)
    assert [row["task_id"] for row in plan["assignments"]] == ["T-C", "T-O"]

    barrier = threading.Barrier(2)

    def fake_peer(adapter: str):
        def _run(worktree: Path, _cfg, assignment: dict, _search) -> dict:
            barrier.wait(timeout=10)
            target = worktree / assignment["unit_path"] / "models.py"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f"ADAPTER = '{adapter}'\n", encoding="utf-8")
            return {
                "status": "ACCEPTED",
                "adapter": adapter,
                "task_id": assignment["task_id"],
                "target_unit": assignment["target_unit"],
                "base_commit": base,
                "changed_files": [assignment["unit_path"] + "/models.py"],
                "trusted_scoped_verify": "PASS",
                "worker_image_id": "sha256:" + ("c" if adapter == "codex" else "d") * 64,
            }

        return _run

    monkeypatch.setattr(run_peer, "run_codex_peer", fake_peer("codex"))
    monkeypatch.setattr(run_peer, "run_opencode_peer", fake_peer("opencode"))
    report = scheduler.run_multi_adapter_schedule(
        repo, request, "multi-run", scheduler.MultiAdapterScheduleHost(object(), object(), lambda q: q),
    )
    assert [item["task_id"] for item in report["merge_queue"]] == ["T-C", "T-O"]
    assert {item["adapter"] for item in report["merge_queue"]} == {"codex", "opencode"}
