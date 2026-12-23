"""Per-peer trusted-host LLM proxy over a private Unix socket.

The peer sends one length-capped JSON line per connection. No credential enters
the peer request or response. This protocol needs a worker CLI adapter; a
standard HTTPS-only LLM client cannot use it without that adapter.
"""

from __future__ import annotations

import argparse
import base64
import http.client
import ipaddress
import json
import os
import socket
import socketserver
import ssl
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlsplit

MAX_FRAME_BYTES = 1_048_576
STREAM_READ_TIMEOUT_SECONDS = 120
CODEX_SESSION_ENDPOINT = "https://chatgpt.com/backend-api/codex/responses"
DEEPSEEK_MESSAGES_ENDPOINT = "https://api.deepseek.com/anthropic/v1/messages"
DEEPSEEK_SENTINEL_KEY = "s3-dsh-inert-sentinel-do-not-forward"
API_KEY_ENDPOINTS = frozenset(
    {
        "https://api.openai.com/v1/responses",
        "https://api.openai.com/v1/chat/completions",
        "https://openrouter.ai/api/v1/chat/completions",
        DEEPSEEK_MESSAGES_ENDPOINT,
    }
)
Forward = Callable[[str, dict[str, str], str], tuple[int, str]]
StreamForward = Callable[[str, dict[str, str], str], tuple[int, Iterable[bytes]]]
Resolve = Callable[[str], list[str]]
AuthHeaders = Callable[[], dict[str, str]]


class ProxyLimits(NamedTuple):
    max_requests: int
    max_request_bytes: int
    max_response_bytes: int
    max_total_bytes: int


def public_addresses(host: str) -> list[str]:
    """Reject DNS answers containing any non-global IP address."""
    answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    addresses = sorted({row[4][0] for row in answers})
    if not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):
        raise ValueError("provider resolved to a forbidden address")
    return addresses


def _connect_pinned(addresses: list[str], timeout: float) -> socket.socket:
    if not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):
        raise ValueError("provider resolved to a forbidden address")
    last_error: OSError | None = None
    for address in addresses:
        try:
            return socket.create_connection((address, 443), timeout=timeout)
        except OSError as exc:
            last_error = exc
    raise last_error if last_error is not None else OSError("no reachable provider IP")


def _safe_endpoint(endpoint: str) -> tuple[str, str]:
    parsed = urlsplit(endpoint)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.port not in (None, 443)
    ):
        raise ValueError("provider endpoint must use HTTPS on port 443")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("provider endpoint has forbidden URL parts")
    try:
        ipaddress.ip_address(parsed.hostname)
    except ValueError:
        pass
    else:
        raise ValueError("provider endpoint must use a DNS name")
    if not parsed.path.startswith("/") or parsed.path == "/":
        raise ValueError("provider endpoint needs an exact path")
    return parsed.hostname, parsed.path


def _forbidden() -> dict[str, Any]:
    return {"status": 403, "body": "forbidden"}


class ProxyPolicy:
    """Exact endpoint and per-peer request budget. Use one instance per peer."""

    def __init__(
        self,
        *,
        endpoint: str,
        credentials: str | AuthHeaders,
        limits: ProxyLimits,
        resolve: Resolve = public_addresses,
    ) -> None:
        self.host, self.path = _safe_endpoint(endpoint)
        if not credentials or min(limits) <= 0:
            raise ValueError("host credential source and positive caps are required")
        if isinstance(credentials, str) and (
            "\r" in credentials or "\n" in credentials
        ):
            raise ValueError("host credential contains forbidden newline")
        if callable(credentials) and endpoint != CODEX_SESSION_ENDPOINT:
            raise ValueError("Codex session endpoint mismatch")
        if isinstance(credentials, str) and endpoint not in API_KEY_ENDPOINTS:
            raise ValueError("API-key endpoint is outside the allowlist")
        if (
            endpoint == DEEPSEEK_MESSAGES_ENDPOINT
            and credentials == DEEPSEEK_SENTINEL_KEY
        ):
            raise ValueError("inert sentinel cannot be a host credential")
        self.endpoint = endpoint
        self._api_key = credentials if isinstance(credentials, str) else None
        self._auth_headers = credentials if callable(credentials) else None
        self._resolve = resolve
        self._limits = limits
        self._used_requests = 0
        self._used_bytes = 0
        self._lock = threading.Lock()

    def handle(
        self,
        request: dict[str, Any],
        forward: Forward,
        *,
        resolve: Resolve | None = None,
    ) -> dict[str, Any]:
        """Apply policy before forwarding; return only safe status and body."""
        if not _valid_request(request, self.endpoint):
            return _forbidden()
        body = request["body"]
        body_bytes = len(body.encode("utf-8"))
        if body_bytes > self._limits.max_request_bytes:
            return {"status": 413, "body": "request too large"}
        if not self._consume_request(body_bytes):
            return {"status": 429, "body": "peer request cap reached"}
        try:
            addresses = (resolve or self._resolve)(self.host)
            if not addresses or any(
                not ipaddress.ip_address(ip).is_global for ip in addresses
            ):
                return _forbidden()
            safe_headers = self._host_headers(streaming=False)
            if forward is forward_https:
                status, response_body = forward_https(
                    self.endpoint, safe_headers, body, addresses=addresses
                )
            else:
                status, response_body = forward(self.endpoint, safe_headers, body)
            if not isinstance(status, int) or not isinstance(response_body, str):
                raise TypeError("invalid provider reply")
            if status < 200 or status >= 300:
                return {"status": 502, "body": "provider request failed"}
            response_bytes = len(response_body.encode("utf-8"))
            if (
                response_bytes > self._limits.max_response_bytes
                or not self._consume_bytes(response_bytes)
            ):
                return {"status": 502, "body": "provider response too large"}
            secrets = self._redaction_secrets(safe_headers)
            return {"status": status, "body": self._redact_text(response_body, secrets)}
        except (OSError, ValueError, TypeError, ssl.SSLError):
            return {"status": 502, "body": "provider unavailable"}

    def stream(
        self,
        request: dict[str, Any],
        forward: StreamForward,
        emit: Callable[[dict[str, Any]], None],
    ) -> None:
        """Send bounded response frames as provider bytes arrive."""
        error = self._stream_request_error(request)
        if error is not None:
            emit(error)
            return
        started = False
        chunks: Iterable[bytes] | None = None
        try:
            addresses = self._resolve(self.host)
            if not addresses or any(
                not ipaddress.ip_address(ip).is_global for ip in addresses
            ):
                emit(_forbidden())
                return
            headers = self._host_headers(streaming=True)
            if forward is forward_https_stream:
                status, chunks = forward_https_stream(
                    self.endpoint, headers, request["body"], addresses=addresses
                )
            else:
                status, chunks = forward(self.endpoint, headers, request["body"])
            if not isinstance(status, int) or status < 200 or status >= 300:
                emit({"status": 502, "body": "provider request failed"})
                return
            emit({"status": status, "stream": True})
            started = True
            secrets = tuple(
                secret.encode() for secret in self._redaction_secrets(headers)
            )
            self._emit_chunks(chunks, secrets, emit)
            emit({"done": True})
        except (BrokenPipeError, ConnectionResetError):
            return
        except (OSError, ValueError, TypeError, ssl.SSLError):
            emit(
                {"error": "provider unavailable"}
                if started
                else {"status": 502, "body": "provider unavailable"}
            )
        finally:
            if chunks is not None and hasattr(chunks, "close"):
                chunks.close()  # type: ignore[union-attr]

    def _stream_request_error(self, request: dict[str, Any]) -> dict[str, Any] | None:
        if not _valid_request(request, self.endpoint, streaming=True):
            return _forbidden()
        size = len(request["body"].encode("utf-8"))
        if size > self._limits.max_request_bytes:
            return {"status": 413, "body": "request too large"}
        if not self._consume_request(size):
            return {"status": 429, "body": "peer request cap reached"}
        return None

    def _emit_chunks(
        self,
        chunks: Iterable[bytes],
        secrets: tuple[bytes, ...],
        emit: Callable[[dict[str, Any]], None],
    ) -> None:
        pending = b""
        response_bytes = 0
        for chunk in chunks:
            if not isinstance(chunk, bytes):
                raise TypeError("invalid provider chunk")
            response_bytes += len(chunk)
            if (
                response_bytes > self._limits.max_response_bytes
                or not self._consume_bytes(len(chunk))
            ):
                raise ValueError("provider response too large")
            pending += chunk
            for token in sorted(
                (secret for secret in secrets if secret), key=len, reverse=True
            ):
                pending = pending.replace(token, b"[REDACTED]")
            hold = max(
                (
                    size
                    for token in secrets
                    for size in range(1, min(len(token), len(pending) + 1))
                    if pending.endswith(token[:size])
                ),
                default=0,
            )
            safe = pending[:-hold] if hold else pending
            pending = pending[-hold:] if hold else b""
            if safe:
                emit({"chunk_b64": base64.b64encode(safe).decode("ascii")})
        if pending:
            for token in secrets:
                pending = pending.replace(token, b"[REDACTED]")
            emit({"chunk_b64": base64.b64encode(pending).decode("ascii")})

    def _redaction_secrets(self, headers: dict[str, str]) -> tuple[str, ...]:
        if self.endpoint == DEEPSEEK_MESSAGES_ENDPOINT:
            return (headers["x-api-key"], DEEPSEEK_SENTINEL_KEY)
        return (headers["Authorization"].removeprefix("Bearer "),)

    @staticmethod
    def _redact_text(body: str, secrets: tuple[str, ...]) -> str:
        for secret in secrets:
            body = body.replace(secret, "[REDACTED]")
        return body

    def _host_headers(self, *, streaming: bool = False) -> dict[str, str]:
        if self._auth_headers is None:
            if self.endpoint == DEEPSEEK_MESSAGES_ENDPOINT:
                if self._api_key == DEEPSEEK_SENTINEL_KEY:
                    raise ValueError("inert sentinel cannot be a host credential")
                return {
                    "x-api-key": self._api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                    "Accept": "text/event-stream" if streaming else "application/json",
                }
            return {
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            }
        headers = self._auth_headers()
        if set(headers) != {"Authorization", "ChatGPT-Account-Id"}:
            raise ValueError("invalid host session headers")
        bearer = headers["Authorization"]
        account = headers["ChatGPT-Account-Id"]
        if not bearer.startswith("Bearer ") or not bearer[7:] or not account:
            raise ValueError("invalid host session headers")
        if any("\n" in value or "\r" in value for value in (bearer, account)):
            raise ValueError("invalid host session headers")
        return {**headers, "Content-Type": "application/json"}

    def _consume_request(self, size: int) -> bool:
        with self._lock:
            if self._used_requests >= self._limits.max_requests:
                return False
            if self._used_bytes + size > self._limits.max_total_bytes:
                return False
            self._used_requests += 1
            self._used_bytes += size
            return True

    def _consume_bytes(self, size: int) -> bool:
        with self._lock:
            if self._used_bytes + size > self._limits.max_total_bytes:
                return False
            self._used_bytes += size
            return True


def _valid_request(request: Any, endpoint: str, *, streaming: bool = False) -> bool:
    expected = {"method", "url", "headers", "body"}
    if streaming:
        expected.add("stream")
    if (
        not isinstance(request, dict)
        or set(request) != expected
        or (streaming and request["stream"] is not True)
    ):
        return False
    if request["method"] != "POST" or request["url"] != endpoint:
        return False
    headers = request["headers"]
    return (
        isinstance(headers, dict)
        and isinstance(request["body"], str)
        and all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items())
    )


def forward_https(
    endpoint: str,
    headers: dict[str, str],
    body: str,
    *,
    addresses: list[str] | None = None,
) -> tuple[int, str]:
    """Direct HTTPS transport: no env proxy, redirects, or peer chosen host."""
    host, path = _safe_endpoint(endpoint)
    resolved = list(addresses) if addresses is not None else public_addresses(host)
    connection = http.client.HTTPSConnection(host, timeout=20)

    def pinned_connect(
        _target: tuple[str, int], timeout: float, _source_address: Any = None
    ) -> socket.socket:
        return _connect_pinned(resolved, timeout)

    connection._create_connection = pinned_connect
    try:
        connection.request("POST", path, body=body.encode("utf-8"), headers=headers)
        response = connection.getresponse()
        payload = response.read(MAX_FRAME_BYTES + 1)
        if len(payload) > MAX_FRAME_BYTES:
            raise ValueError("provider response exceeds frame cap")
        return response.status, payload.decode("utf-8")
    finally:
        connection.close()


class _HTTPSChunks:
    def __init__(
        self,
        response: http.client.HTTPResponse,
        connection: http.client.HTTPSConnection,
    ) -> None:
        self.response = response
        self.connection = connection

    def __iter__(self) -> _HTTPSChunks:
        return self

    def __next__(self) -> bytes:
        try:
            chunk = self.response.read1(16_384)
        except Exception:
            self.close()
            raise
        if chunk:
            return chunk
        self.close()
        raise StopIteration

    def close(self) -> None:
        self.connection.close()


def forward_https_stream(
    endpoint: str,
    headers: dict[str, str],
    body: str,
    *,
    addresses: list[str] | None = None,
) -> tuple[int, Iterable[bytes]]:
    """Pin DNS and hold the TLS connection until the response iterator closes."""
    host, path = _safe_endpoint(endpoint)
    resolved = list(addresses) if addresses is not None else public_addresses(host)
    connection = http.client.HTTPSConnection(host, timeout=STREAM_READ_TIMEOUT_SECONDS)

    def pinned_connect(
        _target: tuple[str, int], timeout: float, _source_address: Any = None
    ) -> socket.socket:
        return _connect_pinned(resolved, timeout)

    connection._create_connection = pinned_connect
    try:
        connection.request("POST", path, body=body.encode("utf-8"), headers=headers)
        response = connection.getresponse()
    except Exception:
        connection.close()
        raise

    return response.status, _HTTPSChunks(response, connection)


class _Handler(socketserver.StreamRequestHandler):
    def setup(self) -> None:
        self.request.settimeout(5)
        super().setup()

    def handle(self) -> None:
        frame = self.rfile.readline(MAX_FRAME_BYTES + 1)
        if len(frame) > MAX_FRAME_BYTES or not frame.endswith(b"\n"):
            response = {"status": 413, "body": "request frame too large"}
        else:
            try:
                request = json.loads(frame)
                if isinstance(request, dict) and request.get("stream") is True:
                    self.server.policy.stream(
                        request, self.server.stream_forward, self._emit
                    )  # type: ignore[attr-defined]
                    return
                response = self.server.policy.handle(request, self.server.forward)  # type: ignore[attr-defined]
            except (UnicodeDecodeError, json.JSONDecodeError):
                response = _forbidden()
        self._emit(response)

    def _emit(self, response: dict[str, Any]) -> None:
        self.wfile.write((json.dumps(response, separators=(",", ":")) + "\n").encode())
        self.wfile.flush()


class ProxyServer(
    socketserver.ThreadingMixIn,
    getattr(socketserver, "UnixStreamServer", socketserver.BaseServer),
):
    daemon_threads = True

    def __init__(
        self,
        path: Path,
        policy: ProxyPolicy,
        forward: Forward = forward_https,
        *,
        resolve: Resolve | None = None,
    ) -> None:
        if not hasattr(socketserver, "UnixStreamServer"):
            raise OSError("Unix sockets require a Linux host")
        if path.exists():
            raise FileExistsError(path)
        self._socket_path = path
        if resolve is not None:
            policy._resolve = resolve
        self.policy = policy
        self.forward = forward
        self.stream_forward = forward_https_stream
        super().__init__(str(path), _Handler)
        path.chmod(0o660)

    def server_close(self) -> None:
        super().server_close()
        self._socket_path.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--socket", required=True, type=Path)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--api-key-env", required=True)
    parser.add_argument("--max-requests", type=int, default=100)
    parser.add_argument("--max-request-bytes", type=int, default=262_144)
    parser.add_argument("--max-response-bytes", type=int, default=524_288)
    parser.add_argument("--max-total-bytes", type=int, default=52_428_800)
    args = parser.parse_args(argv)
    key = os.environ.get(args.api_key_env, "")
    policy = ProxyPolicy(
        endpoint=args.endpoint,
        credentials=key,
        limits=ProxyLimits(
            args.max_requests,
            args.max_request_bytes,
            args.max_response_bytes,
            args.max_total_bytes,
        ),
    )
    with ProxyServer(args.socket, policy) as server:
        server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
