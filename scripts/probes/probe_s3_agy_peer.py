"""Run a disposable, real agy edited-peer proof against a synthetic pinned base."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "harness/plugins/paseo-slp/scripts"
sys.path.insert(0, str(SCRIPTS))

import agy_runtime as agy
import run_peer
from scheduler import MultiAdapterScheduleHost, run_multi_adapter_schedule

ROOT = Path(__file__).resolve().parents[2]
UNIT = "02_modules/custom/anniversary_remind"
TARGET = f"{UNIT}/readme/USAGE.rst"
MODEL = "gemini-4-hydrogen-low"


def _git(repo: Path, *args: str, input_text: str | None = None) -> str:
    command = ["git", "-c", "core.longpaths=true", *args]
    if input_text is not None:
        command.extend(("-m", input_text.strip()))
    result = agy._run(command, cwd=repo, timeout=90)
    if result.returncode:
        raise ValueError(f"disposable git {args[0]} failed: {result.stderr[-500:]}")
    return result.stdout.strip()


def _copy(source: Path, dest: Path, relative: str) -> None:
    src = source / relative
    dst = dest / relative
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)
    else:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)


def _fixture(source: Path, dest: Path) -> str:
    _git(source, "clone", "--local", "--no-hardlinks", "--", str(source), str(dest))
    paths = [
        "02_modules/custom/anniversary_remind",
        "docs/00_raw_inputs/anniversary_remind.md",
        "docs/01_requirements/anniversary_remind.md",
        "docs/02_specs/anniversary_remind",
        ".agents/hooks.json",
        "harness/hooks/pre_tool_guard",
        "docs/06_project/approvals.jsonl",
        "docs/06_project/tasks.json",
        "docs/06_project/timeline.jsonl",
    ]
    for path in paths:
        _copy(source, dest, path)
    _git(dest, "add", "--", *paths)
    tree = _git(dest, "write-tree")
    parent = _git(dest, "rev-parse", "HEAD")
    sha = _git(
        dest, "-c", "user.name=AGY Probe", "-c",
        "user.email=agy-probe@example.invalid", "commit-tree", tree,
        "-p", parent, input_text="Disposable agy proof fixture\n",
    )
    _git(dest, "checkout", "--detach", sha)
    if _git(dest, "status", "--porcelain", "--untracked-files=all"):
        raise ValueError("disposable base is dirty")
    return sha


def _account_sha256(executable: str) -> str:
    import hashlib

    status = agy._run([executable, "login", "--status"], cwd=ROOT, timeout=15)
    if status.returncode or not status.stdout.startswith("Signed in as "):
        raise RuntimeError("agy cached sign-in missing")
    return hashlib.sha256(status.stdout.strip().encode()).hexdigest()


def _cleanup_fixture_worktrees(fixture: Path, report: dict) -> int:
    for path_text in report.get("created_worktrees", {}).values():
        path = Path(path_text)
        if path.exists():
            _git(fixture, "worktree", "remove", "--force", str(path))
    worktrees = _git(fixture, "worktree", "list", "--porcelain").split("worktree ")
    return 0 if len(worktrees) == 2 else 1


def main() -> int:
    executable = shutil.which("agy")
    if executable is None:
        raise RuntimeError("agy executable missing")
    account_sha256 = _account_sha256(executable)
    output = ROOT / ".harness/evidence/s3_agy_live_ac05_peer.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    receipt = {
        "schema_version": 1, "probe_id": "AGY-AC-05",
        "captured_utc": datetime.now(UTC).isoformat(),
        "agy_version": agy.AGY_VERSION, "status": "FAIL",
        "account_sha256": account_sha256,
        "source_base_commit": _git(ROOT, "rev-parse", "HEAD"),
        "synthetic_disposable_base": True, "orphan_worktrees": None,
    }
    with tempfile.TemporaryDirectory(prefix="s3-agy-ac05-") as temp:
        fixture = Path(temp) / "fixture"
        try:
            base = _fixture(ROOT, fixture)
            receipt["base_commit"] = base
            config = agy.AgyHostConfig(
                Path(executable), ROOT / ".venv", frozenset({MODEL}),
                timeout_seconds=180, print_timeout_seconds=90,
                account_sha256=account_sha256,
                trusted_repo_root=fixture,
            )
            request = {
                "base_commit": base, "max_parallel_agents": 1,
                "completed_tasks": [], "occupied_paths": [],
                "tasks": [{
                    "task_id": "S3-AGY-AC05", "target_unit": "anniversary_remind",
                    "unit_path": UNIT, "writable_paths": [TARGET],
                    "adapter": "agy", "model": MODEL, "depends_on": [],
                    "prompt": (
                        f"Use write_file exactly once to create {TARGET} with "
                        "exactly one line: Disposable agy peer proof. "
                        "Do not change any other file. Return ONLY the exact JSON "
                        "handback requested by the host, with changed_files as "
                        f"a one-item array containing {TARGET}. "
                        "Use JSON number 1 for schema_version. "
                        "Do not repeat the object or use Markdown fences."
                    ),
                }],
            }
            production_runner = run_peer.run_agy_peer
            production_handback = agy._handoff_response

            def capture_handback(raw: str, expected: dict, changed: set[str]) -> dict:
                receipt["response_prefix"] = raw[:300]
                receipt["response_length"] = len(raw)
                receipt["response_object_count"] = raw.count('"schema_version"')
                return production_handback(raw, expected, changed)

            agy._handoff_response = capture_handback

            def capture_failure(*args: object) -> dict:
                try:
                    result = production_runner(*args)
                    receipt["runtime_receipt"] = {
                        key: result[key] for key in (
                            "preflight", "tool_calls", "hook_audit_count",
                            "verify_scope", "remaining_goals", "hooks_sha256",
                            "cedar_sha256", "agy_version",
                        )
                    }
                    receipt.pop("response_prefix", None)
                    return result
                except Exception as exc:
                    receipt["runtime_error"] = f"{type(exc).__name__}: {exc}"
                    raise

            run_peer.run_agy_peer = capture_failure
            report = run_multi_adapter_schedule(
                fixture, request, "S3-AGY-AC05-LIVE",
                MultiAdapterScheduleHost(None, None, lambda _request: {}, config),
            )
            result = report.get("results", {}).get("S3-AGY-AC05", {})
            queue = report.get("merge_queue", [])
            receipt["scheduler_result"] = result
            receipt["merge_queue"] = queue
            receipt["trusted_scoped_verify"] = (
                queue[0].get("trusted_scoped_verify") if queue else None
            )
            receipt["status"] = (
                "PASS" if result.get("status") == "ACCEPTED"
                and len(queue) == 1 and queue[0].get("merge_owner") == "human"
                else "FAIL"
            )
            receipt["orphan_worktrees"] = _cleanup_fixture_worktrees(fixture, report)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            receipt["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            if fixture.exists():
                _git(fixture, "worktree", "prune")
    if receipt["orphan_worktrees"] != 0:
        receipt["status"] = "FAIL"
    output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": receipt["status"],
        "result": receipt.get("scheduler_result"),
        "orphan_worktrees": receipt["orphan_worktrees"],
    }))
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
