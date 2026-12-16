"""P-Z3 SMT verifier CLI runner (AADR-00 S3)."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from harness.plugins.verifiers.common import (
    REPO_ROOT,
    emit_stdout,
    truncate_goal,
    write_verifier_result,
)
from harness.plugins.verifiers.z3_smt.contracts_solver import (
    check_branch_completeness,
    check_bridge_and_lineage,
    check_state_parity,
    run_plugin_constraints,
)
from harness.plugins.verifiers.z3_smt.policy_solver import check_policy_unsat


def _import_z3() -> Any | None:
    try:
        import z3

        return z3 if hasattr(z3, "Solver") else None
    except (ImportError, ModuleNotFoundError):
        return None


def _finish(
    args: argparse.Namespace,
    log_path: Path,
    outcome: tuple[str, int, str | None],
    log_text: str,
) -> int:
    status, exit_code, goal = outcome
    payload: dict[str, object] = {
        "schema_version": 1,
        "task_id": args.task_id,
        "plugin_id": "z3_smt",
        "status": status,
        "exit_code": exit_code,
        "active_goal": truncate_goal(goal) if goal else None,
    }
    write_verifier_result(Path(args.output) if args.output else None, log_path, payload, log_text)
    emit_stdout(payload, args.format)
    return exit_code


def _run_timeout_sabotage(z3_mod: Any) -> list[str]:
    solver = z3_mod.Solver()
    solver.set("timeout", 1)
    x, y, z = z3_mod.Ints("x y z")
    solver.add(x > 1, y > 1, z > 1, x * x * x + y * y * y == z * z * z)
    res = solver.check()
    if res != z3_mod.unsat:
        return [f"timeout: z3 solver returned {res} (fail-closed as FAIL exit 1)"]
    return ["timeout: forced fail-closed check"]


def _run_sabotage_kind(kind: str, z3_mod: Any) -> list[str]:
    if kind in {"branch_gap", "branch_overlap"}:
        return check_branch_completeness(z3_mod, sabotage_kind=kind)
    if kind == "bridge_conflict":
        return check_bridge_and_lineage(z3_mod, sabotage_conflict=True)
    if kind == "state_mismatch":
        return check_state_parity(REPO_ROOT, sabotage_mismatch=True)
    if kind == "policy_conflict":
        return check_policy_unsat(REPO_ROOT, z3_mod, sabotage_conflict=True)
    return _run_timeout_sabotage(z3_mod)


def main(argv: list[str] | None = None) -> int:
    """Run P-Z3 arch or sabotage verification and emit plugin_result.v1.json."""
    parser = argparse.ArgumentParser(description="P-Z3 formal SMT verifier")
    parser.add_argument("--mode", choices=["arch", "sabotage"], default="arch")
    parser.add_argument(
        "--sabotage-kind",
        choices=["branch_gap", "branch_overlap", "bridge_conflict", "state_mismatch", "policy_conflict", "timeout"],
        default="branch_gap",
    )
    parser.add_argument("--task-id", default="T-Z3")
    parser.add_argument("--format", choices=["goal", "json"], default="goal")
    parser.add_argument("--log-dir")
    parser.add_argument("--output")
    parser.add_argument("--input", help="Accepted for CLI parity with IVerifierPlugin")
    args = parser.parse_args(argv)

    log_dir = Path(args.log_dir) if args.log_dir else REPO_ROOT / ".harness" / "runs" / args.task_id / "plugins"
    log_path = log_dir / "z3_smt.log"

    z3_mod = _import_z3()
    if z3_mod is None:
        return _finish(
            args,
            log_path,
            ("CONTRACT_ERROR", 2, "z3-solver package unavailable in Python environment."),
            "CONTRACT_ERROR: z3 unavailable",
        )

    if args.mode == "arch":
        errors: list[str] = []
        logs: list[str] = []
        for label, errs in (
            ("state_parity", check_state_parity(REPO_ROOT)),
            ("bridge_soundness", check_bridge_and_lineage(z3_mod)),
            ("branch_completeness", check_branch_completeness(z3_mod)),
            ("plugin_arch_constraints", run_plugin_constraints(REPO_ROOT, z3_mod)),
            ("policy_unsat", check_policy_unsat(REPO_ROOT, z3_mod)),
        ):
            status_tag = "UNSAT" if label == "policy_unsat" and not errs else ("PROVED" if not errs else "FAIL")
            logs.append(f"{label}: {status_tag} ({len(errs)} conflict(s))")
            errors.extend(errs)
        log_text = "\n".join([*logs, *errors])
        return _finish(args, log_path, ("PROVED", 0, None) if not errors else ("FAIL", 1, "; ".join(errors)), log_text)

    sab_errors = _run_sabotage_kind(args.sabotage_kind, z3_mod)
    if sab_errors:
        return _finish(args, log_path, ("FAIL", 1, "; ".join(sab_errors)), "\n".join(sab_errors))
    return _finish(args, log_path, ("PROVED", 0, None), "sabotage unexpected PROVED")


if __name__ == "__main__":
    raise SystemExit(main())
