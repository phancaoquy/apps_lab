"""Run the live DSH edited-peer proof in a disposable WSL checkout."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import traceback
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "harness/plugins/paseo-slp/scripts"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SCRIPTS))

import agy_runtime as agy
import host_proxy
import oci_runtime
import run_peer
import trusted_run
from run_peer import DshHostConfig
from scheduler import MultiAdapterScheduleHost, run_multi_adapter_schedule

FIXTURE = Path(tempfile.gettempdir()) / "s3-dsh-ac07-base"
UNIT = "02_modules/custom/anniversary_remind"
TARGET = f"{UNIT}/DSH_LIVE_PROOF.rst"
TASK_ID = "S3-DSH-AC07"
MODEL = "deepseek-flash"
APPENDED_LINE = "Disposable DSH peer proof."
AUTH_FILE = Path(
    os.environ.get("DSH_AUTH_FILE")
    or (Path.home() / ".dsh" / ".credentials.yaml")
)


def _git(repo: Path, *args: str) -> str:
    result = agy._run(["git", "-c", "core.longpaths=true", *args], cwd=repo, timeout=90)
    if result.returncode:
        raise RuntimeError(f"git {args[0]} failed")
    return result.stdout.strip()


def _docker_ids() -> set[str]:
    result = subprocess.run(
        ["docker", "ps", "-aq"], capture_output=True, text=True,
        check=False, timeout=30,
    )
    if result.returncode:
        raise RuntimeError("Docker container inventory failed")
    return set(filter(None, result.stdout.splitlines()))


def _runtime_dirs() -> set[str]:
    return {str(path) for path in Path(tempfile.gettempdir()).glob("t019-run-*")}


def _cleanup_worktrees(report: dict) -> int:
    for path_text in report.get("created_worktrees", {}).values():
        path = Path(path_text)
        if path.exists():
            _git(FIXTURE, "worktree", "remove", "--force", str(path))
    _git(FIXTURE, "worktree", "prune")
    worktree_listing = _git(FIXTURE, "worktree", "list", "--porcelain")
    lines = [
        line for line in worktree_listing.splitlines()
        if line.startswith("worktree ")
    ]
    return max(0, len(lines) - 1)


def main() -> int:  # noqa: C901 - one live proof owns receipt setup and cleanup
    output = ROOT / ".harness/evidence/s3_dsh_live_peer.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    receipt: dict = {
        "schema_version": 1,
        "probe_id": "DSH-AC-07",
        "captured_utc": datetime.now(UTC).isoformat(),
        "adapter": "dsh",
        "model": MODEL,
        "source_base_commit": None,
        "synthetic_disposable_base": True,
        "status": "FAIL",
    }
    baseline_containers: set[str] = set()
    baseline_runtime_dirs: set[str] = set()
    verify_proof: dict = {}
    model_observations: list[dict[str, object]] = []
    production_verify = trusted_run.run_scoped_verify
    production_handle = host_proxy.ProxyPolicy.handle
    production_stream = host_proxy.ProxyPolicy.stream
    production_dsh_runner = run_peer.run_dsh_peer
    production_subprocess_run = oci_runtime.subprocess.run
    stage = "fixture_preflight"

    def capture_verify(
        candidate_root: Path, target_unit: str, *, tool_root: Path | None = None,
    ) -> tuple[int, dict]:
        code, proof = production_verify(
            candidate_root, target_unit, tool_root=tool_root,
        )
        verify_proof.update({
            key: proof.get(key)
            for key in ("status", "scope", "remaining_goals", "active_goal")
        })
        return code, proof

    def observe_request(request: dict, *, endpoint: str, streaming: bool) -> None:
        try:
            payload = json.loads(request.get("body", ""))
        except (TypeError, ValueError):
            payload = {}
        model_observations.append({
            "endpoint": endpoint,
            "model": payload.get("model") if isinstance(payload, dict) else None,
            "streaming": streaming,
        })

    def capture_handle(self, request: dict, forward, *, resolve=None):
        observe_request(request, endpoint=self.endpoint, streaming=False)
        return production_handle(self, request, forward, resolve=resolve)

    def capture_stream(self, request: dict, forward, emit):
        observe_request(request, endpoint=self.endpoint, streaming=True)
        return production_stream(self, request, forward, emit)

    def capture_dsh_failure(*args):
        try:
            return production_dsh_runner(*args)
        except (OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:
            receipt["runtime_error_type"] = type(exc).__name__
            receipt["runtime_error_frames"] = [
                {
                    "file": Path(frame.filename).name,
                    "line": frame.lineno,
                    "function": frame.name,
                }
                for frame in traceback.extract_tb(exc.__traceback__)[-5:]
            ]
            raise

    def capture_worker_logs(command, *args, **kwargs):
        argv = command if isinstance(command, list) else []
        if len(argv) >= 3 and argv[:2] == ["docker", "rm"]:
            result = production_subprocess_run(
                ["docker", "logs", argv[-1]], capture_output=True,
                text=True, check=False, timeout=15,
            )
            log_bytes = (result.stdout + result.stderr).encode(
                "utf-8", errors="replace",
            )
            event_types: list[str] = []
            final_kind = None
            for line in log_bytes.decode("utf-8", errors="replace").splitlines():
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict) and isinstance(event.get("type"), str):
                    event_types.append(event["type"][:40])
                    reason = event.get("reason")
                    if event.get("type") == "final" and isinstance(reason, dict):
                        final_kind = reason.get("kind")
            receipt["worker_log_sha256"] = hashlib.sha256(log_bytes).hexdigest()
            receipt["worker_log_bytes"] = len(log_bytes)
            receipt["worker_log_event_types"] = event_types[-20:]
            receipt["worker_log_final_reason_kind"] = final_kind
            receipt["worker_log_has_proxy_unavailable"] = (
                b"proxy unavailable" in log_bytes
            )
            receipt["worker_log_has_module_error"] = b"ModuleNotFoundError" in log_bytes
            receipt["worker_log_has_unknown_option"] = (
                b"unknown option" in log_bytes.lower()
            )
        return production_subprocess_run(command, *args, **kwargs)

    trusted_run.run_scoped_verify = capture_verify
    host_proxy.ProxyPolicy.handle = capture_handle
    host_proxy.ProxyPolicy.stream = capture_stream
    run_peer.run_dsh_peer = capture_dsh_failure
    oci_runtime.subprocess.run = capture_worker_logs
    report: dict = {}
    try:
        if not FIXTURE.is_dir() or FIXTURE.is_symlink():
            raise RuntimeError("prepared disposable WSL fixture is missing or linked")
        if _git(FIXTURE, "status", "--porcelain", "--untracked-files=all"):
            raise RuntimeError("prepared disposable WSL fixture is dirty")
        base_target = FIXTURE / TARGET
        original_text = (
            base_target.read_text(encoding="utf-8") if base_target.is_file() else ""
        )
        expected_text = original_text
        if expected_text and not expected_text.endswith("\n"):
            expected_text += "\n"
        expected_text += APPENDED_LINE + "\n"
        receipt["source_base_commit"] = _git(FIXTURE, "rev-parse", "HEAD")
        receipt["expected_file_sha256"] = hashlib.sha256(
            expected_text.encode("utf-8"),
        ).hexdigest()
        baseline_containers = _docker_ids()
        baseline_runtime_dirs = _runtime_dirs()
        stage = "load_manifest"
        manifest_path = ROOT / ".paseo-slp/s3-dsh-manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        receipt["worker_image_id"] = manifest.get("worker_image_id")
        stage = "build_assignment"
        pin = {key: manifest[key] for key in (
            "base_repo_digest", "worker_image_id", "worker_cli_spec",
            "worker_cli_integrity", "adapter",
        )}
        config = DshHostConfig(pin, AUTH_FILE, worker_timeout_seconds=600)
        request = {
            "base_commit": receipt["source_base_commit"],
            "max_parallel_agents": 1,
            "completed_tasks": [],
            "occupied_paths": [],
            "tasks": [{
                "task_id": TASK_ID,
                "target_unit": "anniversary_remind",
                "unit_path": UNIT,
                "writable_paths": [TARGET],
                "adapter": "dsh",
                "model": MODEL,
                "depends_on": [],
                "prompt": (
                    f"Use write_file exactly once to set {TARGET} to this exact "
                    f"text value: {json.dumps(expected_text)}. Treat that as a "
                    "JSON string value, not as surrounding quote characters. "
                    "Create this new file with exactly that content. "
                    "Do not change any other file. "
                    "Return only the exact JSON handback requested by the host. "
                    f"Set changed_files to [{json.dumps(TARGET)}], "
                    "schema_version to number 1, "
                    "and do not repeat the object or use Markdown fences."
                ),
            }],
        }
        host = MultiAdapterScheduleHost(None, None, lambda _request: {}, dsh=config)
        stage = "run_multi_adapter_schedule"
        run_id = "S3-DSH-AC07-" + datetime.now(UTC).strftime("%Y%m%d%H%M%S")
        report = run_multi_adapter_schedule(FIXTURE, request, run_id, host)
        result = report.get("results", {}).get(TASK_ID, {})
        queue = report.get("merge_queue", [])
        worktree_text = report.get("created_worktrees", {}).get(TASK_ID, "/nonexistent")
        worktree = Path(worktree_text)
        target = worktree / TARGET
        content = target.read_bytes() if target.is_file() else b""
        receipt["result"] = result
        receipt["merge_queue"] = queue
        receipt["trusted_scoped_verify"] = verify_proof
        receipt["changed_file_sha256"] = (
            hashlib.sha256(content).hexdigest() if content else None
        )
        receipt["changed_file_matches_prompt"] = (
            content == expected_text.encode("utf-8")
        )
        receipt["changed_files"] = queue[0].get("changed_files", []) if queue else []
        receipt["outbound_model_observations"] = model_observations
        receipt["orphan_worktrees"] = _cleanup_worktrees(report)
        receipt["orphan_containers"] = sorted(_docker_ids() - baseline_containers)
        receipt["orphan_runtime_dirs"] = sorted(_runtime_dirs() - baseline_runtime_dirs)
        receipt["status"] = (
            "PASS"
            if result.get("status") == "ACCEPTED"
            and len(queue) == 1
            and queue[0].get("merge_owner") == "human"
            and queue[0].get("adapter") == "dsh"
            and queue[0].get("trusted_scoped_verify") == "PASS"
            and any(
                row.get("endpoint") == host_proxy.DEEPSEEK_MESSAGES_ENDPOINT
                and row.get("model") == MODEL
                for row in model_observations
            )
            and verify_proof.get("status") == "PASS"
            and verify_proof.get("remaining_goals") == 0
            and receipt["changed_files"] == [TARGET]
            and receipt["changed_file_matches_prompt"] is True
            and receipt["orphan_worktrees"] == 0
            and not receipt["orphan_containers"]
            and not receipt["orphan_runtime_dirs"]
            else "FAIL"
        )
        stage = "complete"
    except Exception as exc:  # noqa: BLE001 - always write a redacted failure receipt
        receipt["error"] = type(exc).__name__
        receipt["failure_stage"] = stage
        receipt["trusted_scoped_verify"] = verify_proof
        receipt["outbound_model_observations"] = model_observations
        if report:
            receipt["orphan_worktrees"] = _cleanup_worktrees(report)
        receipt["orphan_containers"] = sorted(_docker_ids() - baseline_containers)
        receipt["orphan_runtime_dirs"] = sorted(_runtime_dirs() - baseline_runtime_dirs)
    finally:
        trusted_run.run_scoped_verify = production_verify
        host_proxy.ProxyPolicy.handle = production_handle
        host_proxy.ProxyPolicy.stream = production_stream
        run_peer.run_dsh_peer = production_dsh_runner
        oci_runtime.subprocess.run = production_subprocess_run

    receipt_bytes = (
        json.dumps(receipt, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")
    output.write_bytes(receipt_bytes)
    summary = {
        "status": receipt["status"],
        "changed_file_matches_prompt": receipt.get("changed_file_matches_prompt"),
        "trusted_scoped_verify": receipt.get("trusted_scoped_verify"),
        "orphan_worktrees": receipt.get("orphan_worktrees"),
        "orphan_containers": receipt.get("orphan_containers"),
        "orphan_runtime_dirs": receipt.get("orphan_runtime_dirs"),
        "receipt_sha256": hashlib.sha256(receipt_bytes).hexdigest(),
    }
    print(json.dumps(summary, sort_keys=True))
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
