"""Trusted-host LLM proxy policy and Unix transport checks."""

import base64
import importlib.util
import json
import os
import socket
import threading
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "harness/plugins/paseo-slp/scripts/host_proxy.py"
)
SPEC = importlib.util.spec_from_file_location("t019_host_proxy", SCRIPT)
assert SPEC and SPEC.loader
proxy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(proxy)


@pytest.fixture
def policy():
    return proxy.ProxyPolicy(
        endpoint="https://api.openai.com/v1/responses",
        credentials="HOST_SECRET_SENTINEL",
        limits=proxy.ProxyLimits(2, 512, 512, 2048),
        resolve=lambda _: ["8.8.8.8"],
    )


def request(url="https://api.openai.com/v1/responses", **changes):
    row = {"method": "POST", "url": url, "headers": {}, "body": "{}"}
    row.update(changes)
    return row


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/v1/responses",
        "https://api.openai.com/v1/chat/completions",
        "http://api.openai.com/v1/responses",
        "https://169.254.169.254/v1/responses",
        "https://10.0.0.1/v1/responses",
        "https://127.0.0.1/v1/responses",
        "https://api.openai.com:8443/v1/responses",
        "https://api.openai.com/v1/responses?redirect=https://example.com",
        "https://user:pass@api.openai.com/v1/responses",
    ],
)
def test_rejects_non_allowlisted_destinations(policy, url):
    result = policy.handle(request(url), lambda *_: pytest.fail("forwarded"))
    assert result == {"status": 403, "body": "forbidden"}


def test_injects_host_key_and_strips_peer_override(policy):
    captured = {}

    def forward(endpoint, headers, body):
        captured.update(endpoint=endpoint, headers=headers, body=body)
        return 200, '{"ok":true}'

    response = policy.handle(
        request(
            headers={
                "Authorization": "Bearer PEER_OVERRIDE",
                "Content-Type": "application/json",
            }
        ),
        forward,
    )
    assert response == {"status": 200, "body": '{"ok":true}'}
    assert captured["headers"]["Authorization"] == "Bearer HOST_SECRET_SENTINEL"
    assert "PEER_OVERRIDE" not in json.dumps(captured)
    assert "HOST_SECRET_SENTINEL" not in json.dumps(response)


def test_rejects_method_schema_and_request_caps(policy):
    assert policy.handle(request(method="GET"), lambda *_: None)["status"] == 403
    assert policy.handle(request(extra="value"), lambda *_: None)["status"] == 403
    assert policy.handle(request(body="x" * 513), lambda *_: None)["status"] == 413
    ok = lambda *_: (200, "ok")
    assert policy.handle(request(), ok)["status"] == 200
    assert policy.handle(request(), ok)["status"] == 200
    assert policy.handle(request(), ok)["status"] == 429


def test_fail_closed_on_dns_private_and_transport_error(policy):
    private = lambda _host: ["169.254.169.254"]
    assert (
        policy.handle(request(), lambda *_: (200, "ok"), resolve=private)["status"]
        == 403
    )
    mixed = lambda _host: ["8.8.8.8", "192.168.1.1"]
    assert (
        policy.handle(request(), lambda *_: (200, "ok"), resolve=mixed)["status"] == 403
    )
    other = proxy.ProxyPolicy(
        endpoint="https://api.openai.com/v1/responses",
        credentials="HOST_SECRET_SENTINEL",
        limits=proxy.ProxyLimits(1, 512, 512, 2048),
        resolve=lambda _: ["8.8.8.8"],
    )
    assert (
        other.handle(
            request(), lambda *_: (_ for _ in ()).throw(OSError("HOST_SECRET_SENTINEL"))
        )["status"]
        == 502
    )


def test_rejects_ip_literal_provider_configuration():
    with pytest.raises(ValueError, match="DNS name"):
        proxy.ProxyPolicy(
            endpoint="https://169.254.169.254/latest/meta-data",
            credentials="secret",
            limits=proxy.ProxyLimits(1, 10, 10, 20),
        )


@pytest.mark.parametrize("credential", ["secret\nline", "secret\rline"])
def test_rejects_credentials_with_newlines(credential):
    with pytest.raises(ValueError, match="forbidden newline"):
        proxy.ProxyPolicy(
            endpoint="https://api.openai.com/v1/responses",
            credentials=credential,
            limits=proxy.ProxyLimits(1, 10, 10, 20),
        )


@pytest.mark.parametrize("secret", [b"sk-1234567890s", b"aba"])
def test_stream_redacts_complete_secret_before_prefix_hold(secret):
    policy = proxy.ProxyPolicy(
        endpoint="https://api.openai.com/v1/responses",
        credentials="host-key",
        limits=proxy.ProxyLimits(1, 512, 512, 1024),
    )
    frames = []
    policy._emit_chunks([secret], (secret,), frames.append)
    decoded = b"".join(base64.b64decode(frame["chunk_b64"]) for frame in frames)
    assert decoded == b"[REDACTED]"
    assert secret not in decoded


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://example.com/v1/responses",
        "https://api.openai.com/v1/unknown",
        "https://chatgpt.com/backend-api/codex/responses",
    ],
)
def test_api_key_mode_rejects_unapproved_endpoint(endpoint):
    with pytest.raises(ValueError, match="allowlist"):
        proxy.ProxyPolicy(
            endpoint=endpoint,
            credentials="host-key",
            limits=proxy.ProxyLimits(1, 10, 10, 20),
        )


def test_response_cap_and_secret_redaction(policy):
    response = policy.handle(request(), lambda *_: (200, "HOST_SECRET_SENTINEL" * 40))
    assert response["status"] == 502
    assert "HOST_SECRET_SENTINEL" not in json.dumps(response)


def test_stream_caps_bytes_and_redacts_split_secret(policy):
    frames = []
    policy.stream(
        request(body='{"stream":true}', stream=True),
        lambda *_: (200, iter([b"data: HOST_SEC", b"RET_SENTINEL\n\n"])),
        frames.append,
    )
    assert frames[0] == {"status": 200, "stream": True}
    assert frames[-1] == {"done": True}
    joined = b"".join(base64.b64decode(frame["chunk_b64"]) for frame in frames[1:-1])
    assert joined == b"data: [REDACTED]\n\n"
    assert "HOST_SECRET_SENTINEL" not in json.dumps(frames)

    small = proxy.ProxyPolicy(
        endpoint="https://api.openai.com/v1/responses",
        credentials="host-key",
        limits=proxy.ProxyLimits(1, 512, 3, 1024),
        resolve=lambda _: ["8.8.8.8"],
    )
    frames = []
    small.stream(request(stream=True), lambda *_: (200, iter([b"four"])), frames.append)
    assert frames[-1] == {"error": "provider unavailable"}
    assert {"done": True} not in frames


def test_provider_redirect_fails_closed(policy):
    response = policy.handle(request(), lambda *_: (302, "redirect"))
    assert response == {"status": 502, "body": "provider request failed"}


def test_cumulative_byte_cap():
    policy = proxy.ProxyPolicy(
        endpoint="https://api.openai.com/v1/responses",
        credentials="host-key",
        limits=proxy.ProxyLimits(5, 10, 10, 4),
        resolve=lambda _: ["8.8.8.8"],
    )
    assert policy.handle(request(), lambda *_: (200, "ok"))["status"] == 200
    assert policy.handle(request(), lambda *_: (200, "ok"))["status"] == 429


def test_https_transport_uses_pinned_public_ip(monkeypatch):
    calls = {}

    class FakeResponse:
        status = 200

        def read(self, _limit):
            return b'{"ok":true}'

    class FakeConnection:
        def __init__(self, host, timeout):
            calls.update(host=host, timeout=timeout)

        def request(self, method, path, body, headers):
            # Match HTTPSConnection.connect's positional source_address argument.
            self._create_connection((calls["host"], 443), calls["timeout"], None)
            calls.update(method=method, path=path, body=body, headers=headers)

        def getresponse(self):
            return FakeResponse()

        def close(self):
            pass

    monkeypatch.setattr(proxy, "public_addresses", lambda _: ["8.8.8.8"])
    monkeypatch.setattr(proxy.http.client, "HTTPSConnection", FakeConnection)
    monkeypatch.setattr(
        proxy.socket,
        "create_connection",
        lambda target, timeout: calls.update(target=target, socket_timeout=timeout),
    )
    status, body = proxy.forward_https(
        "https://api.openai.com/v1/responses",
        {"Authorization": "Bearer host-key"},
        "{}",
    )
    assert (status, body) == (200, '{"ok":true}')
    assert calls["target"] == ("8.8.8.8", 443)
    assert calls["path"] == "/v1/responses"


def test_real_https_connection_reaches_pinned_socket(monkeypatch):
    calls = {}

    def stop_at_socket(target, timeout):
        calls.update(target=target, timeout=timeout)
        raise OSError("network stopped before connect")

    monkeypatch.setattr(proxy, "public_addresses", lambda _: ["8.8.8.8"])
    monkeypatch.setattr(proxy.socket, "create_connection", stop_at_socket)
    with pytest.raises(OSError, match="network stopped before connect"):
        proxy.forward_https("https://api.openai.com/v1/responses", {}, "{}")
    assert calls["target"] == ("8.8.8.8", 443)
    assert calls["timeout"] == 20


@pytest.mark.skipif(os.name == "nt", reason="Unix socket server runs on WSL/Linux")
def test_unix_socket_stream_emits_first_event_before_provider_finishes(
    policy, tmp_path
):
    first_sent = threading.Event()
    release = threading.Event()

    def streaming_forward(_endpoint, _headers, _body):
        def chunks():
            yield b"data: first\n\n"
            first_sent.set()
            assert release.wait(2)
            yield b"data: second\n\n"

        return 200, chunks()

    path = tmp_path / "llm.sock"
    server = proxy.ProxyServer(path, policy, lambda *_: (200, "unused"))
    server.stream_forward = streaming_forward
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(2)
            client.connect(str(path))
            client.sendall(
                (
                    json.dumps(request(body='{"stream":true}', stream=True)) + "\n"
                ).encode()
            )
            source = client.makefile("rb")
            assert json.loads(source.readline()) == {"status": 200, "stream": True}
            first = json.loads(source.readline())
            assert base64.b64decode(first["chunk_b64"]) == b"data: first\n\n"
            assert first_sent.wait(2)
            release.set()
            second = json.loads(source.readline())
            assert base64.b64decode(second["chunk_b64"]) == b"data: second\n\n"
            assert json.loads(source.readline()) == {"done": True}
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert not path.exists()


@pytest.mark.skipif(os.name == "nt", reason="Unix socket server runs on WSL/Linux")
def test_unix_socket_one_request(policy, tmp_path):
    path = tmp_path / "llm.sock"
    server = proxy.ProxyServer(
        path, policy, lambda *_: (200, '{"ok":true}'), resolve=lambda _: ["8.8.8.8"]
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(str(path))
            client.sendall((json.dumps(request()) + "\n").encode())
            response = json.loads(client.makefile().readline())
        assert response == {"status": 200, "body": '{"ok":true}'}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_single_dns_lookup_and_global_ip_failover(monkeypatch):
    dns_calls = []
    connect_targets = []

    def resolve_once(_host):
        dns_calls.append(_host)
        return ["8.8.8.8", "1.1.1.1"]

    class FakeResponse:
        status = 200

        def read(self, _limit):
            return b'{"ok":true}'

    class FakeConnection:
        def __init__(self, host, timeout):
            self.host = host
            self.timeout = timeout

        def request(self, _method, _path, body, headers):
            self._create_connection((self.host, 443), self.timeout, None)

        def getresponse(self):
            return FakeResponse()

        def close(self):
            pass

    def fake_connect(target, timeout):
        connect_targets.append(target)
        if target[0] == "8.8.8.8":
            raise OSError("first ip unreachable")
        return object()

    monkeypatch.setattr(proxy, "public_addresses", resolve_once)
    monkeypatch.setattr(proxy.http.client, "HTTPSConnection", FakeConnection)
    monkeypatch.setattr(proxy.socket, "create_connection", fake_connect)
    pol = proxy.ProxyPolicy(
        endpoint="https://api.openai.com/v1/responses",
        credentials="HOST_SECRET_SENTINEL",
        limits=proxy.ProxyLimits(2, 512, 512, 2048),
        resolve=resolve_once,
    )
    reply = pol.handle(request(), proxy.forward_https)
    assert reply == {"status": 200, "body": '{"ok":true}'}
    assert dns_calls == ["api.openai.com"]
    assert connect_targets == [("8.8.8.8", 443), ("1.1.1.1", 443)]
