"""Narrow trusted-host bridge for peer code lookup and one handback."""

from __future__ import annotations

import json
import socketserver
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple

SEARCH_MODES = frozenset({"ast_outline", "code_stripped"})
SOURCE_EXTENSIONS = frozenset({".py", ".xml", ".js", ".css", ".scss"})
HANDBACK_FIELDS = frozenset(
    {"schema_version", "task_id", "target_unit", "base_commit", "status", "changed_files", "artifact_refs"}
)
MAX_FRAME_BYTES = 1_048_576


class IPCPolicy(NamedTuple):
    task_id: str
    target_unit: str
    max_search_bytes: int = 65_536


def _deny() -> dict[str, Any]:
    return {"status": 403, "error": "forbidden"}


def _source_path(raw: Any) -> bool:
    if not isinstance(raw, str) or len(raw) > 512 or "\\" in raw or ":" in raw:
        return False
    path = PurePosixPath(raw)
    parts = path.parts
    return (
        len(parts) >= 4
        and parts[:2] in (("01_base", "community"), ("01_base", "enterprise"))
        and all(part not in ("", ".", "..", ".git", "harness") for part in parts)
        and path.suffix in SOURCE_EXTENSIONS
        and not path.name.lower().endswith(("key.py", "secret.py"))
        and raw == path.as_posix()
    )


def _handback_payload(payload: Any) -> bool:
    if not isinstance(payload, dict) or set(payload) != HANDBACK_FIELDS:
        return False
    if payload["schema_version"] != 1 or payload["status"] not in ("PASS", "FAIL"):
        return False
    if not all(isinstance(payload[key], str) and payload[key] for key in ("task_id", "target_unit", "base_commit")):
        return False
    return all(
        isinstance(payload[key], list) and all(isinstance(item, str) for item in payload[key])
        for key in ("changed_files", "artifact_refs")
    )


class HostIPC:
    """Accept only two exact peer methods; the search callback stays on host."""

    def __init__(
        self,
        code_search: Callable[[dict[str, str]], dict[str, Any]],
        handback_path: Path,
        policy: IPCPolicy,
    ) -> None:
        if policy.max_search_bytes <= 0 or not policy.task_id or not policy.target_unit:
            raise ValueError("positive search cap and peer identity required")
        self._code_search = code_search
        self._handback_path = handback_path
        self._task_id = policy.task_id
        self._target_unit = policy.target_unit
        self._max_search_bytes = policy.max_search_bytes

    def handle(self, request: Any) -> dict[str, Any]:
        """Return a bounded response without exposing host exception details."""
        if not isinstance(request, dict):
            return _deny()
        try:
            if len(json.dumps(request, separators=(",", ":")).encode()) > MAX_FRAME_BYTES:
                return _deny()
            method = request.get("method")
            if method == "code_search":
                return self._search(request)
            if method == "handback":
                return self._handback(request)
        except (OSError, TypeError, ValueError, UnicodeError):
            return _deny()
        return _deny()

    def _search(self, request: dict[str, Any]) -> dict[str, Any]:
        if set(request) != {"method", "mode", "path"}:
            return _deny()
        if request["mode"] not in SEARCH_MODES or not _source_path(request["path"]):
            return _deny()
        query = {"mode": request["mode"], "path": request["path"]}
        result = self._code_search(query)
        if not isinstance(result, dict) or result.get("strip_comments") is not True:
            return _deny()
        if result.get("strip_docstrings") is not True or result.get("mode") != query["mode"]:
            return _deny()
        if result.get("path") != query["path"] or not isinstance(result.get("text"), str):
            return _deny()
        projected = {
            "mode": result["mode"],
            "path": result["path"],
            "text": result["text"],
            "strip_comments": True,
            "strip_docstrings": True,
        }
        if len(json.dumps(projected, separators=(",", ":")).encode()) > self._max_search_bytes:
            return _deny()
        return {"status": 200, "result": projected}

    def _handback(self, request: dict[str, Any]) -> dict[str, Any]:
        if set(request) != {"method", "payload"} or not _handback_payload(request["payload"]):
            return _deny()
        if request["payload"]["task_id"] != self._task_id or request["payload"]["target_unit"] != self._target_unit:
            return _deny()
        payload = json.dumps(request["payload"], sort_keys=True, separators=(",", ":"))
        if len(payload.encode()) > MAX_FRAME_BYTES:
            return _deny()
        with self._handback_path.open("x", encoding="utf-8") as stream:
            stream.write(payload + "\n")
        return {"status": 200, "result": "received"}


class _UnixHandler(socketserver.StreamRequestHandler):
    def setup(self) -> None:
        self.request.settimeout(5)
        super().setup()

    def handle(self) -> None:
        frame = self.rfile.readline(MAX_FRAME_BYTES + 1)
        if len(frame) > MAX_FRAME_BYTES or not frame.endswith(b"\n"):
            response = _deny()
        else:
            try:
                request = json.loads(frame)
                response = self.server.bridge.handle(request)  # type: ignore[attr-defined]
            except (UnicodeDecodeError, json.JSONDecodeError):
                response = _deny()
        self.wfile.write((json.dumps(response, separators=(",", ":")) + "\n").encode())


class HostIPCServer(socketserver.ThreadingMixIn, getattr(socketserver, "UnixStreamServer", socketserver.BaseServer)):
    """One JSON request per Unix socket connection; bind path is host-owned."""

    daemon_threads = True

    def __init__(self, path: Path, bridge: HostIPC) -> None:
        if not hasattr(socketserver, "UnixStreamServer"):
            raise OSError("Unix sockets are unavailable")
        if path.exists() or path.is_symlink():
            raise FileExistsError(path)
        self.bridge = bridge
        self.path = path
        super().__init__(str(path), _UnixHandler)
        path.chmod(0o660)

    def server_close(self) -> None:
        super().server_close()
        self.path.unlink(missing_ok=True)
