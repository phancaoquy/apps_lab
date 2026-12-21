"""Container-local HTTP bridge to the trusted per-peer inference Unix socket."""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlsplit

MAX_FRAME_BYTES = 1_048_576
INFERENCE_TIMEOUT_SECONDS = 180
LOCAL_RESPONSES_PATH = "/v1/responses"
SOCKET_PATH = Path("/run/s3-proxy/llm.sock")
KERNEL_SOCKET_PATH = Path("/run/s3-proxy/kernel.sock")
WORKSPACE = Path("/workspace")


class BridgeRequest(NamedTuple):
    endpoint: str
    method: str
    path: str
    headers: dict[str, str]
    body: bytes


def snapshot_tree(root: Path) -> dict[str, str]:
    """Hash regular peer files before and after the worker run."""
    result: dict[str, str] = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError("peer tree contains a symlink")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def changed_files(before: dict[str, str], after: dict[str, str]) -> list[str]:
    return sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))


def forward_inference(socket_path: Path, request: BridgeRequest) -> tuple[int, bytes]:
    """Forward one exact inference call; never send caller headers to host."""
    parsed = urlsplit(request.endpoint)
    if request.method != "POST" or request.path != LOCAL_RESPONSES_PATH or parsed.scheme != "https":
        return 403, b"forbidden"
    if len(request.body) > MAX_FRAME_BYTES:
        return 413, b"request too large"
    if not hasattr(socket, "AF_UNIX"):
        return 502, b"proxy unavailable"
    try:
        payload = {
            "method": "POST", "url": request.endpoint, "headers": {},
            "body": request.body.decode("utf-8"),
        }
        frame = (json.dumps(payload, separators=(",", ":")) + "\n").encode()
        if len(frame) > MAX_FRAME_BYTES:
            return 413, b"request too large"
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(INFERENCE_TIMEOUT_SECONDS)
            client.connect(str(socket_path))
            client.sendall(frame)
            response = client.makefile("rb").readline(MAX_FRAME_BYTES + 1)
        if len(response) > MAX_FRAME_BYTES or not response.endswith(b"\n"):
            return 502, b"proxy unavailable"
        reply: dict[str, Any] = json.loads(response)
        status, content = reply["status"], reply["body"]
        if not isinstance(status, int) or not 100 <= status <= 599 or not isinstance(content, str):
            raise ValueError("invalid proxy reply")
        return status, content.encode("utf-8")
    except (OSError, UnicodeError, ValueError, KeyError, TypeError):
        return 502, b"proxy unavailable"


def forward_inference_stream(
    socket_path: Path,
    request: BridgeRequest,
    on_start: Callable[[int], None],
    on_chunk: Callable[[bytes], None],
) -> bool:
    """Forward stream frames without collecting the response body."""
    parsed = urlsplit(request.endpoint)
    if request.method != "POST" or request.path != LOCAL_RESPONSES_PATH or parsed.scheme != "https":
        return False
    if len(request.body) > MAX_FRAME_BYTES or not hasattr(socket, "AF_UNIX"):
        return False
    try:
        payload = {"method": "POST", "url": request.endpoint, "headers": {}, "body": request.body.decode("utf-8"), "stream": True}
        frame = (json.dumps(payload, separators=(",", ":")) + "\n").encode()
        if len(frame) > MAX_FRAME_BYTES:
            return False
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(INFERENCE_TIMEOUT_SECONDS)
            client.connect(str(socket_path))
            client.sendall(frame)
            source = client.makefile("rb")
            first = json.loads(source.readline(MAX_FRAME_BYTES + 1))
            if not isinstance(first, dict) or first.get("stream") is not True or not isinstance(first.get("status"), int) or not 200 <= first["status"] < 300:
                return False
            on_start(first["status"])
            return _read_stream_frames(source, on_chunk)
    except (OSError, UnicodeError, ValueError, KeyError, TypeError, binascii.Error):
        return False


def _read_stream_frames(source: Any, on_chunk: Callable[[bytes], None]) -> bool:
    received = 0
    while True:
        line = source.readline(MAX_FRAME_BYTES + 1)
        if not line or len(line) > MAX_FRAME_BYTES or not line.endswith(b"\n"):
            return False
        reply = json.loads(line)
        if reply == {"done": True}:
            return True
        if not isinstance(reply, dict) or set(reply) != {"chunk_b64"} or not isinstance(reply["chunk_b64"], str):
            return False
        chunk = base64.b64decode(reply["chunk_b64"], validate=True)
        received += len(chunk)
        if received > MAX_FRAME_BYTES:
            return False
        if chunk:
            on_chunk(chunk)


def query_code_search(socket_path: Path, mode: str, path: str) -> dict[str, Any]:
    """Query host kernel.sock for comment/docstring-stripped base source."""
    if mode not in {"ast_outline", "code_stripped"} or not path or "\\" in path or "\n" in path or "\r" in path:
        return {"status": 403, "error": "forbidden"}
    if not hasattr(socket, "AF_UNIX"):
        return {"status": 502, "error": "ipc unavailable"}
    frame = (json.dumps({"method": "code_search", "mode": mode, "path": path}, separators=(",", ":")) + "\n").encode()
    if len(frame) > MAX_FRAME_BYTES:
        return {"status": 413, "error": "request too large"}
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(10)
            client.connect(str(socket_path))
            client.sendall(frame)
            response = client.makefile("rb").readline(MAX_FRAME_BYTES + 1)
        if len(response) > MAX_FRAME_BYTES or not response.endswith(b"\n"):
            return {"status": 502, "error": "ipc unavailable"}
        reply = json.loads(response)
        return reply if isinstance(reply, dict) else {"status": 502, "error": "ipc unavailable"}
    except (OSError, ValueError, TypeError):
        return {"status": 502, "error": "ipc unavailable"}


def _run_code_search_cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="s3-code-search")
    parser.add_argument("mode", choices=("ast_outline", "code_stripped"))
    parser.add_argument("path")
    args = parser.parse_args(argv)
    reply = query_code_search(KERNEL_SOCKET_PATH, args.mode, args.path)
    result = reply.get("result")
    if reply.get("status") == 200 and isinstance(result, dict) and isinstance(result.get("text"), str):
        sys.stdout.write(result["text"])
        if result["text"] and not result["text"].endswith("\n"):
            sys.stdout.write("\n")
        return 0
    sys.stderr.write(json.dumps(reply, sort_keys=True) + "\n")
    return 1


def send_handback(socket_path: Path, payload: dict[str, Any]) -> bool:
    """Submit one bounded handback to the separate kernel socket."""
    if not hasattr(socket, "AF_UNIX"):
        return False
    frame = (json.dumps({"method": "handback", "payload": payload}, separators=(",", ":")) + "\n").encode()
    if len(frame) > MAX_FRAME_BYTES:
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(5)
            client.connect(str(socket_path))
            client.sendall(frame)
            response = client.makefile("rb").readline(MAX_FRAME_BYTES + 1)
        return json.loads(response).get("status") == 200
    except (OSError, ValueError, TypeError):
        return False


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            length = -1
        if length < 0 or length > MAX_FRAME_BYTES:
            self.send_error(413)
            return
        request = BridgeRequest(self.server.endpoint, "POST", self.path, {}, self.rfile.read(length))  # type: ignore[attr-defined]
        try:
            stream = json.loads(request.body).get("stream") is True
        except (UnicodeError, ValueError, AttributeError):
            stream = False
        if stream:
            started = False

            def on_start(status: int) -> None:
                nonlocal started
                self.send_response(status)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                started = True

            def on_chunk(chunk: bytes) -> None:
                self.wfile.write(f"{len(chunk):X}\r\n".encode() + chunk + b"\r\n")
                self.wfile.flush()

            if forward_inference_stream(SOCKET_PATH, request, on_start, on_chunk):
                self.wfile.write(b"0\r\n\r\n")
                return
            if started:
                self.close_connection = True
                return
            self.send_error(502)
            return
        status, body = forward_inference(SOCKET_PATH, request)
        self.send_response(status)
        self.send_header("Content-Type", "text/event-stream" if body.startswith(b"data:") else "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        self.send_error(403)

    def log_message(self, _format: str, *args: Any) -> None:
        return


def run_codex(endpoint: str, model: str, prompt: str) -> int:
    """Run Codex with an empty home and a loopback-only custom provider."""
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler) as server:
        server.endpoint = endpoint
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        args = [
            "codex", "-c", 'model_provider="s3"',
            "-c", f'model_providers.s3.base_url="http://127.0.0.1:{port}/v1"',
            "-c", 'model_providers.s3.name="S3"',
            "-c", 'model_providers.s3.wire_api="responses"',
            "-c", "model_providers.s3.requires_openai_auth=false",
            "exec", "--ignore-user-config", "--skip-git-repo-check",
            # OCI is the enforced peer boundary. Nested user namespaces are
            # unavailable in the locked container, so Codex must not use bwrap.
            "--sandbox", "danger-full-access", "--model", model, prompt,
        ]
        try:
            with tempfile.TemporaryDirectory(prefix="t019-codex-") as codex_home:
                env = {"PATH": os.environ["PATH"], "HOME": codex_home, "CODEX_HOME": codex_home, "TMPDIR": codex_home, "LANG": "C.UTF-8"}
                return subprocess.run(args, cwd="/workspace", env=env, check=False).returncode
        finally:
            server.shutdown()
            thread.join(timeout=5)


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw and raw[0] == "--code-search":
        return _run_code_search_cli(raw[1:])
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--target-unit", required=True)
    parser.add_argument("--base-commit", required=True)
    args = parser.parse_args(raw)
    before = snapshot_tree(WORKSPACE)
    rc = run_codex(args.endpoint, args.model, args.prompt)
    after = snapshot_tree(WORKSPACE)
    payload = {
        "schema_version": 1, "task_id": args.task_id,
        "target_unit": args.target_unit, "base_commit": args.base_commit,
        "status": "PASS" if rc == 0 else "FAIL",
        "changed_files": changed_files(before, after), "artifact_refs": [],
    }
    return rc if send_handback(KERNEL_SOCKET_PATH, payload) else 1


if __name__ == "__main__":
    raise SystemExit(main())
