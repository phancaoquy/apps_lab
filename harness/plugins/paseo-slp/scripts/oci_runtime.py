"""Fail-closed Docker boundary for one S3 peer worker."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

BASE_REPO = "node"
TMP = (Path("/") / "tmp").as_posix()
SOCKET_DIR = "/run/s3-proxy"
SOCKET_NAMES = frozenset({"llm.sock", "kernel.sock"})
DEFAULT_WORKER_TIMEOUT_SECONDS = 600
CODEX_WORKER_CLI_SPEC = "@openai/codex@0.155.1"
DSH_WORKER_CLI_SPEC = "@deepseek-ai/dsh@0.2.2-rc.5"
DSH_WORKER_CLI_INTEGRITY = (
    "sha512-cNbp12tLYLUTXaVli7zwwMjzmmEVCD1PRldg4oKtXM4+lFYckcaliMS2"
    "PU/FoThB4iAN/fKOSID0nrtRZU4Gjw=="
)
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
SECRET_RE = re.compile(r"(?:KEY|TOKEN|AUTH|SECRET|PASS|CREDENTIAL)", re.IGNORECASE)
COMMIT_RE = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?\Z")
CODEX_ENDPOINTS = frozenset({
    "https://chatgpt.com/backend-api/codex/responses",
    "https://api.openai.com/v1/responses",
})
DSH_ENDPOINTS = frozenset({"https://api.deepseek.com/anthropic/v1/messages"})
OPENCODE_ENDPOINTS = frozenset({
    "https://openrouter.ai/api/v1/chat/completions",
    "https://api.openai.com/v1/chat/completions",
    "https://api.openai.com/v1/responses",
})
SUPPORTED_ADAPTERS = frozenset({"codex", "dsh"})
DISABLED_ADAPTERS = frozenset({"opencode"})


def reject_disabled_adapter(adapter: object) -> None:
    """Keep retired adapters recognizable while blocking every runtime entry."""
    if isinstance(adapter, str) and adapter in DISABLED_ADAPTERS:
        raise ValueError("adapter_disabled: opencode")


def validate_enabled_pin(pin: dict, adapter: object) -> None:
    """Bind an enabled request to its exact CLI identity."""
    reject_disabled_adapter(adapter)
    if not isinstance(pin, dict):
        raise TypeError("worker image pin missing")
    reject_disabled_adapter(pin.get("adapter"))
    if adapter == "codex":
        if (
            pin.get("adapter") not in (None, "codex")
            or pin.get("worker_cli_spec") != CODEX_WORKER_CLI_SPEC
        ):
            raise ValueError("worker adapter image mismatch")
    elif adapter == "dsh":
        if (pin.get("adapter") != "dsh"
                or pin.get("worker_cli_spec") != DSH_WORKER_CLI_SPEC
                or pin.get("worker_cli_integrity") != DSH_WORKER_CLI_INTEGRITY):
            raise ValueError("worker adapter image mismatch")
    else:
        raise ValueError("worker adapter image mismatch")


def validate_image_pin(pin: dict, base_repo_digests: list[str], worker_image_id: str) -> None:
    """Require both the resolved base RepoDigest and exact built worker image ID."""
    base = pin.get("base_repo_digest")
    worker = pin.get("worker_image_id")
    if (
        not isinstance(base, str)
        or not base.startswith(BASE_REPO + "@")
        or not DIGEST_RE.fullmatch(base.split("@", 1)[1])
        or base not in base_repo_digests
        or not isinstance(worker, str)
        or not DIGEST_RE.fullmatch(worker)
        or worker != worker_image_id
    ):
        raise ValueError("worker image digest mismatch or missing lock")


def validate_worker_image(labels: dict, pin: dict) -> None:
    """Tie the locked worker image to the approved base and CLI inputs."""
    adapter = pin.get("adapter", "codex")
    validate_enabled_pin(pin, adapter)
    if (
        labels.get("org.apps_lab.t019.base_repo_digest") != pin.get("base_repo_digest")
        or labels.get("org.apps_lab.t019.worker_cli") != pin.get("worker_cli_spec")
        or (labels.get("org.apps_lab.t019.adapter") != "dsh" if adapter == "dsh"
            else labels.get("org.apps_lab.t019.adapter") not in (None, "codex"))
        or (adapter == "dsh" and labels.get("org.apps_lab.t019.worker_cli_integrity")
            != DSH_WORKER_CLI_INTEGRITY)
    ):
        raise ValueError("worker image attestation mismatch")


def preflight_worker_image(pin: dict, adapter: str) -> None:
    """Attest the pinned images before creating a DSH peer worktree."""
    validate_enabled_pin(pin, adapter)
    base = pin.get("base_repo_digest")
    worker = pin.get("worker_image_id")
    if not isinstance(base, str) or not isinstance(worker, str):
        raise TypeError("worker image digest lock missing")
    base_info = _docker_json(base)
    worker_info = _docker_json(worker)
    validate_image_pin(pin, base_info["RepoDigests"], worker_info["Id"])
    validate_worker_image(worker_info["Config"]["Labels"], pin)


def validate_socket_directory(socket_dir: Path) -> None:
    """Require exactly two real sockets and no sibling or regular files."""
    if socket_dir.is_symlink() or not socket_dir.is_dir():
        raise ValueError("peer socket directory missing or linked")
    children = list(socket_dir.iterdir())
    if {child.name for child in children} != SOCKET_NAMES:
        raise ValueError("peer socket directory contains unexpected entries")
    if any(child.is_symlink() or not child.is_socket() for child in children):
        raise ValueError("peer socket directory contains a non-socket")


def worker_create_args(peer: Path, socket_dir: Path, image_id: str, name: str) -> list[str]:
    """Create only the peer tree and private two-socket directory binds."""
    return [
        "docker", "create", "--name", name,
        "--mount", f"type=bind,src={peer},dst=/workspace,readonly=false",
        "--mount", f"type=bind,src={socket_dir},dst={SOCKET_DIR},readonly=true",
        "--tmpfs", f"{TMP}:rw,nosuid,nodev,noexec",
        "--cap-drop=ALL", "--security-opt=no-new-privileges",
        "--read-only", "--network", "none", "--user", "1000:1000",
        image_id,
    ]


def validate_container(info: dict, peer: Path, socket_dir: Path, image_id: str) -> None:
    """Inspect before start; deny extra mounts, network, capabilities, or secrets."""
    mounts = info["Mounts"]
    host = info["HostConfig"]
    config = info["Config"]
    expected = {(str(peer), "/workspace"), (str(socket_dir), SOCKET_DIR)}
    actual = {(m["Source"], m["Destination"]) for m in mounts}
    mount_modes = {m["Destination"]: m["RW"] for m in mounts}
    env = config.get("Env", []) or []
    valid = (
        len(mounts) == 2
        and actual == expected
        and all(m["Type"] == "bind" for m in mounts)
        and mount_modes.get("/workspace") is True
        and mount_modes.get(SOCKET_DIR) is False
        and set(host["Tmpfs"]) == {TMP}
        and {"rw", "nosuid", "nodev", "noexec"}.issubset(set(host["Tmpfs"][TMP].split(",")))
        and not {"exec", "suid", "dev"}.intersection(host["Tmpfs"][TMP].split(","))
        and host["CapDrop"] == ["ALL"]
        and "no-new-privileges" in host["SecurityOpt"]
        and host["ReadonlyRootfs"] is True
        and host["NetworkMode"] == "none"
        and host.get("Privileged") is not True
        and config.get("User") == "1000:1000"
        and info.get("Image") == image_id
        and config.get("Image") == image_id
        and not any(SECRET_RE.search(item.split("=", 1)[0]) for item in env)
    )
    if not valid:
        raise ValueError("worker container boundary mismatch")


def _docker_json(*args: str) -> dict:
    output = subprocess.run(["docker", "image", "inspect", *args], check=True, capture_output=True, text=True)
    return json.loads(output.stdout)[0]


def validate_peer_tree(peer: Path, receipt: dict) -> None:
    """Match the complete peer tree against trusted filtered staging hashes."""
    unit = receipt.get("unit_path")
    files = receipt.get("files")
    if not isinstance(unit, str) or not re.fullmatch(r"02_modules/(apps|custom)/[A-Za-z0-9_]+", unit):
        raise ValueError("peer tree unit path is invalid")
    if not isinstance(files, dict) or not files:
        raise ValueError("peer tree receipt is empty")
    actual = {}
    for path in peer.rglob("*"):
        if path.is_symlink():
            raise ValueError("peer tree contains a symlink")
        relative = path.relative_to(peer).as_posix()
        if path.is_file():
            if not relative.startswith(unit + "/"):
                raise ValueError("peer tree has out-of-scope file")
            actual[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
        elif path.is_dir():
            if not (unit.startswith(relative + "/") or relative == unit or relative.startswith(unit + "/")):
                raise ValueError("peer tree has out-of-scope directory")
        else:
            raise ValueError("peer tree contains special file")
    if actual != files:
        raise ValueError("peer tree differs from stage receipt")


def worker_command(request: dict) -> list[str]:
    """Build only the pinned bridge invocation from assignment fields."""
    if "command" in request:
        raise ValueError("worker command override is forbidden")
    adapter = request.get("adapter", "codex")
    reject_disabled_adapter(adapter)
    if not isinstance(adapter, str) or adapter not in SUPPORTED_ADAPTERS:
        raise ValueError("unsupported worker adapter")
    allowed_endpoints = DSH_ENDPOINTS if adapter == "dsh" else CODEX_ENDPOINTS
    unit = request.get("unit_path")
    target = request.get("target_unit")
    endpoint = request.get("endpoint")
    parsed = urlsplit(endpoint) if isinstance(endpoint, str) else None
    if (
        not isinstance(unit, str)
        or not re.fullmatch(r"02_modules/(apps|custom)/[A-Za-z0-9_]+", unit)
        or target != unit.rsplit("/", 1)[-1]
        or not isinstance(request.get("task_id"), str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", request["task_id"])
        or not isinstance(request.get("base_commit"), str)
        or not COMMIT_RE.fullmatch(request["base_commit"])
        or parsed is None or parsed.scheme != "https" or not parsed.hostname
        or endpoint not in allowed_endpoints
        or parsed.query or parsed.fragment or parsed.username or parsed.password
        or not isinstance(request.get("model"), str) or not request["model"]
        or (adapter == "dsh" and request["model"] != "deepseek-flash")
        or not isinstance(request.get("prompt"), str) or not request["prompt"]
    ):
        raise ValueError("invalid worker assignment")
    return ["--endpoint", endpoint, "--model", request["model"], "--prompt", request["prompt"], "--task-id", request["task_id"], "--target-unit", target, "--base-commit", request["base_commit"]]


def _validate_dispatch_inputs(
    pin: dict, peer: Path, socket_dir: Path, request: dict,
) -> tuple[str, str]:
    validate_enabled_pin(pin, request.get("adapter", "codex"))
    base = pin.get("base_repo_digest")
    worker = pin.get("worker_image_id")
    if not isinstance(base, str) or not isinstance(worker, str):
        raise TypeError("worker image digest lock missing")
    base_info = _docker_json(base)
    worker_info = _docker_json(worker)
    validate_image_pin(pin, base_info["RepoDigests"], worker_info["Id"])
    validate_worker_image(worker_info["Config"]["Labels"], pin)
    if not peer.is_dir() or peer.is_symlink():
        raise ValueError("peer clone missing or linked")
    receipt = request.get("stage_receipt")
    if (
        not isinstance(receipt, dict)
        or receipt.get("base_commit") != request.get("base_commit")
        or receipt.get("unit_path") != request.get("unit_path")
    ):
        raise ValueError("stage receipt does not match assignment")
    validate_peer_tree(peer, receipt)
    validate_socket_directory(socket_dir)
    name = request["name"]
    if not isinstance(name, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", name,
    ):
        raise ValueError("invalid worker container name")
    return worker, name


def dispatch_worker(
    pin: dict,
    peer: Path,
    socket_dir: Path,
    request: dict,
    *,
    timeout_seconds: int = DEFAULT_WORKER_TIMEOUT_SECONDS,
) -> str:
    """Verify digest before each create, inspect the container, then start it."""
    reject_disabled_adapter(request.get("adapter", "codex"))
    if type(timeout_seconds) is not int or timeout_seconds <= 0:
        raise ValueError("invalid worker timeout")
    worker, name = _validate_dispatch_inputs(pin, peer, socket_dir, request)
    args = worker_create_args(peer, socket_dir, worker, name)
    subprocess.run([*args, *worker_command(request)], check=True, capture_output=True, text=True)
    try:
        inspect = subprocess.run(["docker", "inspect", name], check=True, capture_output=True, text=True)
        validate_container(json.loads(inspect.stdout)[0], peer, socket_dir, worker)
        subprocess.run(["docker", "start", name], check=True, capture_output=True, text=True)
        try:
            result = subprocess.run(
                ["docker", "wait", name],
                check=True, capture_output=True, text=True, timeout=timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError("worker execution timed out") from exc
        if int(result.stdout.strip()) != 0:
            raise ValueError("worker exit status is nonzero")
    finally:
        subprocess.run(["docker", "rm", "-f", name], check=False, capture_output=True, text=True)
    return name
