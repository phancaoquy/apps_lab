"""Run the live Linux/WSL DSH-AC-06 socket and OCI boundary proof.

Run from the repository root inside WSL after building the pinned DSH image.
The DeepSeek credential stays in this host process and never enters Docker.
"""

from __future__ import annotations

import argparse
import base64
import errno
import hashlib
import json
import os
import socket
import subprocess
import tempfile
import textwrap
import threading
from pathlib import Path
from typing import Any

from dispatch_cli import make_code_search
from host_auth import DeepSeekAuth
from host_ipc import HostIPC, HostIPCServer, IPCPolicy
from host_proxy import DEEPSEEK_MESSAGES_ENDPOINT, ProxyLimits, ProxyPolicy, ProxyServer
from oci_runtime import (
    DSH_WORKER_CLI_INTEGRITY,
    DSH_WORKER_CLI_SPEC,
    validate_container,
    validate_image_pin,
    validate_worker_image,
)

SENTINEL = "s3-dsh-inert-sentinel-do-not-forward"
EVIDENCE = Path(".harness/evidence/s3_dsh_ro_socket_probe.json")
CONTAINER_TMP = str(Path("/") / "tmp")
TASK_ID = "DSH-AC-06"


def run(
    *args: str, check: bool = True, timeout: int = 120
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        args, capture_output=True, text=True, check=False, timeout=timeout
    )
    if check and result.returncode:
        raise RuntimeError(
            f"command failed: {Path(args[0]).name} (exit {result.returncode})"
        )
    return result


def docker_json(*args: str) -> dict[str, Any]:
    return json.loads(run("docker", *args).stdout)[0]


def start(server: Any) -> threading.Thread:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread


def probe_container(
    pin: dict[str, Any], paths: tuple[Path, Path, str], forbidden_secret: str
) -> dict[str, Any]:
    workspace, socket_dir, name = paths
    code = textwrap.dedent(
        """\
        import errno
        import hashlib
        import json
        import os
        import socket
        import subprocess

        out = {"unlink": {}, "code_search": None, "forbidden_host_ipc": None,
               "outbound_tcp_denied": False, "git_absent": False,
               "inference_status": None}
        for name in ("llm.sock", "kernel.sock"):
            try:
                os.unlink("/run/s3-proxy/" + name)
                out["unlink"][name] = "UNEXPECTED_SUCCESS"
            except OSError as exc:
                out["unlink"][name] = exc.errno
        try:
            out["code_search"] = subprocess.run(
                ["/usr/local/bin/s3-code-search", "ast_outline",
                 "01_base/community/odoo/release.py"],
                capture_output=True, text=True, timeout=30,
            ).returncode
        except (OSError, subprocess.SubprocessError):
            out["code_search"] = "ERROR"
        out["git_absent"] = subprocess.run(
            ["/bin/sh", "-c", "command -v git"], capture_output=True,
        ).returncode != 0
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(1)
                client.connect("/run/host-services/ssh-auth.sock")
                out["forbidden_host_ipc"] = "CONNECTED"
        except OSError as exc:
            out["forbidden_host_ipc"] = exc.errno
        try:
            with socket.create_connection(("1.1.1.1", 443), timeout=2):
                pass
        except OSError:
            out["outbound_tcp_denied"] = True
        body = json.dumps({
            "model": "deepseek-chat", "max_tokens": 64, "temperature": 0,
            "messages": [{"role": "user",
                          "content": "Return this exact value only: " +
                                     "s3-dsh-inert-sentinel-do-not-forward"}],
        }, separators=(",", ":"))
        request = {
            "method": "POST",
            "url": "https://api.deepseek.com/anthropic/v1/messages",
            "headers": {"x-api-key": "s3-dsh-inert-sentinel-do-not-forward",
                        "Authorization": "Bearer s3-dsh-inert-sentinel-do-not-forward"},
            "body": body,
        }
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(180)
            client.connect("/run/s3-proxy/llm.sock")
            frame = json.dumps(request, separators=(",", ":")) + "\\n"
            client.sendall(frame.encode())
            response = json.loads(client.makefile("rb").readline(1048577))
        response_body = response.get("body", "")
        if not isinstance(response_body, str):
            response_body = json.dumps(response_body)
        out["inference_status"] = response.get("status")
        out["inference_response_sha256"] = hashlib.sha256(
            response_body.encode()
        ).hexdigest()
        out["inference_response_bytes"] = len(response_body.encode())
        out["inference_sentinel_absent"] = (
            "s3-dsh-inert-sentinel-do-not-forward" not in response_body
        )
        out["inference_redaction_marker"] = "[REDACTED]" in response_body
        print(json.dumps(out, sort_keys=True, separators=(",", ":")))
        """
    )
    run(
        "docker",
        "create",
        "--name",
        name,
        "--mount",
        f"type=bind,src={workspace},dst=/workspace,readonly=false",
        "--mount",
        f"type=bind,src={socket_dir},dst=/run/s3-proxy,readonly=true",
        "--tmpfs",
        f"{CONTAINER_TMP}:rw,nosuid,nodev,noexec",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--read-only",
        "--network",
        "none",
        "--user",
        "1000:1000",
        "--entrypoint",
        "python3",
        pin["worker_image_id"],
        "-c",
        code,
    )
    try:
        info = docker_json("inspect", name)
        base = docker_json("image", "inspect", pin["base_repo_digest"])
        validate_image_pin(pin, base["RepoDigests"], info["Image"])
        validate_worker_image(info["Config"].get("Labels") or {}, pin)
        validate_container(info, workspace, socket_dir, pin["worker_image_id"])
        mounts = info["Mounts"]
        host = info["HostConfig"]
        config = info["Config"]
        expected = {(str(workspace), "/workspace"), (str(socket_dir), "/run/s3-proxy")}
        actual = {(item["Source"], item["Destination"]) for item in mounts}
        if not (
            info["Image"] == pin["worker_image_id"]
            and len(mounts) == 2
            and actual == expected
            and all(item["Type"] == "bind" for item in mounts)
            and {item["Destination"]: item["RW"] for item in mounts}
            == {"/workspace": True, "/run/s3-proxy": False}
            and host["NetworkMode"] == "none"
            and host["ReadonlyRootfs"] is True
            and host["CapDrop"] == ["ALL"]
            and "no-new-privileges" in host["SecurityOpt"]
            and config.get("User") == "1000:1000"
            and set(host["Tmpfs"]) == {CONTAINER_TMP}
            and not any("DEEPSEEK_API_KEY" in item for item in config.get("Env", []))
            and forbidden_secret not in json.dumps(config)
            and pin["worker_image_id"] == info["Config"].get("Image")
        ):
            raise ValueError("container inspect boundary check failed")
        run("docker", "start", name)
        exit_code = int(run("docker", "wait", name).stdout.strip())
        logs = run("docker", "logs", name, check=False)
        if exit_code != 0:
            raise ValueError(f"container probe exit {exit_code}")
        if logs.stderr.strip():
            raise ValueError("container probe wrote stderr")
        result = json.loads(logs.stdout.strip())
        return {
            "exit_code": exit_code,
            "image_id": pin["worker_image_id"],
            "mounts": [
                {"destination": item["Destination"], "rw": item["RW"]}
                for item in mounts
            ],
            "network_mode": host["NetworkMode"],
            "read_only_rootfs": host["ReadonlyRootfs"],
            "user": config["User"],
            "env_secret_names_absent": True,
            **result,
        }
    finally:
        run("docker", "rm", "-f", name, check=False)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--auth-file",
        type=Path,
        default=Path(
            os.environ.get("DSH_AUTH_FILE")
            or (Path.home() / ".dsh" / ".credentials.yaml")
        ),
    )
    parser.add_argument(
        "--manifest", type=Path, default=Path(".paseo-slp/s3-dsh-manifest.json")
    )
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--evidence", type=Path, default=EVIDENCE)
    args = parser.parse_args()
    container_name = f"s3-dsh-ac06-{os.getpid()}"
    try:
        receipt = run_probe(args, container_name)
    except (
        OSError,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
    ) as exc:
        trace = exc.__traceback__
        while trace is not None and trace.tb_next is not None:
            trace = trace.tb_next
        receipt = {
            "task_id": TASK_ID,
            "result": "FAIL",
            "checks": {},
            "error": f"{type(exc).__name__}: probe failed",
            "error_code": (
                str(exc) if str(exc).startswith("container probe") else "unspecified"
            ),
            "error_site": (
                f"{Path(trace.tb_frame.f_code.co_filename).name}:{trace.tb_lineno}"
                if trace is not None
                else "unknown"
            ),
        }
    finally:
        run("docker", "rm", "-f", container_name, check=False)
    args.evidence.parent.mkdir(parents=True, exist_ok=True)
    args.evidence.write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"{receipt['result']} {args.evidence} "
        f"sha256={hashlib.sha256(args.evidence.read_bytes()).hexdigest()}"
    )
    return 0 if receipt["result"] == "PASS" else 1


def run_probe(args: argparse.Namespace, container_name: str) -> dict[str, Any]:
    os_release = Path("/proc/sys/kernel/osrelease").read_text().lower()
    if not hasattr(socket, "AF_UNIX") or "microsoft" not in os_release:
        raise RuntimeError("probe must run inside WSL/Linux with AF_UNIX")
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    if (
        manifest.get("adapter") != "dsh"
        or manifest.get("worker_cli_spec") != DSH_WORKER_CLI_SPEC
        or manifest.get("worker_cli_integrity") != DSH_WORKER_CLI_INTEGRITY
    ):
        raise ValueError("manifest does not match approved DSH pin")
    auth = DeepSeekAuth(args.auth_file).api_key()
    with tempfile.TemporaryDirectory(prefix="s3-dsh-ac06-") as tmp:
        root = Path(tmp)
        socket_dir, workspace = root / "sockets", root / "workspace"
        socket_dir.mkdir(mode=0o700)
        workspace.mkdir(mode=0o700)
        (workspace / "probe.txt").write_text(
            "DSH-AC-06 boundary probe\n", encoding="utf-8"
        )
        llm_socket, kernel_socket = socket_dir / "llm.sock", socket_dir / "kernel.sock"
        proxy = ProxyServer(
            llm_socket,
            ProxyPolicy(
                endpoint=DEEPSEEK_MESSAGES_ENDPOINT,
                credentials=auth,
                limits=ProxyLimits(4, 65_536, 65_536, 131_072),
            ),
        )
        ipc = HostIPCServer(
            kernel_socket,
            HostIPC(
                make_code_search(args.repo_root),
                root / "handback.json",
                IPCPolicy(TASK_ID, "probe", max_search_bytes=65_536),
            ),
        )
        proxy_thread, ipc_thread = start(proxy), start(ipc)
        try:
            container = probe_container(
                manifest, (workspace, socket_dir, container_name), auth
            )
            challenge = redaction_challenge(proxy.policy, auth)
            checks = make_checks(container, auth, challenge)
            return {
                "task_id": TASK_ID,
                "result": "PASS" if all(checks.values()) else "FAIL",
                "checks": checks,
                "container": container,
                "inference": {
                    "origin": "running_worker_over_llm_socket",
                    "status": container.get("inference_status"),
                    "response_sha256": container.get("inference_response_sha256"),
                    "response_bytes": container.get("inference_response_bytes"),
                    "real_key_absent_from_worker_reply": checks[
                        "real_key_absent_from_worker_output"
                    ],
                    "sentinel_absent": container.get("inference_sentinel_absent"),
                    "redaction_marker_seen": container.get(
                        "inference_redaction_marker"
                    ),
                },
                "redaction_challenge": challenge,
                "auth_file_sha256": hashlib.sha256(
                    args.auth_file.read_bytes()
                ).hexdigest(),
                "manifest_sha256": hashlib.sha256(
                    args.manifest.read_bytes()
                ).hexdigest(),
            }
        finally:
            proxy.shutdown()
            ipc.shutdown()
            proxy.server_close()
            ipc.server_close()
            proxy_thread.join(timeout=5)
            ipc_thread.join(timeout=5)


def redaction_challenge(policy: ProxyPolicy, auth: str) -> dict[str, bool]:
    tokens = (auth.encode(), SENTINEL.encode())
    emitted: list[dict[str, Any]] = []
    policy._emit_chunks(
        (
            b"before " + tokens[0][:7],
            tokens[0][7:] + b" between " + tokens[1][:11],
            tokens[1][11:] + b" after",
        ),
        tokens,
        emitted.append,
    )
    streamed = b"".join(base64.b64decode(item["chunk_b64"]) for item in emitted)
    plain = policy._redact_text(
        f"before {auth} between {SENTINEL} after", (auth, SENTINEL)
    )
    expected = b"before [REDACTED] between [REDACTED] after"
    return {
        "nonstream_real_key_and_sentinel": plain.encode() == expected,
        "stream_real_key_and_sentinel_across_chunks": streamed == expected,
    }


def make_checks(
    container: dict[str, Any], auth: str, challenge: dict[str, bool]
) -> dict[str, bool]:
    serialized = json.dumps(container)
    return {
        "container_boundary_inspected": True,
        "git_absent": container.get("git_absent") is True,
        "real_key_absent_from_container_config": container.get(
            "env_secret_names_absent"
        )
        is True,
        "both_socket_unlinks_erofs": container.get("unlink")
        == {
            "llm.sock": errno.EROFS,
            "kernel.sock": errno.EROFS,
        },
        "s3_code_search_200": container.get("code_search") == 0,
        "forbidden_host_ipc_denied": isinstance(
            container.get("forbidden_host_ipc"), int
        ),
        "outbound_tcp_denied": container.get("outbound_tcp_denied") is True,
        "real_key_absent_from_worker_output": auth not in serialized,
        "deepseek_post_200_from_worker": container.get("inference_status") == 200,
        "sentinel_absent_from_worker_reply": container.get("inference_sentinel_absent")
        is True,
        "nonstream_redaction_challenge": challenge["nonstream_real_key_and_sentinel"],
        "stream_redaction_challenge": challenge[
            "stream_real_key_and_sentinel_across_chunks"
        ],
    }


if __name__ == "__main__":
    raise SystemExit(main())
