"""Read-only branch/PR fleet sync preview and human-only apply gate."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from harness.config import load_harness_config
from harness.installer import InstallOptions
from harness.projects import ProjectStatus, list_projects, sync_projects

_ACTOR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

PRInspector = Callable[[Path, str], dict[str, Any]]
SyncExecutor = Callable[[dict[str, Any]], dict[str, Any]]


class SyncTarget(NamedTuple):
    """Central harness root and registered-project manifest path."""

    source_root: Path
    registry_path: Path


class SyncApplyOptions(NamedTuple):
    """Optional filters and injectable hooks for fleet sync preview/apply."""

    projects: tuple[str, ...] | None = None
    pr_inspector: PRInspector | None = None
    apply_executor: SyncExecutor | None = None


def _canonical_sha256(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest().lower()


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, sort_keys=True, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    tmp.replace(path)


def _git_out(cwd: Path, args: list[str]) -> tuple[int, str, str]:
    proc = subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def _default_pr_inspector(target: Path, branch: str) -> dict[str, Any]:
    if not shutil.which("gh"):
        return {"available": False, "prs": []}
    rc_rem, remotes, _ = _git_out(target, ["remote"])
    if rc_rem != 0 or not remotes:
        return {"available": False, "prs": []}
    try:
        proc = subprocess.run(
            ["gh", "pr", "list", "--head", branch, "--json", "number,url,state,title"],
            cwd=str(target),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        if proc.returncode != 0:
            return {"available": False, "prs": []}
        data = json.loads(proc.stdout or "[]")
        return {"available": True, "prs": data if isinstance(data, list) else []}
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return {"available": False, "prs": []}


def _git_sync_facts(target: Path) -> tuple[dict[str, Any], list[str]]:
    conflicts: list[str] = []
    rc_top, _, _ = _git_out(target, ["rev-parse", "--show-toplevel"])
    if rc_top != 0:
        return {"branch": "", "head": "", "ahead": 0, "behind": 0, "has_upstream": False}, ["not_git_repo"]
    _, head, _ = _git_out(target, ["rev-parse", "HEAD"])
    _, branch, _ = _git_out(target, ["rev-parse", "--abbrev-ref", "HEAD"])
    if branch == "HEAD" or not branch:
        conflicts.append("detached_head")
    _, dirty, _ = _git_out(target, ["status", "--porcelain", "--untracked-files=all"])
    if dirty:
        conflicts.append("dirty_worktree")
    ahead, behind, has_upstream = 0, 0, False
    rc_up, counts, _ = _git_out(target, ["rev-list", "--left-right", "--count", "@{u}...HEAD"])
    if rc_up == 0 and len(counts.split()) == 2:
        has_upstream = True
        behind, ahead = (int(part) for part in counts.split())
        if behind > 0 and ahead > 0:
            conflicts.append("diverged_upstream")
    facts = {"branch": branch, "head": head, "ahead": ahead, "behind": behind, "has_upstream": has_upstream}
    return facts, conflicts


def _classify_action(
    status: ProjectStatus,
    facts: dict[str, Any],
    conflicts: list[str],
    pr_info: dict[str, Any],
) -> str:
    if conflicts:
        return "blocked"
    if not status.in_sync:
        return "sync_harness"
    if facts["ahead"] > 0:
        return "push_branch"
    open_prs = [p for p in pr_info.get("prs", []) if isinstance(p, dict) and p.get("state") == "OPEN"]
    if open_prs:
        return "update_pr"
    if pr_info.get("available") and facts["has_upstream"] and facts["branch"] not in {"main", "master"}:
        return "open_pr"
    return "noop"


def _inspect_project(
    status: ProjectStatus,
    pr_inspector: PRInspector,
) -> dict[str, Any]:
    raw_path = Path(status.path)
    if not status.exists or raw_path.is_symlink():
        return {
            "name": status.name,
            "path": status.path,
            "branch": "",
            "head": "",
            "in_sync": status.in_sync,
            "ahead": 0,
            "behind": 0,
            "pr": {"available": False, "prs": []},
            "conflicts": ["missing_path"],
            "action": "blocked",
        }
    target = raw_path.resolve()
    facts, conflicts = _git_sync_facts(target)
    pr_info = {"available": False, "prs": []}
    if "not_git_repo" not in conflicts and "detached_head" not in conflicts:
        pr_info = pr_inspector(target, facts["branch"])
    action = _classify_action(status, facts, conflicts, pr_info)
    return {
        "name": status.name,
        "path": str(target),
        "branch": facts["branch"],
        "head": facts["head"],
        "in_sync": status.in_sync,
        "ahead": facts["ahead"],
        "behind": facts["behind"],
        "pr": pr_info,
        "conflicts": sorted(conflicts),
        "action": action,
    }


def _select_statuses(
    source_root: Path,
    registry_path: Path,
    projects: tuple[str, ...] | None,
) -> list[ProjectStatus]:
    statuses = sorted(list_projects(source_root, registry_path=registry_path), key=lambda s: s.name)
    if projects is None:
        return statuses
    by_name = {item.name: item for item in statuses}
    requested = sorted(set(projects))
    missing = [name for name in requested if name not in by_name]
    if missing:
        raise ValueError(f"unknown project(s): {', '.join(missing)}")
    return [by_name[name] for name in requested]


def preview_fleet_sync(
    target: SyncTarget,
    *,
    options: SyncApplyOptions | None = None,
    write_receipt: Path | None = None,
) -> dict[str, Any]:
    """Build a deterministic read-only preview of proposed branch and PR sync actions."""
    opts = options or SyncApplyOptions()
    inspector = opts.pr_inspector or _default_pr_inspector
    statuses = _select_statuses(target.source_root, target.registry_path, opts.projects)
    actions = [_inspect_project(status, inspector) for status in statuses]
    plan_sha = _canonical_sha256(actions)
    payload: dict[str, Any] = {
        "schema_version": 1,
        "mode": "preview",
        "plan_sha256": plan_sha,
        "has_conflicts": any(bool(item["conflicts"]) for item in actions),
        "actions": actions,
    }
    if write_receipt is not None:
        _write_json_atomic(write_receipt, payload)
    return payload


def _default_apply_executor(
    source_root: Path,
    registry_path: Path,
    item: dict[str, Any],
) -> dict[str, Any]:
    action = item["action"]
    target = Path(item["path"])
    branch = item["branch"]
    if action == "sync_harness":
        res = sync_projects(
            source_root,
            names=[item["name"]],
            opts=InstallOptions(mode="merge", is_update=True),
            registry_path=registry_path,
        )
        ok = bool(res and res[0].ok)
        return {"name": item["name"], "action": action, "ok": ok, "error": res[0].error if res else "sync_failed"}
    if action == "push_branch":
        cmd = ["git", "-C", str(target), "push", "-u", "origin", branch]
    elif action == "open_pr":
        cmd = ["gh", "pr", "create", "--head", branch, "--fill"]
    elif action == "update_pr":
        prs = [p for p in item.get("pr", {}).get("prs", []) if isinstance(p, dict) and p.get("state") == "OPEN"]
        if not prs:
            return {"name": item["name"], "action": action, "ok": False, "error": "open_pr_missing"}
        title = str(prs[0].get("title") or branch)
        cmd = ["gh", "pr", "edit", str(prs[0]["number"]), "--title", title]
    else:
        return {"name": item["name"], "action": action, "ok": False, "error": f"unsupported_action:{action}"}
    proc = subprocess.run(cmd, cwd=str(target), check=False, capture_output=True, text=True, timeout=60)
    return {
        "name": item["name"],
        "action": action,
        "ok": proc.returncode == 0,
        "exit_code": proc.returncode,
        "error": proc.stderr.strip()[:500] if proc.returncode != 0 else "",
    }


def _check_apply_guards(source_root: Path, preview_receipt: Path, approved_by: str) -> dict[str, Any]:
    if os.environ.get("ODOO_HARNESS_AGENT") == "1":
        raise ValueError("human-only fleet sync apply is blocked for agent principals")
    cfg = load_harness_config(source_root.resolve())
    if not (cfg.get("outer_loop") or {}).get("enabled"):
        raise ValueError("outer_loop is disabled; fleet sync apply is blocked")
    if not _ACTOR_RE.fullmatch(approved_by):
        raise ValueError("invalid approved_by actor")
    if not preview_receipt.is_file() or preview_receipt.is_symlink():
        raise ValueError("preview receipt missing or symlinked")
    receipt = json.loads(preview_receipt.read_text(encoding="utf-8"))
    if (
        not isinstance(receipt, dict)
        or receipt.get("mode") != "preview"
        or not _SHA256_RE.fullmatch(str(receipt.get("plan_sha256", "")))
    ):
        raise ValueError("invalid preview receipt payload")
    return receipt


def apply_fleet_sync(
    target: SyncTarget,
    preview_receipt: Path,
    approved_by: str,
    *,
    options: SyncApplyOptions | None = None,
) -> dict[str, Any]:
    """Execute a human-approved fleet sync matching an exact prior preview receipt."""
    source_root, registry_path = target
    opts = options or SyncApplyOptions()
    receipt = _check_apply_guards(source_root, preview_receipt, approved_by)
    live = preview_fleet_sync(target, options=opts)
    if live["plan_sha256"] != receipt["plan_sha256"]:
        raise ValueError("stale preview receipt: live plan_sha256 does not match")
    if live["has_conflicts"]:
        raise ValueError("fleet sync blocked by unresolved conflicts")

    exec_fn = opts.apply_executor or (
        lambda item: _default_apply_executor(source_root, registry_path, item)
    )
    results: list[dict[str, Any]] = []
    for item in live["actions"]:
        if item["action"] == "noop":
            results.append({"name": item["name"], "action": "noop", "ok": True})
        else:
            results.append(exec_fn(item))

    receipt_out: dict[str, Any] = {
        "schema_version": 1,
        "mode": "apply",
        "approved_by": approved_by,
        "plan_sha256": live["plan_sha256"],
        "status": "PASS" if all(r.get("ok") for r in results) else "FAIL",
        "results": results,
    }
    receipt_dir = source_root.resolve() / ".harness" / "runs" / "s3-fleet" / "sync-receipts"
    receipt_path = receipt_dir / f"sync-{live['plan_sha256'][:12]}-{uuid.uuid4().hex[:8]}.json"
    _write_json_atomic(receipt_path, receipt_out)
    receipt_out["receipt_path"] = receipt_path.relative_to(source_root.resolve()).as_posix()
    return receipt_out
