"""Focused DSH adapter contract tests; live OCI evidence is recorded separately."""

from __future__ import annotations

import base64
import http.client
import importlib.util
import json
import socket
import sys
import threading
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "harness/plugins/paseo-slp/scripts"
sys.path.insert(0, str(SCRIPTS))

import dispatch_cli
import host_auth
import host_proxy
import oci_runtime
import run_peer
import scheduler

BASE = "a" * 40
IMAGE = "sha256:" + "b" * 64
BASE_IMAGE = "node@sha256:" + "c" * 64
KEY = "synthetic-test-key-123456789"
ENDPOINT = host_auth.DEEPSEEK_MESSAGES_ENDPOINT
PIN = {
    "adapter": "dsh",
    "base_repo_digest": BASE_IMAGE,
    "worker_image_id": IMAGE,
    "worker_cli_spec": oci_runtime.DSH_WORKER_CLI_SPEC,
    "worker_cli_integrity": oci_runtime.DSH_WORKER_CLI_INTEGRITY,
}

BRIDGE_PATH = (
    Path(__file__).resolve().parents[1]
    / "harness/plugins/paseo-slp/worker/bridge_dsh.py"
)


def _bridge():
    spec = importlib.util.spec_from_file_location("s3_dsh_bridge_test", BRIDGE_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _assignment(unit: str = "alpha", adapter: str = "dsh") -> dict:
    return {
        "task_id": "T-DSH-01",
        "target_unit": unit,
        "unit_path": f"02_modules/custom/{unit}",
        "writable_paths": [f"02_modules/custom/{unit}"],
        "depends_on": [],
        "adapter": adapter,
        "model": "deepseek-flash",
        "prompt": "Edit assigned unit.",
        "base_commit": BASE,
        "endpoint": ENDPOINT,
    }


def _schedule(*tasks: dict) -> dict:
    return {
        "base_commit": BASE,
        "max_parallel_agents": 2,
        "completed_tasks": [],
        "occupied_paths": [],
        "tasks": list(tasks),
    }


def _policy(*, key: str = KEY) -> host_proxy.ProxyPolicy:
    return host_proxy.ProxyPolicy(
        endpoint=ENDPOINT,
        credentials=key,
        limits=host_proxy.ProxyLimits(10, 4096, 4096, 16_384),
        resolve=lambda _host: ["8.8.8.8"],
    )


def _request(*, stream: bool = False) -> dict:
    request = {
        "method": "POST",
        "url": ENDPOINT,
        "headers": {"Authorization": "Bearer peer-token", "x-api-key": "peer-key"},
        "body": "{}",
    }
    if stream:
        request["stream"] = True
    return request


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("key.yaml", f"refs:\n  DEEPSEEK_API_KEY: {KEY}\n"),
        ("key.yml", f"DEEPSEEK_API_KEY: {KEY}\n"),
        ("key.env", f"DEEPSEEK_API_KEY={KEY}\n"),
        ("key.json", json.dumps({"api_key": KEY})),
    ],
)
def test_dsh_auth_reads_supported_host_files(
    tmp_path: Path, name: str, content: str
) -> None:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    assert host_auth.DeepSeekAuth(path).api_key() == KEY


def test_dsh_auth_rejects_sentinel_unsafe_and_linked_files(tmp_path: Path) -> None:
    assert host_auth.DeepSeekAuth(env={"DEEPSEEK_API_KEY": KEY}).api_key() == KEY
    for key in (host_auth.DEEPSEEK_SENTINEL_KEY, "bad\nheader", ""):
        with pytest.raises(ValueError, match="DeepSeek credentials"):
            host_auth.DeepSeekAuth(env={"DEEPSEEK_API_KEY": key}).api_key()
    path = tmp_path / "key.json"
    path.write_text(json.dumps({"DEEPSEEK_API_KEY": KEY}), encoding="utf-8")
    link = tmp_path / "linked.json"
    try:
        link.symlink_to(path)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError, match="DeepSeek credentials"):
        host_auth.DeepSeekAuth(link).api_key()


def test_dsh_proxy_injects_only_host_headers_and_redacts_both_tokens() -> None:
    seen = {}

    def forward(endpoint: str, headers: dict, body: str) -> tuple[int, str]:
        seen.update(endpoint=endpoint, headers=headers, body=body)
        return 200, KEY + "|" + host_auth.DEEPSEEK_SENTINEL_KEY

    result = _policy().handle(_request(), forward)
    assert seen == {
        "endpoint": ENDPOINT,
        "headers": {
            "x-api-key": KEY,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        "body": "{}",
    }
    assert result == {"status": 200, "body": "[REDACTED]|[REDACTED]"}
    with pytest.raises(ValueError, match="sentinel"):
        _policy(key=host_auth.DEEPSEEK_SENTINEL_KEY)


def test_dsh_proxy_stream_redacts_across_chunk_boundaries() -> None:
    seen = {}
    payload = ("data: " + KEY + " " + host_auth.DEEPSEEK_SENTINEL_KEY + "\n\n").encode()
    frames: list[dict] = []

    def forward(endpoint: str, headers: dict, _body: str) -> tuple[int, list[bytes]]:
        seen.update(endpoint=endpoint, headers=headers)
        return 200, [payload[:11], payload[11:19], payload[19:39], payload[39:]]

    _policy().stream(_request(stream=True), forward, frames.append)
    output = b"".join(
        base64.b64decode(frame["chunk_b64"]) for frame in frames if "chunk_b64" in frame
    )
    assert frames[0] == {"status": 200, "stream": True}
    assert frames[-1] == {"done": True}
    assert seen["headers"] == {
        "x-api-key": KEY,
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    }
    assert output == b"data: [REDACTED] [REDACTED]\n\n"


@pytest.mark.parametrize("cuts", [(), (7, 19, 30)])
def test_dsh_proxy_stream_redacts_host_key_prefix_at_eof(
    cuts: tuple[int, ...],
) -> None:
    synthetic_key = host_auth.DEEPSEEK_SENTINEL_KEY[:-1]
    assert len(synthetic_key) == 35
    payload = synthetic_key.encode("ascii")
    points = (0, *cuts, len(payload))
    chunks = [payload[start:end] for start, end in pairwise(points)]
    frames: list[dict] = []

    def forward(_endpoint: str, headers: dict, _body: str):
        assert headers["x-api-key"] == synthetic_key
        return 200, chunks

    _policy(key=synthetic_key).stream(_request(stream=True), forward, frames.append)
    output = b"".join(
        base64.b64decode(frame["chunk_b64"]) for frame in frames if "chunk_b64" in frame
    )
    assert frames[0] == {"status": 200, "stream": True}
    assert frames[-1] == {"done": True}
    assert synthetic_key.encode("ascii") not in output
    assert output == b"[REDACTED]"


@pytest.mark.parametrize(
    ("change", "value"),
    [
        ("method", "GET"),
        ("url", "https://api.deepseek.com/anthropic/v1/models"),
        ("url", "https://169.254.169.254/anthropic/v1/messages"),
        ("url", "http://api.deepseek.com/anthropic/v1/messages"),
    ],
)
def test_dsh_proxy_denies_other_methods_and_destinations(
    change: str, value: str
) -> None:
    request = {**_request(), change: value}

    def forbidden_forward(*_args: object) -> tuple[int, str]:
        raise AssertionError("forbidden request was forwarded")

    assert _policy().handle(request, forbidden_forward)["status"] == 403


def test_dsh_pin_labels_endpoint_and_codex_opencode_regression() -> None:
    labels = {
        "org.apps_lab.t019.base_repo_digest": BASE_IMAGE,
        "org.apps_lab.t019.worker_cli": oci_runtime.DSH_WORKER_CLI_SPEC,
        "org.apps_lab.t019.worker_cli_integrity": oci_runtime.DSH_WORKER_CLI_INTEGRITY,
        "org.apps_lab.t019.adapter": "dsh",
    }
    oci_runtime.validate_enabled_pin(PIN, "dsh")
    oci_runtime.validate_worker_image(labels, PIN)
    for field, bad in (
        ("adapter", "codex"),
        ("worker_cli_spec", "@deepseek-ai/dsh@0.2.2-rc.5"),
        ("worker_cli_integrity", "sha512-wrong"),
    ):
        with pytest.raises(ValueError):
            oci_runtime.validate_enabled_pin({**PIN, field: bad}, "dsh")
    for field in labels:
        with pytest.raises(ValueError, match="attestation"):
            oci_runtime.validate_worker_image({**labels, field: "forged"}, PIN)
    command = oci_runtime.worker_command(_assignment())
    assert command[:2] == ["--endpoint", ENDPOINT]
    for change in (
        {"endpoint": "https://api.deepseek.com/anthropic/v1/models"},
        {"command": "sh"},
        {"adapter": "codex"},
        {"model": "deepseek-chat"},
    ):
        with pytest.raises(ValueError):
            oci_runtime.worker_command({**_assignment(), **change})
    with pytest.raises(ValueError, match="adapter_disabled"):
        oci_runtime.worker_command({**_assignment(), "adapter": "opencode"})
    assert oci_runtime.worker_command(
        {
            **_assignment(adapter="codex"),
            "endpoint": "https://chatgpt.com/backend-api/codex/responses",
        }
    )[:2] == [
        "--endpoint",
        "https://chatgpt.com/backend-api/codex/responses",
    ]


def test_dsh_schedule_two_peer_scope_and_human_queue() -> None:
    alpha = _assignment()
    beta = {**_assignment("beta", "agy"), "task_id": "T-AGY-02"}
    beta["model"] = "gemini-test"
    plan = scheduler.plan_schedule(_schedule(alpha, beta))
    assert {row["adapter"] for row in plan["assignments"]} == {"dsh", "agy"}
    assert len(plan["assignments"]) == 2
    overlapping = {**_assignment(), "task_id": "T-DSH-02"}
    assert scheduler.plan_schedule(_schedule(alpha, overlapping))["pending"] == [
        {"task_id": "T-DSH-02", "reason": "scope_overlap"},
    ]
    with pytest.raises(ValueError, match="at most two"):
        scheduler.plan_schedule({**_schedule(alpha), "max_parallel_agents": 3})
    with pytest.raises(ValueError, match="adapter_disabled"):
        scheduler.plan_schedule(_schedule(_assignment(adapter="opencode")))
    receipt = {
        "status": "ACCEPTED",
        "task_id": alpha["task_id"],
        "target_unit": alpha["target_unit"],
        "base_commit": BASE,
        "trusted_scoped_verify": "PASS",
        "worker_image_id": IMAGE,
        "changed_files": ["02_modules/custom/alpha/models.py"],
    }
    assert scheduler._accepted_result(receipt, alpha, BASE)
    assert not scheduler._accepted_result(
        {**receipt, "worker_image_id": "bad"}, alpha, BASE
    )
    assert not scheduler._accepted_result(
        {**receipt, "changed_files": ["02_modules/custom/beta/models.py"]}, alpha, BASE
    )


def test_dsh_dispatch_fails_before_staging_and_routes_valid_host(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_path = tmp_path / "request.json"
    request_path.write_text(json.dumps(_schedule(_assignment())), encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(PIN), encoding="utf-8")
    auth_file = tmp_path / "key.env"
    auth_file.write_text(f"DEEPSEEK_API_KEY={KEY}\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(
        dispatch_cli,
        "_prepare_wsl_candidate_tmpdir",
        lambda _root: calls.append("stage"),
    )
    monkeypatch.setattr(
        dispatch_cli, "make_code_search", lambda _root: lambda query: query
    )
    monkeypatch.setattr(
        dispatch_cli,
        "run_multi_adapter_schedule",
        lambda _root, _req, _id, host: calls.append(host) or {"status": "ok"},
    )

    def check_image(pin: dict, _adapter: str) -> None:
        if pin.get("worker_image_id") != IMAGE:
            raise ValueError("image mismatch")

    monkeypatch.setattr(run_peer, "preflight_worker_image", check_image)
    parser = dispatch_cli._build_parser()

    def args(*extra: str):
        return parser.parse_args(
            [
                "run",
                str(request_path),
                "--run-id",
                "dsh-test",
                "--repo-root",
                str(tmp_path),
                "--dsh-manifest",
                str(manifest),
                "--dsh-auth-file",
                str(auth_file),
                *extra,
            ]
        )

    with pytest.raises(ValueError, match="unsupported DSH endpoint"):
        dispatch_cli._run_dispatch(
            tmp_path, args("--dsh-endpoint", "https://api.deepseek.com/v1/messages")
        )
    assert calls == []
    with pytest.raises(ValueError, match="invalid proxy limits"):
        dispatch_cli._run_dispatch(tmp_path, args("--max-requests", "0"))
    with pytest.raises(ValueError, match="invalid worker timeout"):
        dispatch_cli._run_dispatch(tmp_path, args("--timeout-seconds", "0"))
    assert calls == []
    manifest.write_text(
        json.dumps({**PIN, "worker_cli_integrity": "bad"}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="image mismatch"):
        dispatch_cli._run_dispatch(tmp_path, args())
    assert calls == []
    manifest.write_text(
        json.dumps({**PIN, "worker_image_id": "bad"}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="image mismatch"):
        dispatch_cli._run_dispatch(tmp_path, args())
    assert calls == []
    manifest.write_text(json.dumps(PIN), encoding="utf-8")
    assert dispatch_cli._run_dispatch(tmp_path, args()) == {"status": "ok"}
    assert calls[0] == "stage"
    assert isinstance(calls[1].dsh, run_peer.DshHostConfig)
    assert calls[1].codex is None and calls[1].agy is None


def test_dsh_direct_schedule_rejects_image_before_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    host = scheduler.MultiAdapterScheduleHost(
        None, None, lambda query: query,
        dsh=run_peer.DshHostConfig(PIN, tmp_path / "key.env"),
    )

    def reject_image(_config: run_peer.DshHostConfig) -> None:
        raise ValueError("image mismatch")

    monkeypatch.setattr(run_peer, "preflight_dsh", reject_image)
    monkeypatch.setattr(
        scheduler, "run_schedule", lambda *_args: calls.append("worktree")
    )
    with pytest.raises(ValueError, match="image mismatch"):
        scheduler.run_multi_adapter_schedule(
            tmp_path, _schedule(_assignment()), "dsh-test", host,
        )
    assert calls == []


def test_dsh_direct_schedule_rejects_limits_before_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    limits = host_proxy.ProxyLimits(0, 262_144, 1_048_576, 32_000_000)
    host = scheduler.MultiAdapterScheduleHost(
        None, None, lambda query: query,
        dsh=run_peer.DshHostConfig(
            PIN, tmp_path / "key.env", proxy_limits=limits,
        ),
    )
    monkeypatch.setattr(
        scheduler, "run_schedule", lambda *_args: calls.append("worktree")
    )
    with pytest.raises(ValueError, match="invalid proxy limits"):
        scheduler.run_multi_adapter_schedule(
            tmp_path, _schedule(_assignment()), "dsh-test", host,
        )
    assert calls == []


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="Unix sockets unavailable")
@pytest.mark.parametrize("stream", [False, True])
def test_dsh_bridge_sends_only_empty_peer_headers_over_host_socket(
    tmp_path: Path,
    stream: bool,
) -> None:
    bridge = _bridge()
    path = tmp_path / "llm.sock"
    received: list[dict] = []
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(path))
    listener.listen(1)

    def host() -> None:
        conn, _ = listener.accept()
        with conn:
            received.append(json.loads(conn.makefile("rb").readline()))
            if stream:
                chunk = base64.b64encode(b"data: ok\n\n").decode("ascii")
                conn.sendall(b'{"status":200,"stream":true}\n')
                conn.sendall((json.dumps({"chunk_b64": chunk}) + "\n").encode())
                conn.sendall(b'{"done":true}\n')
            else:
                conn.sendall(b'{"status":200,"body":"{\\"ok\\":true}"}\n')

    thread = threading.Thread(target=host, daemon=True)
    thread.start()
    try:
        if stream:
            statuses: list[int] = []
            chunks: list[bytes] = []
            assert bridge._proxy_stream(
                path, b'{"stream":true}', statuses.append, chunks.append
            )
            result = (statuses[0], b"".join(chunks))
        else:
            result = bridge._proxy_request(path, b"{}")
    finally:
        listener.close()
        thread.join(timeout=2)
    assert result == (200, b"data: ok\n\n" if stream else b'{"ok":true}')
    assert received == [
        {
            "method": "POST",
            "url": ENDPOINT,
            "headers": {},
            "body": '{"stream":true}' if stream else "{}",
            **({"stream": True} if stream else {}),
        }
    ]


def test_dsh_bridge_http_flushes_first_sse_chunk_before_host_finishes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge = _bridge()
    release = threading.Event()
    first_sent = threading.Event()

    def fake_stream(_path: Path, _body: bytes, on_start, on_chunk) -> bool:
        on_start(200)
        on_chunk(b"data: first\n\n")
        first_sent.set()
        assert release.wait(2)
        on_chunk(b"data: second\n\n")
        return True

    monkeypatch.setattr(bridge, "_proxy_stream", fake_stream)
    server = bridge.http.server.ThreadingHTTPServer(("127.0.0.1", 0), bridge._Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    client = http.client.HTTPConnection(
        "127.0.0.1", server.server_address[1], timeout=2
    )
    try:
        client.request("POST", "/v1/messages", body=b'{"stream":true}')
        response = client.getresponse()
        assert response.status == 200
        assert response.getheader("Transfer-Encoding") == "chunked"
        assert first_sent.wait(2)
        assert response.read(len(b"data: first\n\n")) == b"data: first\n\n"
        release.set()
        assert response.read() == b"data: second\n\n"
    finally:
        release.set()
        client.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_dsh_bridge_http_denies_other_routes_and_methods(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge = _bridge()
    forwarded = []
    monkeypatch.setattr(
        bridge,
        "_proxy_request",
        lambda *_args, **_kwargs: forwarded.append(1) or (200, b"{}"),
    )
    server = bridge.http.server.ThreadingHTTPServer(("127.0.0.1", 0), bridge._Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for method, path in (
            ("GET", "/v1/messages"),
            ("POST", "/v1/files"),
            ("POST", "/v1/models"),
            ("PUT", "/v1/messages"),
        ):
            client = http.client.HTTPConnection(
                "127.0.0.1", server.server_address[1], timeout=2
            )
            client.request(method, path, body=b"{}")
            response = client.getresponse()
            assert response.status == 403
            response.read()
            client.close()
        client = http.client.HTTPConnection(
            "127.0.0.1", server.server_address[1], timeout=2
        )
        client.request("POST", "/v1/messages", body=b"{}")
        response = client.getresponse()
        assert response.status == 200
        assert response.read() == b"{}"
    finally:
        if "client" in locals():
            client.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert forwarded == [1]


def test_dsh_bridge_requires_zero_exit_and_completed_final_event(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge = _bridge()
    monkeypatch.setattr(bridge, "WORKSPACE", tmp_path)
    calls = []
    outcomes = [
        SimpleNamespace(
            returncode=0, stdout='{"type":"final","reason":{"kind":"completed"}}\n'
        ),
        SimpleNamespace(
            returncode=0, stdout='{"type":"final","reason":{"kind":"failed"}}\n'
        ),
        SimpleNamespace(
            returncode=1, stdout='{"type":"final","reason":{"kind":"completed"}}\n'
        ),
        SimpleNamespace(
            returncode=0,
            stdout=(
                '{"type":"final","reason":{"kind":"completed"}}\n'
                '{"type":"message","text":"still running"}\n'
            ),
        ),
    ]

    def fake_run(args: list[str], **kwargs: object) -> SimpleNamespace:
        calls.append((args, kwargs))
        return outcomes.pop(0)

    monkeypatch.setattr(bridge.subprocess, "run", fake_run)
    assert bridge.run_dsh("deepseek-chat", "edit") is False
    assert calls == []
    assert bridge.run_dsh("deepseek-flash", "edit") is True
    assert bridge.run_dsh("deepseek-flash", "edit") is False
    assert bridge.run_dsh("deepseek-flash", "edit") is False
    assert bridge.run_dsh("deepseek-flash", "edit") is False
    assert len(calls) == 4
    args, kwargs = calls[0]
    assert args == [
        "dsh",
        "--profile",
        "headless",
        "--permission-mode",
        "danger-full-access",
        "--approval-policy",
        "never",
        "--json",
        "-",
    ]
    assert kwargs["input"] == "edit"
    assert kwargs["env"]["DEEPSEEK_API_KEY"] == host_auth.DEEPSEEK_SENTINEL_KEY
    assert kwargs["env"]["HOME"] == kwargs["env"]["DSH_HOME"]
    assert kwargs["env"]["DEEPSEEK_BASE_URL"].startswith("http://127.0.0.1:")
    assert kwargs["env"]["NARB_DISABLE_NATIVE_CACHE"] == "1"
    assert "DSH_MODEL" not in kwargs["env"]
    assert KEY not in str(kwargs)
