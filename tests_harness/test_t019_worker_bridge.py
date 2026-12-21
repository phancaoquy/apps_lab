"""Codex worker loopback bridge keeps host auth and routes outside the peer."""

import base64
import http.client
import importlib.util
import json
import socket
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "harness/plugins/paseo-slp/worker/bridge.py"


def load_bridge():
    spec = importlib.util.spec_from_file_location("t019_worker_bridge", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_codex_uses_oci_boundary_when_nested_userns_is_unavailable(monkeypatch):
    bridge = load_bridge()
    calls = []

    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(bridge.subprocess, "run", fake_run)
    assert bridge.run_codex("https://chatgpt.com/backend-api/codex/responses", "gpt-5", "edit") == 0
    args, kwargs = calls[0]
    assert args[args.index("--sandbox") + 1] == "danger-full-access"
    assert kwargs["cwd"] == "/workspace"
    assert kwargs["env"]["CODEX_HOME"] == kwargs["env"]["HOME"]
    assert "OPENAI_API_KEY" not in kwargs["env"]


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="Unix sockets unavailable")
def test_bridge_forwards_only_inference_without_caller_auth(tmp_path):
    bridge = load_bridge()
    path = tmp_path / "llm.sock"
    received = []
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(path))
    listener.listen(1)

    def host():
        conn, _ = listener.accept()
        with conn:
            received.append(json.loads(conn.makefile("rb").readline()))
            conn.sendall(b'{"status":200,"body":"{\\"ok\\":true}"}\n')

    thread = threading.Thread(target=host, daemon=True)
    thread.start()
    try:
        request = bridge.BridgeRequest("https://api.openai.com/v1/responses", "POST", "/v1/responses", {"Authorization": "Bearer PEER_OVERRIDE", "X-Other": "value"}, b"{}")
        status, body = bridge.forward_inference(path, request)
    finally:
        listener.close()
        thread.join(timeout=2)
    assert (status, body) == (200, b'{"ok":true}')
    assert received == [{"method": "POST", "url": "https://api.openai.com/v1/responses", "headers": {}, "body": "{}"}]


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="Unix sockets unavailable")
def test_bridge_maps_local_responses_to_subscription_endpoint(tmp_path):
    bridge = load_bridge()
    endpoint = "https://chatgpt.com/backend-api/codex/responses"
    path = tmp_path / "llm.sock"
    received = []
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(path))
    listener.listen(1)

    def host():
        conn, _ = listener.accept()
        with conn:
            received.append(json.loads(conn.makefile("rb").readline()))
            conn.sendall(b'{"status":200,"body":"data: done\\n\\n"}\n')

    thread = threading.Thread(target=host, daemon=True)
    thread.start()
    try:
        request = bridge.BridgeRequest(endpoint, "POST", "/v1/responses", {}, b"{}")
        status, body = bridge.forward_inference(path, request)
    finally:
        listener.close()
        thread.join(timeout=2)
    assert (status, body) == (200, b"data: done\n\n")
    assert received[0]["url"] == endpoint


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="Unix sockets unavailable")
def test_bridge_stream_delivers_first_event_before_host_finishes(tmp_path):
    bridge = load_bridge()
    path = tmp_path / "llm.sock"
    release = threading.Event()
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(path))
    listener.listen(1)

    def host():
        conn, _ = listener.accept()
        with conn:
            request = json.loads(conn.makefile("rb").readline())
            assert request["stream"] is True
            conn.sendall(b'{"status":200,"stream":true}\n')
            first = base64.b64encode(b"data: first\n\n").decode()
            conn.sendall((json.dumps({"chunk_b64": first}) + "\n").encode())
            assert release.wait(2)
            second = base64.b64encode(b"data: second\n\n").decode()
            conn.sendall((json.dumps({"chunk_b64": second}) + "\n").encode())
            conn.sendall(b'{"done":true}\n')

    received = []
    result = []
    thread = threading.Thread(target=host, daemon=True)
    thread.start()
    request = bridge.BridgeRequest("https://api.openai.com/v1/responses", "POST", "/v1/responses", {}, b'{"stream":true}')
    runner = threading.Thread(target=lambda: result.append(bridge.forward_inference_stream(path, request, lambda status: received.append(status), received.append)), daemon=True)
    runner.start()
    try:
        for _ in range(100):
            if len(received) >= 2:
                break
            release.wait(0.01)
        assert received == [200, b"data: first\n\n"]
        release.set()
        runner.join(timeout=2)
        assert result == [True]
        assert received == [200, b"data: first\n\n", b"data: second\n\n"]
    finally:
        release.set()
        listener.close()
        thread.join(timeout=2)


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="Unix sockets unavailable")
def test_loopback_http_stream_flushes_first_event_before_host_finishes(tmp_path, monkeypatch):
    bridge = load_bridge()
    path = tmp_path / "llm.sock"
    release = threading.Event()
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(path))
    listener.listen(1)
    monkeypatch.setattr(bridge, "SOCKET_PATH", path)

    def host():
        conn, _ = listener.accept()
        with conn:
            json.loads(conn.makefile("rb").readline())
            first = base64.b64encode(b"data: first\n\n").decode()
            conn.sendall(b'{"status":200,"stream":true}\n')
            conn.sendall((json.dumps({"chunk_b64": first}) + "\n").encode())
            assert release.wait(2)
            second = base64.b64encode(b"data: second\n\n").decode()
            conn.sendall((json.dumps({"chunk_b64": second}) + "\n").encode())
            conn.sendall(b'{"done":true}\n')

    server = bridge.http.server.ThreadingHTTPServer(("127.0.0.1", 0), bridge._Handler)
    server.endpoint = "https://api.openai.com/v1/responses"
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    host_thread = threading.Thread(target=host, daemon=True)
    server_thread.start()
    host_thread.start()
    client = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=2)
    try:
        client.request("POST", "/v1/responses", body=b'{"stream":true}')
        response = client.getresponse()
        assert response.status == 200
        assert response.version == 11
        assert response.getheader("Transfer-Encoding") == "chunked"
        assert response.read(len(b"data: first\n\n")) == b"data: first\n\n"
        release.set()
        assert response.read() == b"data: second\n\n"
    finally:
        release.set()
        client.close()
        listener.close()
        server.shutdown()
        server.server_close()
        host_thread.join(timeout=2)
        server_thread.join(timeout=2)


@pytest.mark.parametrize("method,path", [("GET", "/v1/responses"), ("POST", "/v1/models"), ("POST", "/v1/responses/../models")])
def test_bridge_rejects_other_methods_and_paths(method, path, tmp_path):
    bridge = load_bridge()
    request = bridge.BridgeRequest("https://api.openai.com/v1/responses", method, path, {}, b"{}")
    status, _ = bridge.forward_inference(tmp_path / "missing.sock", request)
    assert status == 403


def test_bridge_fails_closed_when_socket_missing(tmp_path):
    bridge = load_bridge()
    request = bridge.BridgeRequest("https://api.openai.com/v1/responses", "POST", "/v1/responses", {}, b"{}")
    status, _ = bridge.forward_inference(tmp_path / "missing.sock", request)
    assert status == 502


def test_worker_snapshot_reports_exact_changed_files(tmp_path):
    bridge = load_bridge()
    file = tmp_path / "02_modules/apps/alpha/models/a.py"
    file.parent.mkdir(parents=True)
    file.write_text("old", encoding="utf-8")
    before = bridge.snapshot_tree(tmp_path)
    file.write_text("new", encoding="utf-8")
    added = tmp_path / "02_modules/apps/alpha/models/b.py"
    added.write_text("added", encoding="utf-8")
    after = bridge.snapshot_tree(tmp_path)
    assert bridge.changed_files(before, after) == ["02_modules/apps/alpha/models/a.py", "02_modules/apps/alpha/models/b.py"]


def test_code_search_rejects_bad_mode_or_missing_socket(tmp_path):
    bridge = load_bridge()
    assert bridge.query_code_search(tmp_path / "missing.sock", "raw", "01_base/community/odoo/release.py")["status"] == 403
    assert bridge.query_code_search(tmp_path / "missing.sock", "ast_outline", "01_base\\community\\odoo\\release.py")["status"] == 403
    assert bridge.query_code_search(tmp_path / "missing.sock", "ast_outline", "01_base/community/odoo/release.py")["status"] == 502


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="Unix sockets unavailable")
def test_code_search_cli_queries_kernel_socket(tmp_path, monkeypatch, capsys):
    bridge = load_bridge()
    sock = tmp_path / "kernel.sock"
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(sock))
    listener.listen(1)
    monkeypatch.setattr(bridge, "KERNEL_SOCKET_PATH", sock)
    received = []

    def host():
        conn, _ = listener.accept()
        with conn:
            received.append(json.loads(conn.makefile("rb").readline()))
            conn.sendall(b'{"status":200,"result":{"text":"L1: def ok()"}}\n')

    thread = threading.Thread(target=host, daemon=True)
    thread.start()
    try:
        rc = bridge.main(["--code-search", "ast_outline", "01_base/community/odoo/release.py"])
    finally:
        listener.close()
        thread.join(timeout=2)
    assert rc == 0
    assert capsys.readouterr().out == "L1: def ok()\n"
    assert received == [{"method": "code_search", "mode": "ast_outline", "path": "01_base/community/odoo/release.py"}]
