"""P-TLA CLI runner supporting --mode arch, trace, and sabotage (bypass | unbounded)."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

from harness.plugins.verifiers.common import (
    REPO_ROOT,
    emit_stdout,
    find_java_21,
    find_tla2tools_jar,
    truncate_goal,
    write_verifier_result,
)
from harness.plugins.verifiers.tla_tlc.trace_validator import validate_trace

TLA_DIR = Path(__file__).resolve().parent


def _run_tlc(tla_file: Path, cfg_file: Path, timeout_ms: int) -> tuple[int, str]:
    java = find_java_21()
    jar = find_tla2tools_jar()
    if java is None or jar is None:
        return 2, "Missing Java 11+/21 runtime or tla2tools.jar for P-TLA."
    with tempfile.TemporaryDirectory(prefix="tlc_work_") as tmp:
        work = Path(tmp)
        shutil.copy2(tla_file, work / "fsm.tla")
        shutil.copy2(cfg_file, work / "fsm.cfg")
        meta = work / "meta"
        cmd = [java, "-XX:+UseParallelGC", "-cp", str(jar), "tlc2.TLC", "-workers", "auto", "-metadir", str(meta), "-config", "fsm.cfg", "fsm.tla"]
        try:
            proc = subprocess.run(cmd, cwd=str(work), check=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout_ms / 1000.0)
        except subprocess.TimeoutExpired:
            return 20, "P-TLA TLC timed out."
        out = (proc.stdout + "\n" + proc.stderr).strip()
        if proc.returncode == 0 and "No error has been found" in out:
            return 0, out
        return 1, out


def _sabotaged_spec(kind: str) -> str:
    base = (TLA_DIR / "fsm.tla").read_text(encoding="utf-8")
    if kind == "bypass":
        target = 'ExecPass(t) ==\n    /\\ state[t] = "AADR04_EXEC_LOOP"\n    /\\ state\' = [state EXCEPT ![t] = "AADR05_KERNEL_PROOF"]'
        mutated = 'ExecPass(t) ==\n    /\\ state[t] = "AADR04_EXEC_LOOP"\n    /\\ state\' = [state EXCEPT ![t] = "AADR07_DEPLOY"]'
        return base.replace(target, mutated)
    target = "ExecRetry(t) ==\n    /\\ state[t] = \"AADR04_EXEC_LOOP\"\n    /\\ ac_attempt[t] < MaxRetries"
    mutated = "ExecRetry(t) ==\n    /\\ state[t] = \"AADR04_EXEC_LOOP\"\n    /\\ ac_attempt[t] < 4"
    return base.replace(target, mutated)


def _execute_mode(args: argparse.Namespace) -> tuple[int, str, str]:
    if args.mode == "trace":
        if not args.input or not Path(args.input).is_file():
            return 2, "CONTRACT_ERROR", "Missing --input fsm_trace.jsonl path"
        errs = validate_trace(Path(args.input), REPO_ROOT, complete=args.complete)
        return (0, "PROVED", "Trace validation passed.") if not errs else (1, "FAIL", "; ".join(errs))
    if args.mode == "sabotage":
        with tempfile.TemporaryDirectory(prefix="tlc_sab_") as tmp:
            tla_p = Path(tmp) / "fsm.tla"
            tla_p.write_text(_sabotaged_spec(args.sabotage_kind), encoding="utf-8", newline="\n")
            rc, log = _run_tlc(tla_p, TLA_DIR / "fsm.cfg", args.timeout_ms)
        if rc == 2:
            return 2, "CONTRACT_ERROR", log
        if rc == 1:
            return 1, "FAIL", f"Sabotage ({args.sabotage_kind}) caught by TLC: {log}"
        return 2, "CONTRACT_ERROR", f"Sabotage ({args.sabotage_kind}) unexpectedly passed TLC!"
    rc, log = _run_tlc(TLA_DIR / "fsm.tla", TLA_DIR / "fsm.cfg", args.timeout_ms)
    if rc == 0:
        return 0, "PROVED", log
    if rc == 2:
        return 2, "CONTRACT_ERROR", log
    return rc, "FAIL", log


def main(argv: list[str] | None = None) -> int:
    """Entry point for P-TLA (`tla_tlc`) verifier."""
    parser = argparse.ArgumentParser(prog="p-tla")
    parser.add_argument("--mode", choices=["arch", "trace", "sabotage"], default="arch")
    parser.add_argument("--sabotage-kind", choices=["bypass", "unbounded"], default="bypass")
    parser.add_argument("--input", default=None)
    parser.add_argument("--complete", action="store_true", help="Require one contiguous INIT-to-DONE task trace")
    parser.add_argument("--output", default=None)
    parser.add_argument("--log-dir", default=None)
    parser.add_argument("--task-id", default="T-ARCH")
    parser.add_argument("--format", choices=["goal", "json"], default="goal")
    parser.add_argument("--timeout-ms", type=int, default=600000)
    args = parser.parse_args(argv)

    rc, status, log_text = _execute_mode(args)
    active_goal = None if status == "PROVED" else truncate_goal(log_text)
    payload: dict[str, object] = {
        "schema_version": 1,
        "task_id": args.task_id,
        "plugin_id": "tla_tlc",
        "status": status,
        "exit_code": rc,
        "active_goal": active_goal,
    }
    log_root = Path(args.log_dir) if args.log_dir else (REPO_ROOT / ".harness" / "runs" / args.task_id / "plugins")
    out_path = Path(args.output) if args.output else None
    write_verifier_result(out_path, log_root / "tla_tlc.log", payload, log_text)
    emit_stdout(payload, args.format)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
