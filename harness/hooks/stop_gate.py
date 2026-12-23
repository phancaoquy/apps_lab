"""Stop hook gate: blocks session completion until scoped verify & debug pass."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from harness.checks.circuit_breaker import (
    build_proof_state,
    get_open_circuits,
    record_goal_outcome,
)
from harness.checks.debug_gate import list_debug_sessions
from harness.checks.freeze_lock import (
    check_harness_write_lock,
    verify_harness_lock_file,
)
from harness.checks.impact_graph import ImpactOptions, analyze_impact
from harness.checks.odoo19_structural import discover_addon_dirs
from harness.checks.state_output import validate_state_output
from harness.runner import run_static_gates


def _repo_root() -> Path:
    cwd = Path.cwd().resolve()
    for candidate in (cwd, *cwd.parents):
        if (candidate / "harness" / "config.yaml").is_file() or (candidate / ".agents" / "hooks.json").is_file():
            return candidate
    return Path(__file__).resolve().parents[2]


def _changed_module_paths(root: Path) -> list[Path]:
    changed: set[str] = set()
    for args in (
        ["diff", "--cached", "--name-only"],
        ["diff", "--name-only"],
        ["ls-files", "--others", "--exclude-standard"],
    ):
        proc = subprocess.run(
            ["git", *args],
            cwd=str(root),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if proc.returncode == 0:
            for ln in proc.stdout.splitlines():
                rel = ln.strip().replace("\\", "/")
                if rel.startswith("02_modules/"):
                    changed.add(rel)
    return [root / p for p in sorted(changed) if (root / p).exists()]


def _check_state_output_contract(
    payload: dict[str, object],
    changed_paths: list[Path],
    repo_root: Path | None = None,
) -> dict[str, str] | None:
    if not payload.get("require_state_output") and (
        not changed_paths or payload.get("stop_hook_active")
    ):
        return None
    last_msg = payload.get("last_assistant_message")
    if not isinstance(last_msg, str) or not last_msg.strip():
        return None
    out_viols = validate_state_output(last_msg, repo_root=repo_root)
    if not out_viols:
        return None
    return {
        "decision": "block",
        "reason": (
            "Default output contract violation (agentic-state-output): "
            + "; ".join(v.message for v in out_viols)
        ),
    }


def _check_preconditions(root: Path) -> dict[str, str] | None:
    if (root / "HARNESS_LOCK.sha256").is_file():
        freeze_viols = [
            *verify_harness_lock_file(root),
            *check_harness_write_lock(root),
        ]
        if freeze_viols:
            first = freeze_viols[0]
            return {
                "decision": "block",
                "reason": (
                    f"HARNESS_LOCK.sha256 freeze integrity violated "
                    f"({len(freeze_viols)} error(s)): {first.format_line()}"
                ),
            }

    unresolved_debug = list_debug_sessions(root, active_only=True)
    if unresolved_debug:
        ids = ", ".join(str(d.get("bug_id")) for d in unresolved_debug)
        return {
            "decision": "block",
            "reason": (
                f"Active debug session(s) not RESOLVED ({ids}). "
                "Complete `uv run odoo-harness debug verify <bug_id>` before stopping."
            ),
        }
    return None


def evaluate_stop_gate(
    _payload: dict[str, object],
    repo_root: Path | None = None,
) -> dict[str, str]:
    """Verify scoped 02_modules changes & debug sessions before allowing agent stop."""
    root = (repo_root or _repo_root()).resolve()
    pre = _check_preconditions(root)
    if pre is not None:
        return pre

    changed_paths = _changed_module_paths(root)
    output_block = _check_state_output_contract(_payload, changed_paths, repo_root=root)
    if output_block:
        return output_block

    if not changed_paths:
        return {}

    impact = analyze_impact(root, ImpactOptions())
    scope_key = ",".join(impact.affected_modules) or "workspace"
    open_for_scope = [
        c for c in get_open_circuits(root) if str(c.get("scope_key") or "") == scope_key
    ]
    if open_for_scope:
        return {
            "decision": "allow",
            "reason": f"CIRCUIT_OPEN on {scope_key}: escalate to human reviewer.",
        }

    addon_dirs = discover_addon_dirs(changed_paths, repo_root=root)
    if impact.affected_modules:
        extra = [
            p
            for p in discover_addon_dirs((), repo_root=root)
            if p.name in impact.affected_modules and p not in addon_dirs
        ]
        addon_dirs.extend(extra)
    if not addon_dirs:
        return {}

    results = run_static_gates(
        addon_dirs,
        repo_root=root,
        fail_fast=True,
        only_gates=set(impact.required_gates),
    )
    passed = all(g.passed for g in results)
    first_fail = next((g for g in results if not g.passed), None)
    goal_key = first_fail.name if first_fail else ""
    circuit = record_goal_outcome(
        root,
        scope_key=scope_key,
        passed=passed,
        goal_key=goal_key,
    )
    if passed:
        return {}

    proof = build_proof_state(results, scope_key=scope_key, circuit=circuit)
    if circuit.get("status") == "CIRCUIT_OPEN":
        return {
            "decision": "allow",
            "reason": f"CIRCUIT_OPEN reached; escalate goal: {json.dumps(proof)}",
        }
    return {
        "decision": "block",
        "reason": json.dumps(proof),
    }


def main() -> int:
    """Read Stop hook stdin JSON and emit decision JSON."""
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        result = evaluate_stop_gate(payload)
    except (
        OSError,
        ValueError,
        json.JSONDecodeError,
        subprocess.SubprocessError,
    ):  # pragma: no cover - fail-safe stop hook
        result = {}
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
