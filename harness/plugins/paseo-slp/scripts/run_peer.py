"""Host-side orchestration for pinned Codex and OpenCode OCI peer containers."""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from agy_runtime import AgyHostConfig
from agy_runtime import run_agy_peer as _run_agy_peer
from candidate import _files
from host_auth import (
    CODEX_SESSION_ENDPOINT,
    DEEPSEEK_MESSAGES_ENDPOINT,
    OPENROUTER_CHAT_ENDPOINT,
    CodexSessionAuth,
    DeepSeekAuth,
    OpenCodeAuth,
)
from host_ipc import HostIPC, HostIPCServer, IPCPolicy
from host_proxy import ProxyLimits, ProxyPolicy, ProxyServer
from oci_runtime import (
    dispatch_worker,
    preflight_worker_image,
    reject_disabled_adapter,
    validate_enabled_pin,
    worker_command,
)
from staging import stage_peer
from trusted_run import accept_staged_handback

CodeSearch = Callable[[dict[str, str]], dict[str, Any]]
SessionRefresher = Callable[[Path], None]
DEFAULT_PROXY_LIMITS = ProxyLimits(64, 262_144, 1_048_576, 32_000_000)
DEFAULT_WORKER_TIMEOUT_SECONDS = 600


class CodexHostConfig(NamedTuple):
    pin: dict
    auth_file: Path
    proxy_limits: ProxyLimits = DEFAULT_PROXY_LIMITS
    worker_timeout_seconds: int = DEFAULT_WORKER_TIMEOUT_SECONDS
    session_refresher: SessionRefresher | None = None


class OpenCodeHostConfig(NamedTuple):
    pin: dict
    auth_file: Path
    provider: str = "openrouter"
    endpoint: str = OPENROUTER_CHAT_ENDPOINT
    proxy_limits: ProxyLimits = DEFAULT_PROXY_LIMITS
    worker_timeout_seconds: int = DEFAULT_WORKER_TIMEOUT_SECONDS


class DshHostConfig(NamedTuple):
    pin: dict
    auth_file: Path
    endpoint: str = DEEPSEEK_MESSAGES_ENDPOINT
    proxy_limits: ProxyLimits = DEFAULT_PROXY_LIMITS
    worker_timeout_seconds: int = DEFAULT_WORKER_TIMEOUT_SECONDS


class _PeerRuntimeSpec(NamedTuple):
    pin: dict
    proxy_limits: ProxyLimits
    worker_timeout_seconds: int
    endpoint: str
    credentials: str | Callable[[], dict[str, str]]
    adapter: str


def _publish_verified_peer(repo_root: Path, peer: Path, stage: dict) -> None:
    """Copy a verified single-peer diff into its clean scheduler worktree."""
    unit_path = stage["unit_path"]
    base_commit = stage["base_commit"]
    baseline = stage["files"]
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=repo_root,
        check=True,
        capture_output=True,
        text=True,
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


def _validate_peer_spec(spec: _PeerRuntimeSpec, code_search: CodeSearch) -> None:
    if not callable(code_search):
        raise TypeError("trusted code search callback required")
    if min(spec.proxy_limits) <= 0:
        raise ValueError("invalid proxy limits")
    if type(spec.worker_timeout_seconds) is not int or spec.worker_timeout_seconds <= 0:
        raise ValueError("invalid worker timeout")


def _run_peer_common(
    repo_root: Path,
    spec: _PeerRuntimeSpec,
    assignment: dict,
    code_search: CodeSearch,
) -> dict:
    task_id = assignment["task_id"]
    target_unit = assignment["target_unit"]
    unit_path = assignment["unit_path"]
    base_commit = assignment["base_commit"]
    request = {
        "name": f"t019-{uuid.uuid4().hex}",
        "adapter": spec.adapter,
        "task_id": task_id,
        "target_unit": target_unit,
        "unit_path": unit_path,
        "base_commit": base_commit,
        "endpoint": spec.endpoint,
        "model": assignment["model"],
        "prompt": assignment["prompt"],
    }
    worker_command(request)
    with tempfile.TemporaryDirectory(prefix="t019-run-") as scratch:
        root = Path(scratch)
        peer = root / "peer"
        stage = stage_peer(repo_root, base_commit, unit_path, peer)
        expected = {**stage, "task_id": task_id, "target_unit": target_unit}
        socket_dir = root / "sockets"
        socket_dir.mkdir(mode=0o700)
        handback_path = root / "handback.json"
        policy = ProxyPolicy(
            endpoint=spec.endpoint,
            credentials=spec.credentials,
            limits=spec.proxy_limits,
        )
        kernel = HostIPC(code_search, handback_path, IPCPolicy(task_id, target_unit))
        with (
            ProxyServer(socket_dir / "llm.sock", policy) as llm,
            HostIPCServer(socket_dir / "kernel.sock", kernel) as ipc,
        ):
            servers = (llm, ipc)
            threads = [
                threading.Thread(target=server.serve_forever, daemon=True)
                for server in servers
            ]
            for thread in threads:
                thread.start()
            try:
                dispatch_worker(
                    spec.pin,
                    peer,
                    socket_dir,
                    {**request, "stage_receipt": stage},
                    timeout_seconds=spec.worker_timeout_seconds,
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
        return {
            "status": result,
            "adapter": spec.adapter,
            "task_id": task_id,
            "target_unit": target_unit,
            "base_commit": base_commit,
            "changed_files": handback["changed_files"],
            "worker_image_id": spec.pin["worker_image_id"],
            "trusted_scoped_verify": "PASS" if result == "ACCEPTED" else "FAIL",
        }


def run_codex_peer(
    repo_root: Path,
    config: CodexHostConfig,
    assignment: dict,
    code_search: CodeSearch,
) -> dict:
    """Run one pinned Codex peer over host-owned subscription auth sockets."""
    validate_enabled_pin(config.pin, "codex")
    auth = (
        CodexSessionAuth(config.auth_file, refresher=config.session_refresher)
        if config.session_refresher is not None
        else CodexSessionAuth(config.auth_file)
    )
    spec = _PeerRuntimeSpec(
        pin=config.pin,
        proxy_limits=config.proxy_limits,
        worker_timeout_seconds=config.worker_timeout_seconds,
        endpoint=CODEX_SESSION_ENDPOINT,
        credentials=auth.headers,
        adapter="codex",
    )
    _validate_peer_spec(spec, code_search)
    auth.headers()
    return _run_peer_common(repo_root, spec, assignment, code_search)


def run_opencode_peer(
    repo_root: Path,
    config: OpenCodeHostConfig,
    assignment: dict,
    code_search: CodeSearch,
) -> dict:
    """Run one pinned OpenCode peer over host-owned API-key proxy sockets."""
    reject_disabled_adapter("opencode")
    auth = OpenCodeAuth(config.auth_file, provider=config.provider)
    api_key = auth.api_key()
    spec = _PeerRuntimeSpec(
        pin=config.pin,
        proxy_limits=config.proxy_limits,
        worker_timeout_seconds=config.worker_timeout_seconds,
        endpoint=config.endpoint,
        credentials=api_key,
        adapter="opencode",
    )
    _validate_peer_spec(spec, code_search)
    return _run_peer_common(repo_root, spec, assignment, code_search)


def run_agy_peer(
    repo_root: Path,
    config: AgyHostConfig,
    assignment: dict,
    code_search: CodeSearch,
) -> dict:
    """Dispatch a pinned host worktree through the separate agy adapter."""
    return _run_agy_peer(repo_root, config, assignment, code_search)


def preflight_dsh(config: DshHostConfig) -> str:
    """Check DSH auth, endpoint, and image before staging a peer."""
    validate_enabled_pin(config.pin, "dsh")
    if config.endpoint != DEEPSEEK_MESSAGES_ENDPOINT:
        raise ValueError("unsupported DSH endpoint")
    if min(config.proxy_limits) <= 0:
        raise ValueError("invalid proxy limits")
    if (
        type(config.worker_timeout_seconds) is not int
        or config.worker_timeout_seconds <= 0
    ):
        raise ValueError("invalid worker timeout")
    api_key = DeepSeekAuth(config.auth_file).api_key()
    preflight_worker_image(config.pin, "dsh")
    return api_key


def run_dsh_peer(
    repo_root: Path,
    config: DshHostConfig,
    assignment: dict,
    code_search: CodeSearch,
) -> dict:
    """Run one pinned DSH OCI peer with host-owned DeepSeek credentials."""
    api_key = preflight_dsh(config)
    spec = _PeerRuntimeSpec(
        pin=config.pin,
        proxy_limits=config.proxy_limits,
        worker_timeout_seconds=config.worker_timeout_seconds,
        endpoint=config.endpoint,
        credentials=api_key,
        adapter="dsh",
    )
    _validate_peer_spec(spec, code_search)
    return _run_peer_common(repo_root, spec, assignment, code_search)
