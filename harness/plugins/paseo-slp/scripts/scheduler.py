"""Deterministic, read-only Stage 3 worktree scheduling preview."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Any, NamedTuple

from harness.config import load_harness_config

_COMMIT = re.compile(r"[0-9a-f]{40}")
_TASK_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
_SEGMENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
_UNIT = re.compile(r"02_modules/(?:apps|custom)/[A-Za-z0-9_]+")
SUPPORTED_ADAPTERS = frozenset({"codex", "agy", "dsh"})


class CodexScheduleHost(NamedTuple):
    config: Any
    code_search: Callable[[dict[str, str]], dict[str, Any]]


class MultiAdapterScheduleHost(NamedTuple):
    codex: Any | None
    opencode: Any | None
    code_search: Callable[[dict[str, str]], dict[str, Any]]
    agy: Any | None = None
    dsh: Any | None = None


def _path(raw: str) -> tuple[str, ...]:
    if not isinstance(raw, str) or not raw or "\\" in raw:
        raise ValueError("invalid repository-relative path")
    parts = raw.split("/")
    if any(part in {".", ".."} or not _SEGMENT.fullmatch(part) for part in parts):
        raise ValueError("invalid repository-relative path")
    return tuple(part.casefold() for part in parts)


def _overlap(left: tuple[str, ...], right: tuple[str, ...]) -> bool:
    return left[: len(right)] == right or right[: len(left)] == left


def _task(row: Any) -> dict[str, Any]:
    if not isinstance(row, dict) or not _TASK_ID.fullmatch(str(row.get("task_id", ""))):
        raise ValueError("invalid task ID")
    unit = row.get("unit_path")
    target = row.get("target_unit")
    if not isinstance(unit, str) or not _UNIT.fullmatch(unit) or target != unit.rsplit("/", 1)[-1]:
        raise ValueError("invalid task unit")
    paths = row.get("writable_paths")
    if not isinstance(paths, list) or not paths:
        raise ValueError("task needs writable paths")
    unit_parts = _path(unit)
    checked_paths = [_path(path) for path in paths]
    if any(path[: len(unit_parts)] != unit_parts for path in checked_paths):
        raise ValueError("writable path leaves assigned unit")
    deps = row.get("depends_on")
    if not isinstance(deps, list) or any(
        not isinstance(dep, str) or not _TASK_ID.fullmatch(dep) for dep in deps
    ):
        raise ValueError("invalid dependencies")
    if len(deps) != len(set(deps)):
        raise ValueError("invalid dependencies")
    if not isinstance(row.get("adapter"), str):
        raise TypeError("invalid adapter")
    if row["adapter"] == "agy" and {
        "args", "command", "command_override", "env", "environment", "flags", "settings",
    }.intersection(row):
        raise ValueError("agy command or environment overrides are denied")
    if not isinstance(row.get("model"), str) or not row["model"]:
        raise ValueError("invalid model")
    if not isinstance(row.get("prompt"), str) or not row["prompt"]:
        raise ValueError("invalid prompt")
    return {**row, "_paths": checked_paths}


def _reject_disabled_schedule_adapters(raw_tasks: Any) -> None:
    if isinstance(raw_tasks, list):
        for row in raw_tasks:
            if isinstance(row, dict) and row.get("adapter") == "opencode":
                raise ValueError("adapter_disabled: opencode")


def _validated_request(request: dict[str, Any]) -> tuple[str, int, list[dict[str, Any]], set[str], list[tuple[str, ...]]]:
    if not isinstance(request, dict):
        raise TypeError("invalid schedule request")
    raw_tasks = request.get("tasks")
    _reject_disabled_schedule_adapters(raw_tasks)
    commit = request.get("base_commit")
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        raise ValueError("base revision must be a full commit SHA")
    limit = request.get("max_parallel_agents")
    if type(limit) is not int or limit < 1 or limit > 2:
        raise ValueError("scheduler permits at most two peers")
    completed = request.get("completed_tasks")
    occupied = request.get("occupied_paths")
    if not isinstance(raw_tasks, list) or not raw_tasks or not isinstance(completed, list) or not isinstance(occupied, list):
        raise ValueError("invalid task or occupancy list")
    tasks = sorted((_task(row) for row in raw_tasks), key=lambda row: row["task_id"])
    by_id = {row["task_id"]: row for row in tasks}
    if len(by_id) != len(tasks) or any(not isinstance(item, str) for item in completed) or len(completed) != len(set(completed)):
        raise ValueError("duplicate task ID")
    if any(not isinstance(task_id, str) or not _TASK_ID.fullmatch(task_id) for task_id in completed):
        raise ValueError("invalid completed task ID")
    done = set(completed)
    graph: dict[str, list[str]] = {}
    for row in tasks:
        unknown = set(row["depends_on"]) - by_id.keys() - done
        if unknown:
            raise ValueError("unknown dependency")
        graph[row["task_id"]] = [dep for dep in row["depends_on"] if dep in by_id]
    try:
        list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError("cyclic task dependencies") from exc
    return commit, limit, tasks, done, [_path(path) for path in occupied]


def _hold_reason(
    row: dict[str, Any], done: set[str], used_paths: list[tuple[str, ...]],
    remaining_slots: int,
) -> dict[str, Any] | None:
    task_id = row["task_id"]
    waiting = sorted(set(row["depends_on"]) - done)
    if waiting:
        return {"task_id": task_id, "reason": "dependency_pending", "waiting_for": waiting}
    if row["adapter"] not in SUPPORTED_ADAPTERS:
        return {"task_id": task_id, "reason": "adapter_unsupported"}
    if any(_overlap(path, used) for path in row["_paths"] for used in used_paths):
        return {"task_id": task_id, "reason": "scope_overlap"}
    if remaining_slots <= 0:
        return {"task_id": task_id, "reason": "peer_limit"}
    return None


def plan_schedule(request: dict[str, Any]) -> dict[str, Any]:
    """Preview at most two Codex peers without touching Git, locks, or state."""
    commit, limit, tasks, done, used_paths = _validated_request(request)
    assignments: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    for row in tasks:
        if row["task_id"] in done:
            continue
        hold = _hold_reason(row, done, used_paths, limit - len(assignments))
        if hold is not None:
            pending.append(hold)
            continue
        assignments.append({key: row[key] for key in (
            "task_id", "target_unit", "unit_path", "writable_paths", "adapter", "model", "prompt"
        )})
        used_paths.extend(row["_paths"])
    return {"mode": "preview", "base_commit": commit, "assignments": assignments, "pending": pending}


def _git(root: Path, *args: str) -> str:
    prefix = ["git", "-c", "core.longpaths=true"] if os.name == "nt" else ["git"]
    result = subprocess.run(
        [*prefix, *args], cwd=root, check=True, capture_output=True, text=True, timeout=60,
    )
    return result.stdout.strip()


def _write_report(path: Path, report: dict[str, Any]) -> None:
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(report, handle, sort_keys=True, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def _accepted_result(result: Any, assignment: dict[str, Any], base: str) -> bool:
    if not isinstance(result, dict) or result.get("status") != "ACCEPTED":
        return False
    if (
        result.get("task_id") != assignment["task_id"]
        or result.get("target_unit") != assignment["target_unit"]
        or result.get("base_commit") != base
        or result.get("trusted_scoped_verify") != "PASS"
    ):
        return False
    adapter = assignment["adapter"]
    if adapter in {"codex", "dsh"}:
        if not isinstance(result.get("worker_image_id"), str) or not re.fullmatch(
            r"sha256:[0-9a-f]{64}", result["worker_image_id"],
        ):
            return False
    elif adapter == "agy":
        if (
            result.get("agy_version") != "1.6.1"
            or any(
                not isinstance(result.get(field), str)
                or not re.fullmatch(r"[0-9a-f]{64}", result[field])
                for field in ("hooks_sha256", "cedar_sha256")
            )
        ):
            return False
    else:
        return False
    changed = result.get("changed_files")
    if not isinstance(changed, list) or not changed or any(not isinstance(path, str) for path in changed):
        return False
    if len(changed) != len(set(changed)):
        return False
    allowed = [_path(path) for path in assignment["writable_paths"]]
    try:
        return all(any(path[: len(scope)] == scope for scope in allowed) for path in map(_path, changed))
    except ValueError:
        return False


def _check_live_gate(root: Path, request: dict[str, Any]) -> None:
    config = load_harness_config(root)
    outer = config.get("outer_loop", {})
    if not outer.get("enabled"):
        raise ValueError("outer_loop is disabled; live scheduling is blocked")
    if outer.get("max_parallel_agents", 2) < request["max_parallel_agents"]:
        raise ValueError("scheduler limit exceeds configured peer cap")
    base = request["base_commit"]
    if _git(root, "rev-parse", "--verify", f"{base}^{{commit}}") != base:
        raise ValueError("base revision is not a commit")


def _runs_root(root: Path) -> Path:
    harness_dir = root / ".harness"
    runs_dir = harness_dir / "runs"
    if harness_dir.is_symlink() or runs_dir.is_symlink():
        raise ValueError("scheduler state directory is linked")
    runs_dir.mkdir(parents=True, exist_ok=True)
    if runs_dir.resolve().parent != root / ".harness":
        raise ValueError("scheduler state leaves repository")
    return runs_dir


@contextmanager
def _schedule_lock(root: Path):
    """Allow one scheduling batch per repository, including scope claims."""
    lock = _runs_root(root) / ".t026-scheduler.lock"
    if lock.is_symlink() or (lock.exists() and not lock.is_file()):
        raise ValueError("scheduler lock path is unsafe")
    try:
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        handle = os.fdopen(os.open(lock, flags, 0o600), "r+b")
    except OSError as exc:
        raise ValueError("another scheduler run owns repository scopes") from exc
    try:
        try:
            _acquire_lock(handle)
        except OSError as exc:
            raise ValueError("another scheduler run owns repository scopes") from exc
        try:
            yield
        finally:
            _release_lock(handle)
    finally:
        handle.close()


def _acquire_lock(handle: Any) -> None:
    handle.seek(0)
    if not handle.read(1):
        handle.seek(0)
        handle.write(b"\0")
        handle.flush()
    handle.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _release_lock(handle: Any) -> None:
    handle.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _new_report(root: Path, run_id: str, plan: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    run_root = _runs_root(root) / run_id
    if run_root.exists() or run_root.is_symlink():
        raise ValueError("run directory already exists")
    run_root.mkdir(parents=True)
    (run_root / "worktrees").mkdir()
    report: dict[str, Any] = {
        "status": "RUNNING", "base_commit": plan["base_commit"], "pending": plan["pending"],
        "created_worktrees": {}, "results": {}, "merge_queue": [],
    }
    report_path = run_root / "report.json"
    _write_report(report_path, report)
    return report_path, report


def _start_worktree(
    root: Path, report_path: Path, report: dict[str, Any], assignment: dict[str, Any],
) -> Path | None:
    task_id = assignment["task_id"]
    path = report_path.parent / "worktrees" / task_id
    try:
        _git(root, "worktree", "add", "--detach", str(path), report["base_commit"])
        if _git(path, "rev-parse", "HEAD") != report["base_commit"]:
            raise ValueError("worktree revision mismatch")
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired, ValueError):
        report["results"][task_id] = {"status": "FAILED", "reason": "worktree_creation"}
        _write_report(report_path, report)
        return None
    report["created_worktrees"][task_id] = str(path)
    _write_report(report_path, report)
    return path


def _matches_worktree_diff(path: Path, result: dict[str, Any], base: str) -> bool:
    if _git(path, "rev-parse", "HEAD") != base:
        return False
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=path, check=True, capture_output=True, text=True, timeout=60,
    ).stdout
    rows = status.splitlines()
    actual = {row[3:] for row in rows if len(row) > 3 and row[:2] in {" M", " D", "??", "M ", "D "}}
    return len(actual) == len(rows) and actual == set(result["changed_files"])


def _collect_result(
    report_path: Path, report: dict[str, Any], assignment: dict[str, Any], future: Any,
) -> None:
    task_id = assignment["task_id"]
    failure = future.exception()
    if failure is not None:
        report["results"][task_id] = {"status": "FAILED", "reason": type(failure).__name__}
    else:
        result = future.result()
        worktree = Path(report["created_worktrees"][task_id])
        try:
            verified = _accepted_result(result, assignment, report["base_commit"]) and _matches_worktree_diff(
                worktree, result, report["base_commit"],
            )
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            verified = False
        if verified:
            report["results"][task_id] = {"status": "ACCEPTED"}
            entry = {
                "task_id": task_id, "base_commit": report["base_commit"],
                "changed_files": result["changed_files"],
                "worktree_path": str(worktree),
                "trusted_scoped_verify": "PASS", "adapter": assignment["adapter"],
                "merge_owner": "human",
            }
            if assignment["adapter"] in {"codex", "dsh"}:
                entry["worker_image_id"] = result["worker_image_id"]
            else:
                for field in ("agy_version", "hooks_sha256", "cedar_sha256"):
                    entry[field] = result[field]
            report["merge_queue"].append(entry)
        else:
            report["results"][task_id] = {"status": "REJECTED", "reason": "unverified_handback"}
    report["merge_queue"].sort(key=lambda item: item["task_id"])
    _write_report(report_path, report)


def _cleanup_failed(root: Path, report_path: Path, report: dict[str, Any]) -> None:
    for task_id, path_text in report["created_worktrees"].items():
        if report["results"].get(task_id, {}).get("status") == "ACCEPTED":
            continue
        try:
            _git(root, "worktree", "remove", path_text)
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            report["results"][task_id]["cleanup"] = "manual_review"
        else:
            report["results"][task_id]["cleanup"] = "removed"
        _write_report(report_path, report)


def run_schedule(
    repo_root: Path,
    request: dict[str, Any],
    run_id: str,
    worker: Callable[[Path, dict[str, Any]], dict[str, Any]],
) -> dict[str, Any]:
    """Run trusted peer callbacks in pinned worktrees and queue results for human review."""
    plan = plan_schedule(request)
    root = repo_root.resolve()
    if not _TASK_ID.fullmatch(run_id):
        raise ValueError("invalid run ID")
    if not callable(worker):
        raise TypeError("trusted worker callback required")
    _check_live_gate(root, request)
    with _schedule_lock(root):
        report_path, report = _new_report(root, run_id, plan)
        jobs: dict[Any, dict[str, Any]] = {}
        with ThreadPoolExecutor(max_workers=request["max_parallel_agents"]) as pool:
            for assignment in plan["assignments"]:
                path = _start_worktree(root, report_path, report, assignment)
                if path is None:
                    continue
                jobs[pool.submit(worker, path, {**assignment, "base_commit": plan["base_commit"]})] = assignment
            for future in as_completed(jobs):
                _collect_result(report_path, report, jobs[future], future)
        report["status"] = "COMPLETE"
        _write_report(report_path, report)
        _cleanup_failed(root, report_path, report)
        return report


def recover_schedule(repo_root: Path, run_id: str) -> dict[str, Any]:
    """Mark an interrupted run for review without touching accepted work."""
    if not _TASK_ID.fullmatch(run_id):
        raise ValueError("invalid run ID")
    root = repo_root.resolve()
    with _schedule_lock(root):
        return _recover_report(root, run_id)


def _recover_report(root: Path, run_id: str) -> dict[str, Any]:
    run_root = _runs_root(root) / run_id
    report_path = run_root / "report.json"
    if run_root.is_symlink() or report_path.is_symlink() or not report_path.is_file():
        raise ValueError("run report missing or linked")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    created = report.get("created_worktrees")
    results = report.get("results")
    if not isinstance(created, dict) or not isinstance(results, dict) or not isinstance(report.get("merge_queue"), list):
        raise TypeError("invalid run report")
    owned_root = (run_root / "worktrees").resolve()
    for task_id, path_text in created.items():
        if not isinstance(task_id, str) or not _TASK_ID.fullmatch(task_id) or not isinstance(path_text, str):
            raise ValueError("invalid owned worktree")
        path = Path(path_text)
        if path.resolve() != owned_root / task_id or path.is_symlink():
            raise ValueError("worktree path leaves run")
    if report.get("status") != "RUNNING":
        return report
    for task_id in created:
        results.setdefault(task_id, {"status": "INTERRUPTED", "reason": "manual_review"})
    report["status"] = "INTERRUPTED"
    _write_report(report_path, report)
    return report


def run_codex_schedule(
    repo_root: Path, request: dict[str, Any], run_id: str,
    host: CodexScheduleHost,
) -> dict[str, Any]:
    """Bind the trusted T-019 Codex path to the two-peer scheduler."""
    from run_peer import run_codex_peer

    def worker(worktree: Path, assignment: dict[str, Any]) -> dict[str, Any]:
        return run_codex_peer(
            worktree, host.config, {**assignment, "publish_to_worktree": True}, host.code_search,
        )

    return run_schedule(repo_root, request, run_id, worker)


def _preflight_dsh_assignment(
    request: dict[str, Any], host: MultiAdapterScheduleHost,
) -> None:
    if not any(
        row["adapter"] == "dsh" for row in plan_schedule(request)["assignments"]
    ):
        return
    if host.dsh is None:
        raise ValueError("dsh host configuration missing")
    import run_peer

    run_peer.preflight_dsh(host.dsh)


def run_multi_adapter_schedule(
    repo_root: Path,
    request: dict[str, Any],
    run_id: str,
    host: MultiAdapterScheduleHost,
) -> dict[str, Any]:
    """Bind enabled trusted peer runners to the two-peer scheduler."""
    import run_peer

    _preflight_dsh_assignment(request, host)

    def worker(worktree: Path, assignment: dict[str, Any]) -> dict[str, Any]:
        adapter = assignment["adapter"]
        payload = {**assignment, "publish_to_worktree": True}
        if adapter == "codex":
            if host.codex is None:
                raise ValueError("codex host configuration missing")
            return run_peer.run_codex_peer(worktree, host.codex, payload, host.code_search)
        if adapter == "opencode":
            raise ValueError("adapter_disabled: opencode")
        if adapter == "agy":
            if host.agy is None:
                raise ValueError("agy host configuration missing")
            return run_peer.run_agy_peer(worktree, host.agy, payload, host.code_search)
        if adapter == "dsh":
            if host.dsh is None:
                raise ValueError("dsh host configuration missing")
            return run_peer.run_dsh_peer(worktree, host.dsh, payload, host.code_search)
        raise ValueError(f"unsupported adapter: {adapter}")

    return run_schedule(repo_root, request, run_id, worker)


def main(argv: list[str] | None = None) -> int:
    """Print a read-only scheduling preview from a JSON request file."""
    parser = argparse.ArgumentParser(prog="odoo-harness slp-schedule")
    parser.add_argument("request", type=Path)
    args = parser.parse_args(argv)
    try:
        request = json.loads(args.request.read_text(encoding="utf-8"))
        print(json.dumps(plan_schedule(request), sort_keys=True))
    except (OSError, ValueError, TypeError) as exc:
        print(json.dumps({"status": "BLOCKED", "message": str(exc)}, sort_keys=True))
        return 2
    return 0
