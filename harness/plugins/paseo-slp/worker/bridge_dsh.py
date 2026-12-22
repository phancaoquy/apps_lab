"""Run one DSH task behind the trusted per-peer inference and kernel sockets."""

from __future__ import annotations

import argparse
import base64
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

MAX_FRAME_BYTES = 1_048_576
INFERENCE_TIMEOUT_SECONDS = 180
RUN_TIMEOUT_SECONDS = 1800
LOCAL_MESSAGES_PATH = "/v1/messages"
DEEPSEEK_MESSAGES_ENDPOINT = "https://api.deepseek.com/anthropic/v1/messages"
DEEPSEEK_SENTINEL_KEY = "s3-dsh-inert-sentinel-do-not-forward"
SOCKET_PATH = Path("/run/s3-proxy/llm.sock")
KERNEL_SOCKET_PATH = Path("/run/s3-proxy/kernel.sock")
WORKSPACE = Path("/workspace")


class BridgeRequest(NamedTuple):
    method: str
    path: str
    body: bytes


def snapshot_tree(root: Path) -> dict[str, str]:
    """Hash regular workspace files and reject symlinks."""
    result: dict[str, str] = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError("peer tree contains a symlink")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return result


def changed_files(before: dict[str, str], after: dict[str, str]) -> list[str]:
    return sorted(
        path
        for path in before.keys() | after.keys()
        if before.get(path) != after.get(path)
    )


def _read_proxy_reply(source: Any) -> dict[str, Any] | None:
    line = source.readline(MAX_FRAME_BYTES + 1)
    if len(line) > MAX_FRAME_BYTES or not line.endswith(b"\n"):
        return None
    reply = json.loads(line)
    return reply if isinstance(reply, dict) else None


def _read_proxy_stream(source: Any, on_chunk: Callable[[bytes], None]) -> bool:
    received = 0
    while True:
        line = source.readline(MAX_FRAME_BYTES + 1)
        if len(line) > MAX_FRAME_BYTES or not line.endswith(b"\n"):
            return False
        item = json.loads(line)
        if item == {"done": True}:
            return True
        if (
            not isinstance(item, dict)
            or set(item) != {"chunk_b64"}
            or not isinstance(item["chunk_b64"], str)
        ):
            return False
        chunk = base64.b64decode(item["chunk_b64"], validate=True)
        received += len(chunk)
        if received > MAX_FRAME_BYTES:
            return False
        if chunk:
            on_chunk(chunk)


def _proxy_request(socket_path: Path, body: bytes) -> tuple[int, bytes] | None:
    if len(body) > MAX_FRAME_BYTES or not hasattr(socket, "AF_UNIX"):
        return None
    try:
        payload = {
            "method": "POST",
            "url": DEEPSEEK_MESSAGES_ENDPOINT,
            "headers": {},
            "body": body.decode("utf-8"),
        }
        frame = (json.dumps(payload, separators=(",", ":")) + "\n").encode()
        if len(frame) > MAX_FRAME_BYTES:
            return None
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(INFERENCE_TIMEOUT_SECONDS)
            client.connect(str(socket_path))
            client.sendall(frame)
            source = client.makefile("rb")
            reply = _read_proxy_reply(source)
            if reply is None or not isinstance(reply.get("status"), int):
                return None
            content = reply.get("body")
            if not isinstance(content, str):
                return None
            return reply["status"], content.encode("utf-8")
    except (OSError, UnicodeError, ValueError, KeyError, TypeError):
        return None


def _proxy_stream(
    socket_path: Path,
    body: bytes,
    on_start: Callable[[int], None],
    on_chunk: Callable[[bytes], None],
) -> bool:
    if len(body) > MAX_FRAME_BYTES or not hasattr(socket, "AF_UNIX"):
        return False
    try:
        payload = {
            "method": "POST",
            "url": DEEPSEEK_MESSAGES_ENDPOINT,
            "headers": {},
            "body": body.decode("utf-8"),
            "stream": True,
        }
        frame = (json.dumps(payload, separators=(",", ":")) + "\n").encode()
        if len(frame) > MAX_FRAME_BYTES:
            return False
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(INFERENCE_TIMEOUT_SECONDS)
            client.connect(str(socket_path))
            client.sendall(frame)
            source = client.makefile("rb")
            reply = _read_proxy_reply(source)
            if reply is None:
                return False
            if (
                not isinstance(reply, dict)
                or reply.get("stream") is not True
                or not isinstance(reply.get("status"), int)
            ):
                return False
            if not 200 <= reply["status"] < 300:
                return False
            on_start(reply["status"])
            return _read_proxy_stream(source, on_chunk)
    except (OSError, UnicodeError, ValueError, KeyError, TypeError):
        return False


def _send_json(
    handler: http.server.BaseHTTPRequestHandler, status: int, body: bytes
) -> None:
    handler.send_response(status)
    handler.send_header(
        "Content-Type",
        "text/event-stream" if body.startswith(b"data:") else "application/json",
    )
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:
        if self.path != LOCAL_MESSAGES_PATH:
            _send_json(self, 403, b"forbidden")
            return
        body = self._request_body()
        if body is None:
            return
        try:
            is_streaming = json.loads(body).get("stream") is True
        except (UnicodeError, ValueError, AttributeError):
            is_streaming = False
        if is_streaming:
            self._handle_stream(body)
            return
        reply = _proxy_request(SOCKET_PATH, body)
        if reply is None:
            _send_json(self, 502, b"proxy unavailable")
            return
        _send_json(self, reply[0], reply[1])

    def _request_body(self) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            length = -1
        if length < 0 or length > MAX_FRAME_BYTES:
            _send_json(self, 413, b"request too large")
            return None
        return self.rfile.read(length)

    def _handle_stream(self, body: bytes) -> None:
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

        if _proxy_stream(SOCKET_PATH, body, on_start, on_chunk):
            self.wfile.write(b"0\r\n\r\n")
        elif started:
            self.close_connection = True
        else:
            _send_json(self, 502, b"proxy unavailable")

    def do_GET(self) -> None:
        _send_json(self, 403, b"forbidden")

    def do_PUT(self) -> None:
        _send_json(self, 403, b"forbidden")

    def do_DELETE(self) -> None:
        _send_json(self, 403, b"forbidden")

    def do_HEAD(self) -> None:
        _send_json(self, 403, b"forbidden")

    def do_OPTIONS(self) -> None:
        _send_json(self, 403, b"forbidden")

    def do_PATCH(self) -> None:
        _send_json(self, 403, b"forbidden")

    def do_TRACE(self) -> None:
        _send_json(self, 403, b"forbidden")

    def log_message(self, _format: str, *args: Any) -> None:
        return


def query_code_search(socket_path: Path, mode: str, path: str) -> dict[str, Any]:
    """Query kernel.sock for bounded, comment-stripped Odoo source."""
    if (
        mode not in {"ast_outline", "code_stripped"}
        or not path
        or "\\" in path
        or "\n" in path
        or "\r" in path
    ):
        return {"status": 403, "error": "forbidden"}
    if not hasattr(socket, "AF_UNIX"):
        return {"status": 502, "error": "ipc unavailable"}
    frame = (
        json.dumps(
            {"method": "code_search", "mode": mode, "path": path}, separators=(",", ":")
        )
        + "\n"
    ).encode()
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
        return (
            reply
            if isinstance(reply, dict)
            else {"status": 502, "error": "ipc unavailable"}
        )
    except (OSError, ValueError, TypeError):
        return {"status": 502, "error": "ipc unavailable"}


def _run_code_search_cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="s3-code-search")
    parser.add_argument("mode", choices=("ast_outline", "code_stripped"))
    parser.add_argument("path")
    args = parser.parse_args(argv)
    reply = query_code_search(KERNEL_SOCKET_PATH, args.mode, args.path)
    result = reply.get("result")
    if (
        reply.get("status") == 200
        and isinstance(result, dict)
        and isinstance(result.get("text"), str)
    ):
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
    frame = (
        json.dumps({"method": "handback", "payload": payload}, separators=(",", ":"))
        + "\n"
    ).encode()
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


def _valid_model(value: str) -> bool:
    return value == "deepseek-flash"


def run_dsh(model: str, prompt: str) -> bool:
    """Run the pinned headless profile with a private DSH home and local proxy."""
    if not _valid_model(model) or not prompt.strip():
        return False
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        try:
            with tempfile.TemporaryDirectory(prefix="s3-dsh-") as dsh_home:
                env = {
                    "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                    "HOME": dsh_home,
                    "DSH_HOME": dsh_home,
                    "TMPDIR": dsh_home,
                    "LANG": "C.UTF-8",
                    "NO_COLOR": "1",
                    "DEEPSEEK_BASE_URL": f"http://127.0.0.1:{port}",
                    "DEEPSEEK_API_KEY": DEEPSEEK_SENTINEL_KEY,
                    "NARB_DISABLE_NATIVE_CACHE": "1",
                    "DSH_PERMISSION_MODE": "danger-full-access",
                    "DSH_TELEMETRY_DISABLED": "1",
                }
                completed = subprocess.run(
                    [
                        "dsh",
                        "--profile",
                        "headless",
                        "--permission-mode",
                        "danger-full-access",
                        "--approval-policy",
                        "never",
                        "--json",
                        "-",
                    ],
                    input=prompt,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    cwd=str(WORKSPACE),
                    env=env,
                    timeout=RUN_TIMEOUT_SECONDS,
                    check=False,
                )
            last_event: dict[str, Any] | None = None
            for line in completed.stdout.splitlines():
                try:
                    event = json.loads(line)
                except (UnicodeError, ValueError):
                    continue
                if isinstance(event, dict):
                    last_event = event
            final_reason = last_event.get("reason") if last_event else None
            return (
                completed.returncode == 0
                and last_event is not None
                and last_event.get("type") == "final"
                and isinstance(final_reason, dict)
                and final_reason.get("kind") == "completed"
            )
        except (OSError, subprocess.SubprocessError, UnicodeError):
            return False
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
    if args.endpoint != DEEPSEEK_MESSAGES_ENDPOINT:
        return 2
    try:
        before = snapshot_tree(WORKSPACE)
        passed = run_dsh(args.model, args.prompt)
        after = snapshot_tree(WORKSPACE)
        payload = {
            "schema_version": 1,
            "task_id": args.task_id,
            "target_unit": args.target_unit,
            "base_commit": args.base_commit,
            "status": "PASS" if passed else "FAIL",
            "changed_files": changed_files(before, after),
            "artifact_refs": [],
        }
    except (OSError, ValueError):
        return 1
    return 0 if send_handback(KERNEL_SOCKET_PATH, payload) and passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
