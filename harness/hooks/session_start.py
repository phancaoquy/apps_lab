"""SessionStart hook: deterministically injects compact Project State summary."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from harness.checks.circuit_breaker import get_open_circuits
from harness.checks.debug_gate import list_debug_sessions
from harness.checks.state_check import check_project_state
from harness.state import build_status_summary


def _repo_root() -> Path:
    cwd = Path.cwd().resolve()
    for candidate in (cwd, *cwd.parents):
        if (candidate / "harness" / "config.yaml").is_file() or (candidate / ".agents" / "hooks.json").is_file():
            return candidate
    return Path(__file__).resolve().parents[2]


def build_session_start_output(repo_root: Path | None = None) -> dict[str, object]:
    """Build SessionStart injectSteps JSON with compact project state summary."""
    root = (repo_root or _repo_root()).resolve()
    summary = build_status_summary(root, max_recent=3)
    violations = [v for v in check_project_state(root) if v.severity == "ERROR"]
    if violations:
        summary += f"\nState Check: FAIL ({len(violations)} error(s); run `uv run odoo-harness check-state`)"
    else:
        summary += "\nState Check: PASS (0 errors)"

    active_debug = list_debug_sessions(root, active_only=True)
    open_circuits = get_open_circuits(root)
    if active_debug:
        ids = ", ".join(f"{d.get('bug_id')}[{d.get('status')}]" for d in active_debug)
        summary += f"\nActive Debug Sessions: {ids}"
    if open_circuits:
        scopes = ", ".join(str(c.get("scope_key")) for c in open_circuits)
        summary += f"\nOpen Circuit Breakers: {scopes}"

    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": summary,
                }
            }
        ]
    }


def main() -> int:
    """Read SessionStart stdin JSON and emit injectSteps JSON."""
    try:
        _ = sys.stdin.read()
        result = build_session_start_output()
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError):  # pragma: no cover - fail-safe session startup
        result = {}
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
