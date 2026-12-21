"""Worker dispatch must fail closed on image and container boundary drift."""

import importlib.util
import json
import subprocess
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "harness/plugins/paseo-slp/scripts/oci_runtime.py"
SPEC = importlib.util.spec_from_file_location("t019_oci_runtime", SCRIPT)
assert SPEC and SPEC.loader
runtime = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runtime)

DIGEST = "sha256:" + "a" * 64
PIN = {"base_repo_digest": "node@" + DIGEST, "worker_image_id": "sha256:" + "b" * 64, "worker_cli_spec": "@openai/codex@0.155.1"}


def test_missing_or_mismatched_digest_blocks_dispatch():
    with pytest.raises(ValueError, match="digest"):
        runtime.validate_image_pin({"base_repo_digest": None, "worker_image_id": None}, [], "")
    with pytest.raises(ValueError, match="digest"):
        runtime.validate_image_pin(PIN, ["node@sha256:" + "c" * 64], PIN["worker_image_id"])


def test_matching_digest_and_image_id_allows_command():
    runtime.validate_image_pin(PIN, [PIN["base_repo_digest"]], PIN["worker_image_id"])
    args = runtime.worker_create_args(PurePosixPath("/peer/alpha"), PurePosixPath("/sockets/alpha"), PIN["worker_image_id"], "t019-alpha")
    command = " ".join(args)
    assert "--network none" in command
    assert "--cap-drop=ALL" in command
    assert "--security-opt=no-new-privileges" in command
    assert "--read-only" in args
    assert command.count("type=bind") == 2
    assert "src=/peer/alpha,dst=/workspace" in command
    assert "src=/sockets/alpha,dst=/run/s3-proxy" in command
    assert "type=bind,src=/sockets/alpha,dst=/run/s3-proxy,readonly=true" in args
    assert PIN["worker_image_id"] in args


def test_worker_command_allows_pinned_subscription_endpoint():
    command = runtime.worker_command({
        "task_id": "T019-A", "target_unit": "alpha", "unit_path": "02_modules/apps/alpha",
        "base_commit": "a" * 40,
        "endpoint": "https://chatgpt.com/backend-api/codex/responses",
        "model": "gpt-5", "prompt": "Work on alpha.",
    })
    assert command[:2] == ["--endpoint", "https://chatgpt.com/backend-api/codex/responses"]


def test_opencode_dispatch_rejects_before_image_inspect(tmp_path, monkeypatch):
    def unexpected(*_args, **_kwargs):
        raise AssertionError("OpenCode dispatch reached image inspect or Docker")

    monkeypatch.setattr(runtime, "_docker_json", unexpected)
    monkeypatch.setattr(runtime.subprocess, "run", unexpected)
    with pytest.raises(ValueError, match="adapter_disabled"):
        runtime.dispatch_worker(
            PIN, tmp_path / "missing-peer", tmp_path / "missing-sockets",
            {"adapter": "opencode", "name": "disabled"},
        )
    assert list(tmp_path.iterdir()) == []


def test_worker_image_must_attest_base_and_cli_pin():
    labels = {"org.apps_lab.t019.base_repo_digest": PIN["base_repo_digest"], "org.apps_lab.t019.worker_cli": "@openai/codex@0.155.1"}
    runtime.validate_worker_image(labels, PIN)
    forged_pin = {**PIN, "adapter": "codex", "worker_cli_spec": runtime.CODEX_WORKER_CLI_SPEC}
    labels["org.apps_lab.t019.adapter"] = "opencode"
    with pytest.raises(ValueError, match="attestation"):
        runtime.validate_worker_image(labels, forged_pin)
    labels.pop("org.apps_lab.t019.adapter")
    labels["org.apps_lab.t019.base_repo_digest"] = "node@" + "sha256:" + "c" * 64
    with pytest.raises(ValueError, match="attestation"):
        runtime.validate_worker_image(labels, PIN)


def test_inspect_rejects_extra_mount_or_network():
    info = {
        "Mounts": [
            {"Type": "bind", "Source": "/peer/alpha", "Destination": "/workspace", "RW": True},
            {"Type": "bind", "Source": "/sockets/alpha", "Destination": "/run/s3-proxy", "RW": False},
        ],
        "HostConfig": {"Tmpfs": {runtime.TMP: "rw,nosuid,nodev,noexec"}, "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges"], "ReadonlyRootfs": True, "NetworkMode": "none"},
        "Config": {"User": "1000:1000", "Env": ["NODE_VERSION=22"], "Image": PIN["worker_image_id"]},
        "Image": PIN["worker_image_id"],
    }
    runtime.validate_container(info, PurePosixPath("/peer/alpha"), PurePosixPath("/sockets/alpha"), PIN["worker_image_id"])
    info["Mounts"][1]["RW"] = True
    with pytest.raises(ValueError, match="boundary"):
        runtime.validate_container(info, PurePosixPath("/peer/alpha"), PurePosixPath("/sockets/alpha"), PIN["worker_image_id"])
    info["Mounts"][1]["RW"] = False
    info["HostConfig"]["Tmpfs"][runtime.TMP] = "rw,exec,suid,dev"
    with pytest.raises(ValueError, match="boundary"):
        runtime.validate_container(info, PurePosixPath("/peer/alpha"), PurePosixPath("/sockets/alpha"), PIN["worker_image_id"])
    info["HostConfig"]["Tmpfs"][runtime.TMP] = "rw,nosuid,nodev,noexec"
    info["Mounts"].append({"Type": "bind", "Source": "/peer/beta", "Destination": "/beta", "RW": True})
    with pytest.raises(ValueError, match="boundary"):
        runtime.validate_container(info, PurePosixPath("/peer/alpha"), PurePosixPath("/sockets/alpha"), PIN["worker_image_id"])
    info["Mounts"].pop()
    info["Image"] = "sha256:" + "c" * 64
    with pytest.raises(ValueError, match="boundary"):
        runtime.validate_container(info, PurePosixPath("/peer/alpha"), PurePosixPath("/sockets/alpha"), PIN["worker_image_id"])
    info["Image"] = PIN["worker_image_id"]
    info["Config"]["Image"] = "evil:latest"
    with pytest.raises(ValueError, match="boundary"):
        runtime.validate_container(info, PurePosixPath("/peer/alpha"), PurePosixPath("/sockets/alpha"), PIN["worker_image_id"])
    info["Config"]["Image"] = PIN["worker_image_id"]
    info["HostConfig"]["NetworkMode"] = "bridge"
    with pytest.raises(ValueError, match="boundary"):
        runtime.validate_container(info, PurePosixPath("/peer/alpha"), PurePosixPath("/sockets/alpha"), PIN["worker_image_id"])


def test_inspect_rejects_root_user_and_credential_env():
    info = {
        "Mounts": [
            {"Type": "bind", "Source": "/peer/alpha", "Destination": "/workspace", "RW": True},
            {"Type": "bind", "Source": "/sockets/alpha", "Destination": runtime.SOCKET_DIR, "RW": False},
        ],
        "HostConfig": {"Tmpfs": {runtime.TMP: "rw,nosuid,nodev,noexec"}, "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges"], "ReadonlyRootfs": True, "NetworkMode": "none"},
        "Config": {"User": "0", "Env": [], "Image": PIN["worker_image_id"]},
        "Image": PIN["worker_image_id"],
    }
    with pytest.raises(ValueError, match="boundary"):
        runtime.validate_container(info, PurePosixPath("/peer/alpha"), PurePosixPath("/sockets/alpha"), PIN["worker_image_id"])
    info["Config"]["User"] = "1000:1000"
    info["Config"]["Env"] = ["OPENAI_API_KEY=visible"]
    with pytest.raises(ValueError, match="boundary"):
        runtime.validate_container(info, PurePosixPath("/peer/alpha"), PurePosixPath("/sockets/alpha"), PIN["worker_image_id"])


@pytest.mark.parametrize("exit_code", [0, 13])
def test_dispatch_waits_and_rejects_failed_worker(tmp_path, monkeypatch, exit_code):
    peer = tmp_path / "peer"
    peer.mkdir()
    unit_file = peer / "02_modules/apps/alpha/__manifest__.py"
    unit_file.parent.mkdir(parents=True)
    unit_file.write_text("name = 'alpha'\n", encoding="utf-8")
    socket = tmp_path / "sockets"
    socket.mkdir()
    (socket / "llm.sock").touch()
    (socket / "kernel.sock").touch()
    monkeypatch.setattr(Path, "is_socket", lambda self: self.parent == socket)
    monkeypatch.setattr(
        runtime, "_docker_json",
        lambda image: {"RepoDigests": [PIN["base_repo_digest"]]}
        if image == PIN["base_repo_digest"] else {"Id": PIN["worker_image_id"], "Config": {"Labels": {"org.apps_lab.t019.base_repo_digest": PIN["base_repo_digest"], "org.apps_lab.t019.worker_cli": PIN["worker_cli_spec"]}}},
    )
    info = {
        "Mounts": [
            {"Type": "bind", "Source": str(peer), "Destination": "/workspace", "RW": True},
            {"Type": "bind", "Source": str(socket), "Destination": runtime.SOCKET_DIR, "RW": False},
        ],
        "HostConfig": {
            "Tmpfs": {runtime.TMP: "rw,nosuid,nodev,noexec"},
            "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges"],
            "ReadonlyRootfs": True, "NetworkMode": "none",
        },
        "Config": {"User": "1000:1000", "Env": [], "Image": PIN["worker_image_id"]},
        "Image": PIN["worker_image_id"],
    }
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        output = json.dumps([info]) if args[:2] == ["docker", "inspect"] else str(exit_code)
        return SimpleNamespace(stdout=output, returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    import hashlib

    request = {
        "name": "alpha", "task_id": "T019-A", "target_unit": "alpha",
        "base_commit": "a" * 40, "unit_path": "02_modules/apps/alpha",
        "endpoint": "https://api.openai.com/v1/responses", "model": "gpt-5",
        "prompt": "Implement the assigned unit.",
        "stage_receipt": {"base_commit": "a" * 40, "unit_path": "02_modules/apps/alpha", "files": {"02_modules/apps/alpha/__manifest__.py": hashlib.sha256(unit_file.read_bytes()).hexdigest()}},
    }
    if exit_code:
        with pytest.raises(ValueError, match="exit"):
            runtime.dispatch_worker(PIN, peer, socket, request)
    else:
        assert runtime.dispatch_worker(PIN, peer, socket, request) == "alpha"
    assert ["docker", "wait", "alpha"] in calls
    assert ["docker", "rm", "-f", "alpha"] in calls
    assert all("worker.py" not in " ".join(call) for call in calls)


def test_dispatch_rejects_unstaged_tree_and_arbitrary_command(tmp_path):
    import hashlib

    peer = tmp_path / "peer"
    source = peer / "02_modules/apps/alpha/__manifest__.py"
    source.parent.mkdir(parents=True)
    source.write_text("name = 'alpha'\n", encoding="utf-8")
    receipt = {"base_commit": "a" * 40, "unit_path": "02_modules/apps/alpha", "files": {"02_modules/apps/alpha/__manifest__.py": hashlib.sha256(source.read_bytes()).hexdigest()}}
    runtime.validate_peer_tree(peer, receipt)
    (peer / "harness").mkdir()
    with pytest.raises(ValueError, match="peer tree"):
        runtime.validate_peer_tree(peer, receipt)
    (peer / "harness").rmdir()
    source.write_text("tampered", encoding="utf-8")
    with pytest.raises(ValueError, match="peer tree"):
        runtime.validate_peer_tree(peer, receipt)
    with pytest.raises(ValueError, match="command"):
        runtime.worker_command({"command": ["sh"], "task_id": "T019-A"})


def test_socket_directory_rejects_regular_files_or_missing_socket(tmp_path, monkeypatch):
    socket_dir = tmp_path / "alpha"
    socket_dir.mkdir()
    for name in ("llm.sock", "kernel.sock"):
        (socket_dir / name).touch()
    monkeypatch.setattr(Path, "is_socket", lambda self: self.parent == socket_dir and self.name.endswith(".sock"))
    runtime.validate_socket_directory(socket_dir)
    (socket_dir / "secret.txt").touch()
    with pytest.raises(ValueError, match="socket"):
        runtime.validate_socket_directory(socket_dir)
    (socket_dir / "secret.txt").unlink()
    (socket_dir / "kernel.sock").unlink()
    with pytest.raises(ValueError, match="socket"):
        runtime.validate_socket_directory(socket_dir)


def test_dispatch_worker_times_out_and_removes_container(tmp_path, monkeypatch):
    import hashlib

    peer = tmp_path / "peer"
    unit_file = peer / "02_modules/apps/alpha/__manifest__.py"
    unit_file.parent.mkdir(parents=True)
    unit_file.write_text("name = 'alpha'\n", encoding="utf-8")
    sock = tmp_path / "sockets"
    sock.mkdir()
    (sock / "llm.sock").touch()
    (sock / "kernel.sock").touch()
    monkeypatch.setattr(Path, "is_socket", lambda self: self.parent == sock)
    monkeypatch.setattr(
        runtime, "_docker_json",
        lambda image: {"RepoDigests": [PIN["base_repo_digest"]]}
        if image == PIN["base_repo_digest"]
        else {"Id": PIN["worker_image_id"], "Config": {"Labels": {
            "org.apps_lab.t019.base_repo_digest": PIN["base_repo_digest"],
            "org.apps_lab.t019.worker_cli": PIN["worker_cli_spec"],
        }}},
    )
    info = {
        "Mounts": [
            {"Type": "bind", "Source": str(peer), "Destination": "/workspace", "RW": True},
            {"Type": "bind", "Source": str(sock), "Destination": runtime.SOCKET_DIR, "RW": False},
        ],
        "HostConfig": {
            "Tmpfs": {runtime.TMP: "rw,nosuid,nodev,noexec"},
            "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges"],
            "ReadonlyRootfs": True, "NetworkMode": "none",
        },
        "Config": {"User": "1000:1000", "Env": [], "Image": PIN["worker_image_id"]},
        "Image": PIN["worker_image_id"],
    }
    calls = []

    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        if args[:2] == ["docker", "wait"]:
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        output = json.dumps([info]) if args[:2] == ["docker", "inspect"] else "0"
        return SimpleNamespace(stdout=output, returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)
    request = {
        "name": "alpha-timeout", "task_id": "T019-A", "target_unit": "alpha",
        "base_commit": "a" * 40, "unit_path": "02_modules/apps/alpha",
        "endpoint": "https://api.openai.com/v1/responses", "model": "gpt-5",
        "prompt": "work",
        "stage_receipt": {"base_commit": "a" * 40, "unit_path": "02_modules/apps/alpha",
                          "files": {"02_modules/apps/alpha/__manifest__.py": hashlib.sha256(unit_file.read_bytes()).hexdigest()}},
    }
    with pytest.raises(ValueError, match="invalid worker timeout"):
        runtime.dispatch_worker(PIN, peer, sock, request, timeout_seconds=0)
    with pytest.raises(ValueError, match="timed out"):
        runtime.dispatch_worker(PIN, peer, sock, request, timeout_seconds=7)
    wait_call = next(kw for args, kw in calls if args[:2] == ["docker", "wait"])
    assert wait_call["timeout"] == 7
    assert any(args == ["docker", "rm", "-f", "alpha-timeout"] for args, _ in calls)
