"""Trusted host path for one subscription-backed Codex peer."""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from candidate import _files
from host_auth import CODEX_SESSION_ENDPOINT, CodexSessionAuth
from host_ipc import HostIPC, HostIPCServer, IPCPolicy
from host_proxy import ProxyLimits, ProxyPolicy, ProxyServer
from oci_runtime import dispatch_worker, worker_command
from staging import stage_peer
from trusted_run import accept_staged_handback

CodeSearch = Callable[[dict[str, str]], dict[str, Any]]
DEFAULT_PROXY_LIMITS = ProxyLimits(64, 262_144, 1_048_576, 32_000_000)
DEFAULT_WORKER_TIMEOUT_SECONDS = 600


class CodexHostConfig(NamedTuple):
    pin: dict
    auth_file: Path
    proxy_limits: ProxyLimits = DEFAULT_PROXY_LIMITS
    worker_timeout_seconds: int = DEFAULT_WORKER_TIMEOUT_SECONDS


def _publish_verified_peer(repo_root: Path, peer: Path, stage: dict) -> None:
    """Leave an accepted diff in the scheduler-owned worktree for human merge."""
    unit_path = stage["unit_path"]
    base_commit = stage["base_commit"]
    baseline = stage["files"]
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo_root, check=True, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=repo_root, check=True, capture_output=True, text=True,
    ).stdout
    if head != base_commit or dirty:
        raise ValueError("scheduler worktree changed before publication")
    current = _files(peer, unit_path)
    for relative in baseline.keys() - current.keys():
        (repo_root / relative).unlink()
    for relative, content in current.items():
        destination = repo_root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)


def _read_handback(path: Path) -> dict:
    if not path.is_file():
        raise ValueError("worker did not submit a handback")
    return json.loads(path.read_text(encoding="utf-8"))


def _validate_peer_inputs(config: CodexHostConfig, code_search: CodeSearch) -> None:
    if not callable(code_search):
        raise TypeError("trusted code search callback required")
    if min(config.proxy_limits) <= 0:
        raise ValueError("invalid proxy limits")
    if (
        type(config.worker_timeout_seconds) is not int
        or config.worker_timeout_seconds <= 0
    ):
        raise ValueError("invalid worker timeout")


def run_codex_peer(
    repo_root: Path,
    config: CodexHostConfig,
    assignment: dict,
    code_search: CodeSearch,
) -> dict:
    """Stage, dispatch, stop, and verify one isolated peer; leave source intact."""
    _validate_peer_inputs(config, code_search)
    task_id = assignment["task_id"]
    target_unit = assignment["target_unit"]
    unit_path = assignment["unit_path"]
    base_commit = assignment["base_commit"]
    request = {
        "name": f"t019-{uuid.uuid4().hex}",
        "task_id": task_id,
        "target_unit": target_unit,
        "unit_path": unit_path,
        "base_commit": base_commit,
        "endpoint": CODEX_SESSION_ENDPOINT,
        "model": assignment["model"],
        "prompt": assignment["prompt"],
    }
    worker_command(request)
    auth = CodexSessionAuth(config.auth_file)
    auth.headers()
    with tempfile.TemporaryDirectory(prefix="t019-run-") as scratch:
        root = Path(scratch)
        peer = root / "peer"
        stage = stage_peer(repo_root, base_commit, unit_path, peer)
        expected = {**stage, "task_id": task_id, "target_unit": target_unit}
        socket_dir = root / "sockets"
        socket_dir.mkdir(mode=0o700)
        handback_path = root / "handback.json"
        policy = ProxyPolicy(
            endpoint=CODEX_SESSION_ENDPOINT,
            credentials=auth.headers,
            limits=config.proxy_limits,
        )
        kernel = HostIPC(code_search, handback_path, IPCPolicy(task_id, target_unit))
        with ProxyServer(socket_dir / "llm.sock", policy) as llm, HostIPCServer(socket_dir / "kernel.sock", kernel) as ipc:
            servers = (llm, ipc)
            threads = [threading.Thread(target=server.serve_forever, daemon=True) for server in servers]
            for thread in threads:
                thread.start()
            try:
                dispatch_worker(
                    config.pin,
                    peer,
                    socket_dir,
                    {**request, "stage_receipt": stage},
                    timeout_seconds=config.worker_timeout_seconds,
                )
            finally:
                for server in servers:
                    server.shutdown()
                for thread in threads:
                    thread.join(timeout=5)
        handback = _read_handback(handback_path)
        result = accept_staged_handback(repo_root, peer, expected, handback)
        if result == "ACCEPTED" and assignment.get("publish_to_worktree") is True:
            _publish_verified_peer(repo_root, peer, stage)
        return {"status": result, "task_id": task_id, "target_unit": target_unit,
                "base_commit": base_commit, "changed_files": handback["changed_files"],
                "worker_image_id": config.pin["worker_image_id"],
                "trusted_scoped_verify": "PASS" if result == "ACCEPTED" else "FAIL"}
