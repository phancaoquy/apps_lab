"""Core PreToolUse guardrail dispatcher (Cedar FFI when agent/FSM active; legacy compat otherwise)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from harness.hooks.pre_tool_guard.attr_dispatch import evaluate_cedar_pre_tool
from harness.hooks.pre_tool_guard.legacy_guard import evaluate_legacy_pre_tool


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def evaluate_pre_tool(
    payload: dict[str, Any],
    repo_root: Path | None = None,
    *,
    enforce_cedar: bool | None = None,
    fsm_context: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Evaluate PreToolUse hook payload via Cedar FFI or legacy Stage 1 guardrails."""
    root = (repo_root or _repo_root()).resolve()
    use_cedar = (
        enforce_cedar is True
        or fsm_context is not None
        or os.environ.get("ODOO_HARNESS_AGENT") == "1"
    )
    if use_cedar:
        return evaluate_cedar_pre_tool(payload, root, fsm_context=fsm_context)
    return evaluate_legacy_pre_tool(payload, root)


def main() -> int:
    """Read PreToolUse stdin JSON and emit fail-closed allow/deny decision JSON."""
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        result = evaluate_pre_tool(payload)
    except (OSError, json.JSONDecodeError, ValueError, RuntimeError, TypeError) as exc:  # pragma: no cover
        if os.environ.get("ODOO_HARNESS_AGENT") == "1":
            result = {"decision": "deny", "reason": f"pre_tool_guard failed closed: {exc}"}
        else:
            result = {"decision": "allow", "reason": f"pre_tool_guard skipped: {exc}"}
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


__all__ = ["evaluate_pre_tool", "main"]
