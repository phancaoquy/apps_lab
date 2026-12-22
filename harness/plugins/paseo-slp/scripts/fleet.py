"""Deterministic multi-project Stage 3 fleet planner and isolated batch runner."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from harness.config import load_harness_config
from harness.projects import ProjectEntry, load_registry
from harness.standards import detect_project_odoo_version

_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
_MODULE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
_MAX_OUTPUT_CHARS = 4000
_DEFAULT_TIMEOUT_SECONDS = 600
DEFAULT_WORKTREE_TIMEOUT_SECONDS = 600

FleetExecutor = Callable[[Path, dict[str, Any], list[str]], tuple[int, str]]


class FleetTarget(NamedTuple):
    """Central harness root and registered-project manifest path."""

    source_root: Path
    registry_path: Path


@dataclass(frozen=True)
class FleetRequest:
    """Validated specification for a fleet premerge or scoped verify batch."""

    command: str
    module: str | None = None
    projects: tuple[str, ...] | None = None
    fail_fast: bool = False


def _git_cmd(cwd: Path, args: list[str], timeout: int = 60) -> tuple[int, str, str]:
    command = _git_invocation(cwd, args)
    proc = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def _git_invocation(
    cwd: Path, args: list[str], *, windows: bool | None = None
) -> list[str]:
    """Build a Git command with process-only Windows long-path support for checkout."""
    is_windows = os.name == "nt" if windows is None else windows
    command = ["git", "-C", str(cwd)]
    if is_windows and args[:2] == ["worktree", "add"]:
        # `worktree add` checks out the tree. Keep this setting on this Git
        # process only; never write it to repository or user configuration.
        command.extend(["-c", "core.longpaths=true"])
    command.extend(args)
    return command


def _worktree_is_within_root(worktree_root: Path, worktree: Path) -> bool:
    root_resolved = worktree_root.resolve()
    candidate_resolved = worktree.resolve()
    return (
        candidate_resolved != root_resolved
        and candidate_resolved.is_relative_to(root_resolved)
    )


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, sort_keys=True, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    tmp.replace(path)


def _planned_command(request: FleetRequest) -> list[str]:
    if request.command == "premerge":
        if request.module is not None:
            raise ValueError("module must be omitted when command is 'premerge'")
        return ["uv", "run", "odoo-harness", "premerge"]
    if request.command == "verify":
        if not request.module or not _MODULE_RE.fullmatch(request.module):
            raise ValueError("valid module name is required when command is 'verify'")
        return [
            "uv",
            "run",
            "odoo-harness",
            "verify",
            request.module,
            "--scoped",
            "--fail-fast",
            "--format",
            "goal",
        ]
    raise ValueError(f"unsupported fleet command: {request.command!r}")


def _canonical_key(path: Path) -> str:
    resolved = path.resolve().as_posix()
    return resolved.casefold() if os.name == "nt" else resolved


def _error_row(name: str, reason: str, detail: str) -> dict[str, Any]:
    return {"name": name, "reason": reason, "detail": detail}


def _check_path_access(entry: ProjectEntry) -> tuple[Path | None, dict[str, Any] | None]:
    if not entry.path.strip():
        return None, _error_row(entry.name, "missing_path", "registered path is empty")
    raw = Path(entry.path)
    if raw.is_symlink():
        return None, _error_row(entry.name, "symlink_path", f"symlink rejected: {entry.path}")
    if not raw.is_dir():
        return None, _error_row(entry.name, "missing_path", f"directory missing: {entry.path}")
    if not os.access(raw, os.R_OK | os.X_OK):
        return None, _error_row(entry.name, "inaccessible_path", f"path unreadable: {entry.path}")
    return raw.resolve(), None


def _check_git_state(
    entry: ProjectEntry,
    target: Path,
    seen_toplevels: dict[str, str],
) -> tuple[dict[str, str] | None, dict[str, Any] | None]:
    rc, top_out, top_err = _git_cmd(target, ["rev-parse", "--show-toplevel"])
    if rc != 0 or not top_out:
        return None, _error_row(entry.name, "not_git_repo", top_err or "git toplevel lookup failed")
    top_key = _canonical_key(Path(top_out))
    if top_key in seen_toplevels:
        dup = seen_toplevels[top_key]
        return None, _error_row(entry.name, "duplicate_repo", f"same repository as {dup!r}")
    seen_toplevels[top_key] = entry.name

    rc_rev, rev, rev_err = _git_cmd(target, ["rev-parse", "--verify", "HEAD^{commit}"])
    if rc_rev != 0 or not _COMMIT_RE.fullmatch(rev):
        return None, _error_row(entry.name, "invalid_revision", rev_err or "HEAD commit unavailable")

    rc_br, branch, _ = _git_cmd(target, ["rev-parse", "--abbrev-ref", "HEAD"])
    branch_name = branch if rc_br == 0 and branch else "HEAD"

    rc_st, status_out, st_err = _git_cmd(target, ["status", "--porcelain", "--untracked-files=all"])
    if rc_st != 0:
        return None, _error_row(entry.name, "git_status_failed", st_err or "git status failed")
    if status_out:
        return None, _error_row(entry.name, "dirty_worktree", "repository has uncommitted changes")
    return {"toplevel": str(Path(top_out).resolve()), "revision": rev, "branch": branch_name}, None


def _check_single_target(
    entry: ProjectEntry,
    planned_cmd: list[str],
    seen_toplevels: dict[str, str],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if not _RUN_ID_RE.fullmatch(entry.name):
        return None, _error_row(entry.name, "invalid_project_name", f"unsafe project name: {entry.name}")
    target, path_err = _check_path_access(entry)
    if path_err is not None or target is None:
        return None, path_err
    git_info, git_err = _check_git_state(entry, target, seen_toplevels)
    if git_err is not None or git_info is None:
        return None, git_err

    detected = detect_project_odoo_version(target)
    if entry.version != "auto" and detected.version != entry.version:
        return None, _error_row(
            entry.name,
            "wrong_series",
            f"expected Odoo {entry.version}, detected {detected.version}",
        )
    row = {
        "name": entry.name,
        "path": str(target),
        "toplevel": git_info["toplevel"],
        "branch": git_info["branch"],
        "revision": git_info["revision"],
        "configured_version": entry.version,
        "detected_version": detected.version,
        "command": list(planned_cmd),
    }
    return row, None


def _select_entries(
    registry_path: Path,
    selected: tuple[str, ...] | None,
) -> tuple[list[ProjectEntry], list[dict[str, Any]]]:
    entries = load_registry(registry_path)
    if selected is None:
        ordered = [entries[k] for k in sorted(entries)]
        if not ordered:
            return [], [_error_row("*", "empty_registry", "no registered projects selected")]
        return ordered, []
    names = sorted(set(selected))
    if not names:
        return [], [_error_row("*", "empty_selection", "no registered projects selected")]
    missing = [name for name in names if name not in entries]
    if missing:
        return [], [_error_row(name, "unknown_project", f"not registered: {name}") for name in missing]
    return [entries[name] for name in names], []


def validate_fleet_targets(
    source_root: Path,
    registry_path: Path,
    request: FleetRequest,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate selected registered projects without creating worktrees or mutating repos."""
    _ = source_root
    planned_cmd = _planned_command(request)
    entries, errors = _select_entries(registry_path, request.projects)
    if errors:
        return [], errors
    rows: list[dict[str, Any]] = []
    seen_toplevels: dict[str, str] = {}
    for entry in entries:
        row, err = _check_single_target(entry, planned_cmd, seen_toplevels)
        if err is not None:
            errors.append(err)
        elif row is not None:
            rows.append(row)
    return rows, errors


def plan_fleet(
    source_root: Path,
    registry_path: Path,
    request: FleetRequest,
) -> dict[str, Any]:
    """Return a deterministic, read-only multi-project fleet execution plan."""
    rows, errors = validate_fleet_targets(source_root, registry_path, request)
    return {
        "mode": "preview",
        "status": "READY" if not errors else "BLOCKED",
        "command": request.command,
        "module": request.module,
        "fail_fast": bool(request.fail_fast),
        "projects": rows,
        "errors": sorted(errors, key=lambda item: (item["name"], item["reason"])),
    }


def _fleet_runs_root(source_root: Path) -> Path:
    root = source_root.resolve()
    harness_dir = root / ".harness"
    runs_dir = harness_dir / "runs"
    fleet_dir = runs_dir / "s3-fleet"
    for path in (harness_dir, runs_dir, fleet_dir):
        if path.is_symlink():
            raise ValueError(f"fleet state path is a symlink: {path}")
    fleet_dir.mkdir(parents=True, exist_ok=True)
    if fleet_dir.resolve().parent.parent != harness_dir.resolve():
        raise ValueError("fleet state directory escapes repository")
    return fleet_dir


def _require_outer_loop(source_root: Path) -> None:
    cfg = load_harness_config(source_root.resolve())
    if not (cfg.get("outer_loop") or {}).get("enabled"):
        raise ValueError("outer_loop is disabled; live fleet execution is blocked")


def _bound_output(text: str) -> str:
    clean = text.strip()
    if len(clean) <= _MAX_OUTPUT_CHARS:
        return clean
    return clean[:_MAX_OUTPUT_CHARS] + "\n...[truncated]"


def _default_executor(worktree: Path, _row: dict[str, Any], cmd: list[str]) -> tuple[int, str]:
    if (
        (worktree / "harness" / "core" / "skills").is_dir()
        and len(cmd) >= 4
        and cmd[:3] == ["uv", "run", "odoo-harness"]
        and cmd[3] != "sync-skills"
    ):
        sync_proc = subprocess.run(
            ["uv", "run", "odoo-harness", "sync-skills"],
            cwd=str(worktree),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_DEFAULT_TIMEOUT_SECONDS,
        )
        if sync_proc.returncode != 0:
            sync_out = "\n".join(
                part for part in (sync_proc.stdout, sync_proc.stderr) if part
            )
            return sync_proc.returncode, sync_out
    proc = subprocess.run(
        cmd,
        cwd=str(worktree),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=_DEFAULT_TIMEOUT_SECONDS,
    )
    combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part)
    return proc.returncode, combined


def _worktree_registered(repo_path: Path, worktree: Path) -> bool:
    rc, output, error = _git_cmd(
        repo_path,
        ["worktree", "list", "--porcelain", "-z"],
        timeout=DEFAULT_WORKTREE_TIMEOUT_SECONDS,
    )
    if rc != 0:
        raise RuntimeError(error or f"git worktree list exited {rc}")
    target = _canonical_key(worktree)
    return any(
        _canonical_key(Path(field.removeprefix("worktree "))) == target
        for field in output.split("\0")
        if field.startswith("worktree ")
    )


def _cleanup_worktree(
    repo_path: Path, worktree_root: Path, worktree: Path
) -> list[str]:
    errors: list[str] = []
    try:
        root_resolved = worktree_root.resolve()
        candidate_resolved = worktree.resolve()
        escapes_root = (
            candidate_resolved == root_resolved
            or not candidate_resolved.is_relative_to(root_resolved)
        )
        if escapes_root:
            errors.append("worktree cleanup path escapes worktree root")
        else:
            remove_error = ""
            try:
                rc_remove, _, err_remove = _git_cmd(
                    repo_path,
                    ["worktree", "remove", "--force", str(worktree)],
                    timeout=DEFAULT_WORKTREE_TIMEOUT_SECONDS,
                )
                remove_error = (
                    err_remove or f"git worktree remove exited {rc_remove}"
                ) if rc_remove else ""
            except (
                OSError, subprocess.SubprocessError, ValueError, RuntimeError
            ) as exc:
                remove_error = str(exc)
                errors.append(str(exc))
            registered = _worktree_registered(repo_path, worktree)
            if registered:
                # Respect Git's refusal, including locks. Only delete unregistered
                # partial checkouts left behind by a failed worktree add.
                errors.append(remove_error or "worktree entry remains after cleanup")
            elif worktree.exists() and not worktree.is_symlink():
                shutil.rmtree(worktree, ignore_errors=True)
            if worktree.exists() or worktree.is_symlink():
                errors.append("worktree directory remains after cleanup")
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        RuntimeError,
        TypeError,
    ) as exc:
        errors.append(str(exc))
    try:
        rc_prune, _, err_prune = _git_cmd(
            repo_path,
            ["worktree", "prune"],
            timeout=DEFAULT_WORKTREE_TIMEOUT_SECONDS,
        )
        if rc_prune != 0:
            errors.append(err_prune or f"git worktree prune exited {rc_prune}")
        if _worktree_registered(repo_path, worktree):
            errors.append("worktree entry remains after cleanup")
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as exc:
        errors.append(str(exc))
    return errors


def _execute_project_worktree(
    row: dict[str, Any],
    worktree_root: Path,
    module: str | None,
    executor: FleetExecutor,
) -> dict[str, Any]:
    name = row["name"]
    repo_path = Path(row["toplevel"])
    revision = row["revision"]
    worktree = worktree_root / name
    cmd = list(row["command"])
    result: dict[str, Any] = {
        "name": name,
        "revision": revision,
        "command": cmd,
        "exit_code": 1,
        "status": "FAIL",
        "reason": "worktree_execution_failed",
        "output_summary": "worktree execution did not complete",
        "evidence_path": None,
    }
    try:
        within_root = _worktree_is_within_root(worktree_root, worktree)
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        result["reason"] = type(exc).__name__
        result["output_summary"] = _bound_output(str(exc))
        return result
    if not within_root:
        result["reason"] = "worktree_path_escape"
        result["output_summary"] = "worktree target escapes declared run root"
        return result
    try:
        rc_add, _, err_add = _git_cmd(
            repo_path,
            ["worktree", "add", "--detach", str(worktree), revision],
            timeout=DEFAULT_WORKTREE_TIMEOUT_SECONDS,
        )
        if rc_add != 0:
            result = {
                "name": name,
                "revision": revision,
                "command": cmd,
                "exit_code": rc_add,
                "status": "FAIL",
                "reason": "worktree_creation_failed",
                "output_summary": _bound_output(err_add),
                "evidence_path": None,
            }
        else:
            rc_head, head_sha, _ = _git_cmd(worktree, ["rev-parse", "HEAD"])
            if rc_head != 0 or head_sha != revision:
                result = {
                    "name": name,
                    "revision": revision,
                    "command": cmd,
                    "exit_code": 1,
                    "status": "FAIL",
                    "reason": "worktree_revision_mismatch",
                    "output_summary": f"expected {revision}, got {head_sha}",
                    "evidence_path": None,
                }
            else:
                exit_code, raw_out = executor(worktree, row, cmd)
                ev_path: str | None = None
                evidence = worktree / ".harness" / "evidence" / f"latest-{module}.md"
                if module and evidence.is_file():
                    ev_path = f".harness/evidence/latest-{module}.md"
                result = {
                    "name": name,
                    "revision": revision,
                    "command": cmd,
                    "exit_code": int(exit_code),
                    "status": "PASS" if exit_code == 0 else "FAIL",
                    "output_summary": _bound_output(raw_out),
                    "evidence_path": ev_path,
                }
    except (
        OSError, subprocess.SubprocessError, ValueError, RuntimeError, TypeError
    ) as exc:
        result = {
            "name": name,
            "revision": revision,
            "command": cmd,
            "exit_code": 1,
            "status": "FAIL",
            "reason": type(exc).__name__,
            "output_summary": _bound_output(str(exc)),
            "evidence_path": None,
        }
    finally:
        cleanup_errors = _cleanup_worktree(repo_path, worktree_root, worktree)
        if cleanup_errors:
            result["status"] = "FAIL"
            result["exit_code"] = result.get("exit_code") or 1
            result["reason"] = "worktree_cleanup_failed"
            existing = result.get("output_summary", "")
            result["output_summary"] = _bound_output(
                "\n".join(filter(None, [existing, *cleanup_errors]))
            )
    return result


def _not_run_row(row: dict[str, Any], reason: str) -> dict[str, Any]:
    return {
        "name": row["name"],
        "revision": row["revision"],
        "command": list(row["command"]),
        "exit_code": None,
        "status": "NOT_RUN",
        "reason": reason,
        "output_summary": "",
        "evidence_path": None,
    }


def _recompute_overall_status(results: dict[str, dict[str, Any]]) -> str:
    if results and all(item.get("status") == "PASS" for item in results.values()):
        return "PASS"
    return "FAIL"


def run_fleet(
    target: FleetTarget,
    request: FleetRequest,
    run_id: str,
    *, executor: FleetExecutor | None = None,
) -> dict[str, Any]:
    """Run premerge or scoped verify per project in isolated detached worktrees."""
    source_root, registry_path = target
    if not _RUN_ID_RE.fullmatch(run_id):
        raise ValueError("invalid fleet run ID")
    _require_outer_loop(source_root)
    plan = plan_fleet(source_root, registry_path, request)
    if plan["status"] != "READY":
        first = plan["errors"][0] if plan["errors"] else {"name": "*", "reason": "preflight_failed"}
        raise ValueError(f"fleet preflight failed: {first['name']} ({first['reason']})")

    run_dir = _fleet_runs_root(source_root) / run_id
    if run_dir.exists() or run_dir.is_symlink():
        raise ValueError(f"fleet run directory already exists: {run_id}")
    wt_root = run_dir / "worktrees"
    wt_root.mkdir(parents=True)
    report_path = run_dir / "report.json"
    exec_fn = executor or _default_executor
    report: dict[str, Any] = {
        "schema_version": 1,
        "run_id": run_id,
        "status": "RUNNING",
        "command": request.command,
        "module": request.module,
        "fail_fast": bool(request.fail_fast),
        "project_order": [row["name"] for row in plan["projects"]],
        "results": {},
    }
    _write_json_atomic(report_path, report)

    failed = False
    for row in plan["projects"]:
        if request.fail_fast and failed:
            report["results"][row["name"]] = _not_run_row(row, "skipped_after_failure")
        else:
            res = _execute_project_worktree(row, wt_root, request.module, exec_fn)
            report["results"][row["name"]] = res
            if res["status"] != "PASS":
                failed = True
        _write_json_atomic(report_path, report)

    report["status"] = _recompute_overall_status(report["results"])
    _write_json_atomic(report_path, report)
    return report


def _load_retry_report(source_root: Path, run_id: str) -> tuple[Path, dict[str, Any]]:
    if not _RUN_ID_RE.fullmatch(run_id):
        raise ValueError("invalid fleet run ID")
    run_dir = _fleet_runs_root(source_root) / run_id
    report_path = run_dir / "report.json"
    if run_dir.is_symlink() or report_path.is_symlink() or not report_path.is_file():
        raise ValueError(f"fleet report missing or linked: {run_id}")
    import json

    report = json.loads(report_path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or not isinstance(report.get("results"), dict):
        raise TypeError("invalid fleet report")
    return report_path, report


def _select_retry_names(results: dict[str, Any], requested: tuple[str, ...] | None) -> list[str]:
    if requested is None:
        targets = sorted(k for k, v in results.items() if v.get("status") in {"FAIL", "NOT_RUN"})
        if not targets:
            raise ValueError("no failed or not-run projects remain to retry")
        return targets
    names = sorted(set(requested))
    if not names:
        raise ValueError("retry project selection is empty")
    unknown = [name for name in names if name not in results]
    if unknown:
        raise ValueError(f"unknown project(s) in fleet report: {', '.join(unknown)}")
    already_passed = [name for name in names if results[name].get("status") == "PASS"]
    if already_passed:
        raise ValueError(f"cannot retry already-passing project(s): {', '.join(already_passed)}")
    return names


def retry_fleet(
    target: FleetTarget,
    run_id: str,
    *,
    projects: tuple[str, ...] | None = None,
    executor: FleetExecutor | None = None,
) -> dict[str, Any]:
    """Rerun only failed or not-run projects while preserving passing results."""
    source_root, registry_path = target
    _require_outer_loop(source_root)
    report_path, report = _load_retry_report(source_root, run_id)
    retry_names = _select_retry_names(report["results"], projects)
    request = FleetRequest(
        command=str(report["command"]),
        module=report.get("module"),
        projects=tuple(retry_names),
        fail_fast=bool(report.get("fail_fast", False)),
    )
    rows, errors = validate_fleet_targets(source_root, registry_path, request)
    if errors:
        first = errors[0]
        raise ValueError(f"fleet retry preflight failed: {first['name']} ({first['reason']})")

    wt_root = report_path.parent / "worktrees"
    wt_root.mkdir(parents=True, exist_ok=True)
    exec_fn = executor or _default_executor
    failed = False
    for row in rows:
        if request.fail_fast and failed:
            report["results"][row["name"]] = _not_run_row(row, "skipped_after_failure")
        else:
            res = _execute_project_worktree(row, wt_root, request.module, exec_fn)
            report["results"][row["name"]] = res
            if res["status"] != "PASS":
                failed = True
        _write_json_atomic(report_path, report)

    report["status"] = _recompute_overall_status(report["results"])
    _write_json_atomic(report_path, report)
    return report
