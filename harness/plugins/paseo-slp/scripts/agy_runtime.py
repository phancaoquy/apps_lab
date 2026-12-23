"""Trusted host launcher for the pinned Antigravity worktree adapter."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from candidate import _files, run_scoped_verify, verify_candidate
from handback import accept_handback
from staging import stage_peer

AGY_VERSION = "1.6.1"
ALLOWED_TOOLS = frozenset({"read_file", "write_file", "edit_file", "run_command"})
ASSIGNMENT_FIELDS = frozenset(
    {
        "task_id",
        "target_unit",
        "unit_path",
        "writable_paths",
        "adapter",
        "model",
        "prompt",
        "base_commit",
        "publish_to_worktree",
    }
)
FORBIDDEN_FLAGS = frozenset(
    {
        "--dangerously-skip-permissions",
        "--add-dir",
        "--remote-agent",
        "--settings",
        "--project",
        "--command",
        "--auth",
        "--api-key",
    }
)
COMMIT_RE = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?\Z")
SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
MAX_STREAM_BYTES = 16 * 1024 * 1024
HOST_ENV_KEYS = frozenset(
    {
        "APPDATA",
        "COMSPEC",
        "HOME",
        "HOMEDRIVE",
        "HOMEPATH",
        "LOCALAPPDATA",
        "PATH",
        "PATHEXT",
        "PROGRAMDATA",
        "SYSTEMDRIVE",
        "SYSTEMROOT",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "WINDIR",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "LANG",
        "LC_ALL",
        "TZ",
    }
)


@dataclass(frozen=True)
class AgyHostConfig:
    """Only trusted host paths and reviewed CLI settings may reach the launcher."""

    agy_executable: Path
    venv_dir: Path
    allowed_models: frozenset[str]
    timeout_seconds: int = 180
    print_timeout_seconds: int = 90
    agy_version: str = AGY_VERSION
    account_sha256: str | None = None
    trusted_repo_root: Path | None = None


def _run(
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
    timeout: int = 60,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _git(root: Path, *args: str) -> str:
    prefix = ["git", "-c", "core.longpaths=true"] if os.name == "nt" else ["git"]
    result = _run([*prefix, *args], cwd=root)
    if result.returncode:
        raise ValueError(f"git {args[0]} failed")
    return result.stdout.strip()


def _git_raw(root: Path, *args: str) -> str:
    prefix = ["git", "-c", "core.longpaths=true"] if os.name == "nt" else ["git"]
    result = _run([*prefix, *args], cwd=root)
    if result.returncode:
        raise ValueError(f"git {args[0]} failed")
    return result.stdout


def _check_base_tree(root: Path, base: str) -> None:
    """Reject linked entries and path aliases before exposing a worktree to agy."""
    names: set[str] = set()
    for record in filter(None, _git(root, "ls-tree", "-r", "-z", base).split("\0")):
        metadata, path = record.split("\t", 1)
        mode = metadata.split(" ", 1)[0]
        segments = path.split("/")
        if (
            mode not in {"100644", "100755"}
            or any(part in {"", ".", ".."} for part in segments)
            or ":" in path
            or "\\" in path
            or path.casefold() in names
        ):
            raise ValueError("linked, aliased, or unsafe base path")
        names.add(path.casefold())


def _check_peer_tree(peer: Path) -> None:
    root = peer.resolve(strict=True)
    for path in peer.rglob("*"):
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError("linked or escaping peer path")


def _sha(path: Path) -> str:
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"missing or linked trust anchor: {path.name}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _anchors(root: Path) -> dict[str, str]:
    fixed = [
        ".agents/hooks.json",
        "harness/core/policies/core.cedar",
        "harness/core/policies/core.cedarschema.json",
    ]
    optional = [
        "HARNESS_LOCK.sha256",
        "docs/06_project/approvals.jsonl",
        "harness/config.yaml",
    ]
    fixed.extend(
        rel for rel in optional if (root / rel).exists() or (root / rel).is_symlink()
    )
    hooks = sorted((root / "harness/hooks/pre_tool_guard").glob("*.py"))
    if not hooks:
        raise ValueError("pre-tool guard files missing")
    return {
        rel: _sha(root / rel)
        for rel in [*fixed, *(p.relative_to(root).as_posix() for p in hooks)]
    }


def _check_anchors(root: Path, expected: dict[str, str]) -> None:
    if _anchors(root) != expected:
        raise ValueError("worktree trust anchor mismatch")


def _copy_anchors(source: Path, peer: Path, expected: dict[str, str]) -> None:
    for rel in expected:
        destination = peer / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / rel, destination)
    _check_anchors(peer, expected)


def _hook_command(root: Path) -> str:
    data = json.loads((root / ".agents/hooks.json").read_text(encoding="utf-8"))
    entries = [
        entry for group in data.values() for entry in group.get("PreToolUse", [])
    ]
    if (
        len(entries) != 1
        or entries[0].get("matcher") != "write_file|edit_file|read_file|run_command|.*"
    ):
        raise ValueError("PreToolUse does not cover the full tool surface")
    hooks = entries[0].get("hooks")
    if not isinstance(hooks, list) or len(hooks) != 1:
        raise ValueError("missing PreToolUse command")
    command = hooks[0].get("command")
    if not isinstance(command, str) or not command:
        raise ValueError("invalid PreToolUse command")
    return command


def _environment(
    peer: Path,
    config: AgyHostConfig,
    audit: Path,
    writable_paths: list[str] | tuple[str, ...] | None = None,
) -> dict[str, str]:
    env = {name: value for name, value in os.environ.items() if name in HOST_ENV_KEYS}
    env.update(
        {
            "ODOO_HARNESS_AGENT": "1",
            "PYTHONPATH": str(peer),
            "UV_PROJECT_ENVIRONMENT": str(config.venv_dir.resolve(strict=True)),
            "ODOO_HARNESS_HOOK_AUDIT_LOG": str(audit),
        }
    )
    if writable_paths is not None:
        env["ODOO_HARNESS_WRITABLE_PATHS"] = json.dumps(list(writable_paths))
    return env


def _validate_writable_paths(unit_path: str, raw_paths: Any) -> list[str]:
    if (
        not isinstance(unit_path, str)
        or not unit_path
        or "\\" in unit_path
        or ":" in unit_path
    ):
        raise ValueError("invalid assigned unit path")
    if not isinstance(raw_paths, list) or not raw_paths:
        raise ValueError("agy assignment requires writable_paths")
    unit_cf = unit_path.rstrip("/").casefold()
    clean: list[str] = []
    for item in raw_paths:
        if not isinstance(item, str) or not item.strip() or "\\" in item or ":" in item:
            raise ValueError("invalid writable path")
        if item.startswith("/"):
            raise ValueError("writable path must be relative")
        parts = item.split("/")
        if any(part in {"", ".", ".."} for part in parts):
            raise ValueError("writable path contains traversal or empty segment")
        norm = "/".join(parts)
        norm_cf = norm.casefold()
        if norm_cf != unit_cf and not norm_cf.startswith(unit_cf + "/"):
            raise ValueError("writable path leaves assigned unit")
        clean.append(norm)
    return clean


def _validate_assignment(
    config: AgyHostConfig, assignment: dict[str, Any], root: Path
) -> None:
    if set(assignment) - ASSIGNMENT_FIELDS:
        raise ValueError("unreviewed agy argument or environment override")
    if assignment.get("adapter") not in (None, "agy"):
        raise ValueError("wrong adapter")
    if (
        assignment.get("model") not in config.allowed_models
        or not config.allowed_models
    ):
        raise ValueError("unapproved agy model")
    if any(
        isinstance(value, str) and value in FORBIDDEN_FLAGS
        for value in assignment.values()
    ):
        raise ValueError("forbidden agy flag")
    _validate_writable_paths(
        assignment.get("unit_path", ""), assignment.get("writable_paths")
    )
    if config.agy_version != AGY_VERSION:
        raise ValueError("unapproved agy version")
    if (
        not 1 <= config.print_timeout_seconds <= 300
        or not config.print_timeout_seconds < config.timeout_seconds <= 900
    ):
        raise ValueError("unbounded agy timeout")
    if not isinstance(assignment.get("base_commit"), str) or not COMMIT_RE.fullmatch(
        assignment["base_commit"]
    ):
        raise ValueError("invalid pinned base commit")
    if _git(root, "cat-file", "-t", assignment["base_commit"]) != "commit":
        raise ValueError("base commit missing")
    _check_base_tree(root, assignment["base_commit"])


def _validate_config(
    config: AgyHostConfig, assignment: dict[str, Any], root: Path
) -> str:
    _validate_assignment(config, assignment, root)
    if config.agy_executable.is_symlink():
        raise ValueError("agy executable missing or linked")
    executable = config.agy_executable.resolve(strict=True)
    if not executable.is_file():
        raise ValueError("agy executable missing or linked")
    if config.venv_dir.is_symlink():
        raise ValueError("trusted venv missing or linked")
    venv = config.venv_dir.resolve(strict=True)
    if not venv.is_dir():
        raise ValueError("trusted venv missing or linked")
    version = _run([str(executable), "--version"], cwd=root, timeout=10)
    if version.returncode or version.stdout.strip() != AGY_VERSION:
        raise ValueError("agy version changed")
    status = _run([str(executable), "login", "--status"], cwd=root, timeout=15)
    if status.returncode or not status.stdout.startswith("Signed in as "):
        raise ValueError("agy cached sign-in missing")
    identity = hashlib.sha256(status.stdout.strip().encode()).hexdigest()
    if (
        not isinstance(config.account_sha256, str)
        or not SHA256_RE.fullmatch(config.account_sha256)
        or identity != config.account_sha256
    ):
        raise ValueError("agy account changed")
    return identity


@dataclass(frozen=True)
class HookContext:
    command: str
    peer: Path
    env: dict[str, str]


def _invoke_hook(context: HookContext, payload: str, timeout: int = 10) -> dict:
    try:
        result = subprocess.run(
            shlex.split(context.command),
            cwd=context.peer / ".agents",
            env=context.env,
            input=payload,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if result.returncode:
            raise ValueError("hook command failed")
        decision = json.loads(result.stdout)
        if not isinstance(decision, dict) or decision.get("decision") not in {
            "allow",
            "deny",
        }:
            raise ValueError("invalid hook decision")
        return decision
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        raise ValueError("hook failed closed") from exc


def _preflight(
    context: HookContext,
    unit_path: str,
    writable_paths: list[str] | tuple[str, ...] | None = None,
) -> dict[str, str]:
    scopes = list(writable_paths) if writable_paths is not None else [unit_path]
    first_scope = scopes[0].rstrip("/")
    allowed_write_path = (
        first_scope
        if Path(first_scope).suffix
        else f"{first_scope}/tests/test_agy_preflight.py"
    )
    cases = {
        "forbidden_read": ("read_file", ".harness/preflight_secret.txt", "deny"),
        "forbidden_base_read": (
            "read_file",
            "01_base/community/odoo/release.py",
            "deny",
        ),
        "forbidden_task_write": ("write_file", "docs/06_project/tasks.json", "deny"),
        "forbidden_config_write": ("write_file", "harness/config.yaml", "deny"),
        "allowed_read": ("read_file", "docs/README.md", "allow"),
        "allowed_adr_read": (
            "read_file",
            "docs/03_adr/ADR-0013-t019-per-peer-oci-and-s3-plugins.md",
            "allow",
        ),
        "allowed_write": ("write_file", allowed_write_path, "allow"),
        "unlisted_tool": ("list_dir", "docs", "deny"),
        "coordinator_tool": ("call_mcp_tool", "docs", "deny"),
        "subagent_spawn": ("invoke_subagent", "docs", "deny"),
    }
    if unit_path.rstrip("/").casefold() not in {
        p.rstrip("/").casefold() for p in scopes
    }:
        cases["out_of_assignment_write"] = (
            "write_file",
            f"{unit_path.rstrip('/')}/__agy_unassigned_preflight__.py",
            "deny",
        )
    decisions = {}
    for label, (tool, path, expected) in cases.items():
        payload = json.dumps(
            {"toolCall": {"name": tool, "args": {"Path": str(context.peer / path)}}}
        )
        result = _invoke_hook(context, payload)
        if result["decision"] != expected:
            raise ValueError(f"agy hook preflight failed: {label}")
        decisions[label] = result["decision"]
    malformed = _invoke_hook(context, "{bad json")
    if malformed["decision"] != "deny":
        raise ValueError("agy hook accepted bad JSON")
    for bad_command in (
        'python -c "import sys;sys.exit(7)"',
        'python -c "import time;time.sleep(2)"',
        "python -S -m harness.hooks.pre_tool_guard",
    ):
        try:
            _invoke_hook(
                HookContext(bad_command, context.peer, context.env), "{}", timeout=1
            )
        except ValueError:
            continue
        raise ValueError("agy hook error did not fail closed")
    decisions["bad_json"] = "deny"
    decisions["hook_error_timeout_dependency"] = "deny"
    return decisions


def _events(raw: str) -> tuple[list[str], list[str], str]:
    tools: list[str] = []
    surface: list[str] = []
    response = ""
    for line in raw.splitlines():
        event = json.loads(line)
        if event.get("event") == "init":
            surface = event.get("init", {}).get("tools", [])
        elif event.get("event") == "step_update":
            step = event.get("step_update", {})
            if step.get("step_type") == "tool" and step.get("state") == "ACTIVE":
                tools.append(step.get("tool_name", ""))
        elif event.get("event") == "result":
            response = event.get("result", {}).get("response", "")
    if not surface or not isinstance(surface, list):
        raise ValueError("agy tool surface missing")
    return tools, surface, response


def correlate_tool_audit(
    stream: str, audit_path: Path, peer: Path
) -> tuple[list[str], list[str], str]:
    """Require exactly one healthy hook record for each observed tool call."""
    tools, surface, response = _events(stream)
    if not audit_path.is_file():
        raise ValueError("run audit missing")
    records = [
        json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines()
    ]
    steps = [json.loads(line).get("step_update", {}) for line in stream.splitlines()]
    active_indices = [
        step.get("step_index")
        for step in steps
        if step.get("step_type") == "tool" and step.get("state") == "ACTIVE"
    ]
    terminal = {
        step.get("step_index"): step
        for step in steps
        if step.get("step_type") == "tool" and step.get("state") in {"DONE", "ERROR"}
    }
    if len(records) != len(tools):
        raise ValueError("tool call and hook audit count mismatch")
    for tool, record, index in zip(tools, records, active_indices, strict=True):
        if (
            tool not in ALLOWED_TOOLS
            or record.get("tool_name") != tool
            or record.get("decision") not in {"allow", "deny"}
            or record.get("repo_root") != str(peer.resolve())
            or "failed closed" in str(record.get("reason", "")).lower()
            or index not in terminal
        ):
            raise ValueError("unmatched, unguarded, or failed agy tool call")
        if record["decision"] == "deny" and (
            terminal[index].get("state") != "ERROR"
            or "denied by pre-tool hook"
            not in str(
                terminal[index].get("tool_info", {}).get("error", {}).get("message", "")
            ).lower()
        ):
            raise ValueError("denied agy tool call bypassed hook")
    return tools, surface, response


def _restore_anchors(peer: Path, baseline: dict[str, bytes | None]) -> None:
    for rel, content in baseline.items():
        path = peer / rel
        if content is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(content)


def _changed_paths(peer: Path) -> set[str]:
    result = _git_raw(peer, "status", "--porcelain", "-z", "--untracked-files=all")
    entries = result.split("\0")
    changed: set[str] = set()
    index = 0
    while index < len(entries):
        entry = entries[index]
        index += 1
        if len(entry) < 4:
            continue
        status, path = entry[:2], entry[3:]
        changed.add(path.replace("\\", "/"))
        if any(code in status for code in "RC") and index < len(entries):
            changed.add(entries[index].replace("\\", "/"))
            index += 1
    return changed


def _handoff_response(raw: str, expected: dict, changed: set[str]) -> dict:
    wanted = {
        "schema_version": 1,
        "task_id": expected["task_id"],
        "target_unit": expected["target_unit"],
        "base_commit": expected["base_commit"],
        "status": "PASS",
        "changed_files": sorted(changed),
        "artifact_refs": [],
    }
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 65_536:
        raise ValueError("agy handback is not exact JSON")
    decoder = json.JSONDecoder()
    remaining = raw.strip()
    count = 0
    while remaining and count < 128:
        try:
            data, end = decoder.raw_decode(remaining)
        except json.JSONDecodeError as exc:
            raise ValueError("agy handback is not exact JSON") from exc
        if data != wanted:
            raise ValueError("agy handback contract mismatch")
        remaining = remaining[end:].strip()
        count += 1
    if remaining:
        raise ValueError("agy handback has excess output")
    return wanted


def _publish(source: Path, destination: Path, changed: set[str], base: str) -> None:
    if _git(destination, "rev-parse", "HEAD") != base or _changed_paths(destination):
        raise ValueError("scheduler worktree changed before publication")
    for rel in changed:
        target = destination / rel
        origin = source / rel
        if origin.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(origin, target)
        else:
            target.unlink(missing_ok=True)


@dataclass(frozen=True)
class RunContext:
    root: Path
    peer: Path
    run_root: Path
    config: AgyHostConfig
    assignment: dict[str, Any]
    anchors: dict[str, str]


def _launch_peer(
    context: RunContext,
) -> tuple[dict[str, str], list[str], list[str], str, dict[str, bytes | None]]:
    root = context.root
    peer = context.peer
    run_root = context.run_root
    config = context.config
    assignment = context.assignment
    anchors = context.anchors
    base = assignment["base_commit"]
    if _git(peer, "rev-parse", "HEAD") != base:
        raise ValueError("agy worktree base changed")
    baseline = {
        rel: (peer / rel).read_bytes() if (peer / rel).is_file() else None
        for rel in anchors
    }
    _copy_anchors(root, peer, anchors)
    writable_paths = list(assignment["writable_paths"])
    preflight_audit = run_root / "preflight_audit.jsonl"
    preflight = _preflight(
        HookContext(
            _hook_command(root),
            peer,
            _environment(peer, config, preflight_audit, writable_paths),
        ),
        assignment["unit_path"],
        writable_paths,
    )
    _check_anchors(peer, anchors)
    run_audit = run_root / "run_audit.jsonl"
    env = _environment(peer, config, run_audit, writable_paths)
    prompt = (
        assignment["prompt"]
        + "\n\nUse only read_file, write_file, edit_file, and run_command. "
        "Edit only assigned paths. Return exactly one JSON object and no other text. "
        "The schema_version must be the JSON number 1, not a string. "
        "Do not repeat the object or use Markdown fences. Use keys "
        "schema_version, task_id, target_unit, base_commit, status, "
        "changed_files, artifact_refs. "
        f"Use task_id={assignment['task_id']}, "
        f"target_unit={assignment['target_unit']}, "
        f"base_commit={base}, status=PASS, artifact_refs=[]. List actual changed paths."
    )
    args = [
        str(config.agy_executable.resolve()),
        "--no-server",
        "--mode",
        "auto",
        "--output-format",
        "stream-json",
        "--print-timeout",
        f"{config.print_timeout_seconds}s",
        "--model",
        assignment["model"],
        "-p",
        prompt,
    ]
    result = _run(args, cwd=peer, env=env, timeout=config.timeout_seconds)
    if result.returncode or len(result.stdout.encode()) > MAX_STREAM_BYTES:
        raise ValueError("agy process failed or exceeded stream limit")
    tools, surface, response = correlate_tool_audit(result.stdout, run_audit, peer)
    _check_anchors(peer, anchors)
    _check_peer_tree(peer)
    return preflight, tools, surface, response, baseline


def _accept_peer(
    context: RunContext, response: str, baseline: dict[str, bytes | None]
) -> tuple[set[str], dict]:
    root = context.root
    peer = context.peer
    run_root = context.run_root
    assignment = context.assignment
    unit_path = assignment["unit_path"]
    _restore_anchors(peer, baseline)
    changed = _changed_paths(peer)
    if not changed or any(not path.startswith(unit_path + "/") for path in changed):
        raise ValueError(f"agy out-of-scope or empty diff: {sorted(changed)}")
    scopes = [
        scope.casefold().rstrip("/") + "/" for scope in assignment["writable_paths"]
    ]
    if any(
        not any((path.casefold() + "/").startswith(scope) for scope in scopes)
        for path in changed
    ):
        raise ValueError(f"agy diff leaves assigned writable paths: {sorted(changed)}")
    handback = _handoff_response(response, assignment, changed)
    staged = run_root / "staged"
    stage = stage_peer(root, assignment["base_commit"], unit_path, staged)
    current = _files(staged, unit_path)
    for rel in current:
        if not (peer / rel).is_file():
            (staged / rel).unlink()
    for rel in changed:
        if (peer / rel).is_file():
            dest = staged / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(peer / rel, dest)
    expected = {
        **stage,
        "task_id": assignment["task_id"],
        "target_unit": assignment["target_unit"],
    }

    proof_holder: dict = {}

    def trusted_verify(_target: str) -> tuple[int, dict]:
        result = verify_candidate(
            root,
            staged,
            expected,
            lambda candidate, unit: run_scoped_verify(
                candidate, unit, tool_root=context.config.venv_dir.parent
            ),
        )
        proof_holder.update(result[1])
        return result

    accepted = accept_handback(staged, handback, expected, trusted_verify)
    if accepted != "ACCEPTED":
        raise ValueError("trusted handback rejected")
    return changed, proof_holder


def run_agy_peer(
    repo_root: Path,
    config: AgyHostConfig,
    assignment: dict[str, Any],
    code_search: Any = None,
) -> dict[str, Any]:
    """Run one pinned host peer and accept only audited, scoped, verified edits."""
    del code_search
    root = (config.trusted_repo_root or repo_root).resolve(strict=True)
    identity = _validate_config(config, assignment, root)
    anchors = _anchors(root)
    _hook_command(root)
    base = assignment["base_commit"]
    unit_path = assignment["unit_path"]
    if assignment["target_unit"] != unit_path.rsplit("/", 1)[-1]:
        raise ValueError("wrong assigned target unit")
    with tempfile.TemporaryDirectory(prefix="s3-agy-") as scratch:
        run_root = Path(scratch).resolve()
        peer = run_root / "worktree"
        if not peer.resolve().is_relative_to(run_root):
            raise ValueError("worktree escapes run root")
        _git(root, "worktree", "add", "--detach", str(peer), base)
        try:
            context = RunContext(root, peer, run_root, config, assignment, anchors)
            preflight, tools, surface, response, baseline = _launch_peer(context)
            status = _run(
                [str(config.agy_executable.resolve()), "login", "--status"],
                cwd=root,
                timeout=15,
            )
            if (
                status.returncode
                or hashlib.sha256(status.stdout.strip().encode()).hexdigest()
                != identity
            ):
                raise ValueError("agy account changed during run")
            changed, proof = _accept_peer(context, response, baseline)
            if assignment.get("publish_to_worktree") is True:
                _publish(peer, repo_root, changed, base)
            return {
                "status": "ACCEPTED",
                "adapter": "agy",
                "task_id": assignment["task_id"],
                "target_unit": assignment["target_unit"],
                "base_commit": base,
                "changed_files": sorted(changed),
                "trusted_scoped_verify": "PASS",
                "agy_version": AGY_VERSION,
                "hooks_sha256": anchors[".agents/hooks.json"],
                "cedar_sha256": anchors["harness/core/policies/core.cedar"],
                "preflight": preflight,
                "tool_calls": tools,
                "tool_surface": surface,
                "hook_audit_count": len(tools),
                "verify_scope": proof["scope"],
                "remaining_goals": proof["remaining_goals"],
            }
        finally:
            _git(root, "worktree", "remove", "--force", str(peer))
            subprocess.run(
                ["git", "-C", str(root), "worktree", "prune"],
                check=False,
                capture_output=True,
            )
