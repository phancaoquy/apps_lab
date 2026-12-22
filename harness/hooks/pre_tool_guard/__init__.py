"""Core PreToolUse guardrail dispatcher (Cedar FFI when agent/FSM active; legacy compat otherwise)."""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness.hooks.pre_tool_guard.attr_dispatch import evaluate_cedar_pre_tool
from harness.hooks.pre_tool_guard.interactive_guard import (
    evaluate_interactive_sealed_pre_tool,
)
from harness.hooks.pre_tool_guard.legacy_guard import evaluate_legacy_pre_tool


def _repo_root() -> Path:
    # A runner can import this through the main checkout's editable .pth while
    # running in a detached worktree. Prefer the nearest checkout from cwd.
    cwd = Path.cwd().resolve()
    for candidate in (cwd, *cwd.parents):
        if (candidate / "harness" / "core" / "policies" / "core.cedar").is_file():
            return candidate
    return Path(__file__).resolve().parents[3]


def _audit_record(payload: Any, result: dict[str, str], root: Path) -> dict[str, str]:
    path = os.environ.get("ODOO_HARNESS_HOOK_AUDIT_LOG")
    if not path:
        return result
    tool_call = payload.get("toolCall") if isinstance(payload, dict) else None
    tool_name = tool_call.get("name") if isinstance(tool_call, dict) else None
    record = {
        "timestamp": datetime.now(UTC).isoformat(),
        "tool_name": str(tool_name or ""),
        "decision": result.get("decision", "deny"),
        "reason": result.get("reason", ""),
        "repo_root": str(root.resolve()),
        "pid": os.getpid(),
    }
    try:
        fd = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
        try:
            line = json.dumps(record, separators=(",", ":")) + "\n"
            encoded = line.encode("utf-8")
            if os.write(fd, encoded) != len(encoded):
                raise OSError("short audit log write")
        finally:
            os.close(fd)
    except OSError as exc:
        reason = f"Hook audit log write failed closed: {exc}"
        return {"decision": "deny", "reason": reason}
    return result


def evaluate_pre_tool(
    payload: dict[str, Any],
    repo_root: Path | None = None,
    *,
    enforce_cedar: bool | None = None,
    fsm_context: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Evaluate PreToolUse hook payload via Cedar FFI or legacy Stage 1 guardrails."""
    root = (repo_root or _repo_root()).resolve()
    if not isinstance(payload, dict):
        result = {"decision": "deny", "reason": "Malformed PreToolUse payload."}
        return _audit_record(payload, result, root)
    has_cedar_bundle = (root / "harness" / "core" / "policies" / "core.cedar").is_file()
    is_sealed = (root / "HARNESS_LOCK.sha256").is_file()
    is_worker_session = (
        enforce_cedar is True
        or fsm_context is not None
        or os.environ.get("ODOO_HARNESS_AGENT") == "1"
        or bool(os.environ.get("ODOO_HARNESS_HOOK_AUDIT_LOG"))
        or bool(os.environ.get("ODOO_HARNESS_WRITABLE_PATHS"))
    )
    if is_worker_session:
        result = evaluate_cedar_pre_tool(
            payload,
            root,
            fsm_context=fsm_context,
            allow_interactive_tools=False,
        )
    elif enforce_cedar is None and is_sealed and has_cedar_bundle:
        result = evaluate_interactive_sealed_pre_tool(payload, root)
    else:
        result = evaluate_legacy_pre_tool(payload, root)
    return _audit_record(payload, result, root)


def main(argv: list[str] | None = None) -> int:
    """Read PreToolUse stdin JSON and emit fail-closed allow/deny decision JSON."""
    raw_args = argv if argv is not None else sys.argv[1:]
    force_agent = "--agent" in raw_args or os.environ.get("ODOO_HARNESS_AGENT") == "1"
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        result = evaluate_pre_tool(payload, enforce_cedar=True if force_agent else None)
    except (
        OSError,
        json.JSONDecodeError,
        ValueError,
        RuntimeError,
        TypeError,
        AttributeError,
    ) as exc:  # pragma: no cover
        result = _audit_record(
            {},
            {"decision": "deny", "reason": f"pre_tool_guard failed closed: {exc}"},
            _repo_root(),
        )
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


__all__ = ["evaluate_pre_tool", "main"]
