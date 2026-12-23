"""deploy-harden AADR-07 idempotent deploy & target-env receipt_seq runtime rollback."""

from __future__ import annotations

import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from harness.core.fsm.store import StateStore, resolve_harness_dir

ADAPTER_TIMEOUT_SECONDS = 120
MAX_ADAPTER_OUTPUT_BYTES = 65536


def _environment_adapter(root: Path, env: str) -> tuple[str | None, int]:
    """Return a validated absolute executable and bounded timeout for one target environment."""
    config = yaml.safe_load((root / "harness" / "config.yaml").read_text(encoding="utf-8")) or {}
    settings = ((config.get("plugins") or {}).get("deploy_harden") or {})
    targets = settings.get("targets") or {}
    target = targets.get(env) or {}
    executable = target.get("executable")
    timeout = target.get("timeout_seconds", ADAPTER_TIMEOUT_SECONDS)
    if not isinstance(executable, str) or not executable or not Path(executable).is_absolute():
        return None, ADAPTER_TIMEOUT_SECONDS
    path = Path(executable)
    if not path.is_file():
        return None, ADAPTER_TIMEOUT_SECONDS
    if os.name != "nt" and not os.access(path, os.X_OK):
        return None, ADAPTER_TIMEOUT_SECONDS
    if not isinstance(timeout, int) or not 1 <= timeout <= ADAPTER_TIMEOUT_SECONDS:
        return None, ADAPTER_TIMEOUT_SECONDS
    return str(path), timeout


def validate_deploy_adapter(root: Path, env: str) -> str | None:
    """Check adapter configuration and executable before merge begins."""
    executable, _timeout = _environment_adapter(root, env)
    return None if executable else f"No valid absolute deployment adapter configured for target environment {env!r}"


def _invoke_adapter(root: Path, ctx: dict[str, Any], operation: str, **extra: Any) -> dict[str, Any]:
    env = str(ctx.get("target_env") or "staging")
    executable, timeout = _environment_adapter(root, env)
    if executable is None:
        raise RuntimeError(f"No valid deployment adapter configured for target environment {env!r}")
    request = {
        "schema_version": 1,
        "operation": operation,
        "target_env": env,
        "target_unit": str(ctx["target_unit"]),
        "revision": str(ctx["deployed_commit_sha"]),
        **extra,
    }
    proc = subprocess.run(
        [executable],
        input=json.dumps(request, sort_keys=True),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        check=False,
        cwd=str(root),
    )
    if len(proc.stdout.encode("utf-8")) > MAX_ADAPTER_OUTPUT_BYTES or proc.returncode != 0:
        raise RuntimeError("Deployment adapter failed or returned oversized output")
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Deployment adapter returned invalid JSON") from exc
    if not isinstance(result, dict):
        raise RuntimeError("Deployment adapter response must be a JSON object")
    return result


def _deploy_callback(ctx: dict[str, Any], run_index: int) -> dict[str, Any]:
    root = Path(str(ctx["repo_root"])).resolve()
    result = _invoke_adapter(root, ctx, "deploy", run_index=run_index)
    if result.get("target_env") != ctx.get("target_env") or result.get("target_unit") != ctx.get("target_unit"):
        raise RuntimeError("Deployment adapter target did not match the requested environment and unit")
    if result.get("revision") != ctx.get("deployed_commit_sha"):
        raise RuntimeError("Deployment adapter revision did not match the approved commit")
    return result


def _rollback_callback(ctx: dict[str, Any], target_ref: str | None) -> dict[str, Any]:
    root = Path(str(ctx["repo_root"])).resolve()
    result = _invoke_adapter(root, ctx, "rollback", rollback_target=target_ref)
    if (
        result.get("target_env") != ctx.get("target_env")
        or result.get("target_unit") != ctx.get("target_unit")
        or result.get("rollback_target") != target_ref
        or result.get("restored") is not True
    ):
        raise RuntimeError("Deployment adapter did not confirm the requested rollback target")
    return {"ok": True, **result}


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _load_prior_receipts(root: Path, unit: str, env: str, current_tid: str) -> list[dict[str, Any]]:
    runs_dir = resolve_harness_dir(root) / "runs"
    found: list[dict[str, Any]] = []
    if not runs_dir.is_dir():
        return found
    for fpath in sorted(runs_dir.glob(f"*/deploy_receipt.{env}.json")):
        rec = json.loads(fpath.read_text(encoding="utf-8"))
        if rec.get("target_unit") == unit and rec.get("target_env") == env and rec.get("task_id") != current_tid:
            found.append(rec)
    found.sort(key=lambda r: int(r.get("receipt_seq") or 0))
    return found


def resolve_rollback_baseline(root: Path, ctx: dict[str, Any]) -> tuple[str | None, bool, int]:
    """Resolve target-env pre-deploy baseline; return (prev_ref, is_version, exit_code)."""
    unit = str(ctx.get("target_unit") or "")
    env = str(ctx.get("target_env") or "staging")
    tid = str(ctx.get("task_id") or "")
    flag_base = ctx.get("deployed_baseline")
    prior = _load_prior_receipts(root, unit, env, tid)

    if flag_base and flag_base not in {"none", None}:
        return str(flag_base), True, 0
    if not prior:
        return None, False, 0 if flag_base == "none" else 2

    latest = prior[-1]
    st = str(latest.get("status") or "")
    if st == "ROLLBACK_FAILED":
        return None, False, 2
    if st == "ROLLED_BACK":
        if latest.get("rollback_target_version"):
            return str(latest["rollback_target_version"]), True, 0
        if latest.get("rollback_target_commit_sha"):
            return str(latest["rollback_target_commit_sha"]), False, 0
        action = ((latest.get("stack_extensions") or {}).get("deploy_harden") or {}).get("action")
        return None, False, 0 if action == "uninstall" else 2
    if st != "DEPLOYED":
        return None, False, 2
    if latest.get("deployed_version"):
        return str(latest["deployed_version"]), True, 0
    if latest.get("deployed_commit_sha"):
        return str(latest["deployed_commit_sha"]), False, 0
    return None, False, 2


def run_aadr07_preflight(ctx: dict[str, Any]) -> str | None:
    """Check adapter and rollback readiness without connecting to the target."""
    root = Path(str(ctx["repo_root"]))
    error = validate_deploy_adapter(root, str(ctx["target_env"]))
    if error:
        return error
    _, _, baseline_rc = resolve_rollback_baseline(root, ctx)
    if baseline_rc:
        return "No confirmed rollback baseline for this target. Supply its deployed tag or explicitly confirm a fresh target."
    return None


def _build_receipt(ctx: dict[str, Any], seq: int, status: str, extras: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "receipt_seq": seq,
        "task_id": str(ctx["task_id"]),
        "target_unit": str(ctx["target_unit"]),
        "target_env": str(ctx.get("target_env") or "staging"),
        "deployed_version": ctx.get("deployed_version"),
        "approved_worktree_sha": str(ctx["approved_worktree_sha"]),
        "merged_main_sha": str(ctx["merged_main_sha"]),
        "deployed_commit_sha": str(ctx["deployed_commit_sha"]),
        "review_decision_sha256": str(ctx["review_decision_sha256"]),
        "release_entry_hash": ctx.get("release_entry_hash"),
        "git_tag": ctx.get("git_tag"),
        "idempotency_run2_changed": extras.get("idempotency_run2_changed"),
        "rollback_target_version": extras.get("rollback_target_version"),
        "rollback_target_commit_sha": extras.get("rollback_target_commit_sha"),
        "status": status,
        "completed_at": _utc_now(),
        "stack_extensions": extras.get("stack_extensions") or {},
    }


def _handle_deploy(root: Path, ctx: dict[str, Any], seq: int, receipt_p: Path) -> dict[str, Any]:
    _, _, baseline_rc = resolve_rollback_baseline(root, ctx)
    if baseline_rc:
        return {"status": "BLOCKED", "exit_code": 10, "message": "Rollback baseline is unconfirmed"}
    deploy_fn = ctx.get("deploy_fn") or _deploy_callback
    if not callable(deploy_fn):
        return {"status": "BLOCKED", "exit_code": 10, "message": "Deployment backend is not configured"}
    try:
        r1 = deploy_fn(ctx, 1)
        r2 = deploy_fn(ctx, 2)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        return {"status": "FAIL", "exit_code": 1, "message": f"Deployment backend failed: {exc}"}
    probes = r2.get("smoke_probes") if isinstance(r2, dict) else None
    if not isinstance(r1, dict) or not isinstance(r2, dict) or not isinstance(probes, dict):
        return {"status": "FAIL", "exit_code": 1, "message": "Deployment backend omitted measured run or smoke probe results"}
    try:
        changed = int(r2["changed"])
        ok_probes = (
            int(probes["positive_passed"]) == int(probes["positive_total"])
            and int(probes["negative_blocked"]) == int(probes["negative_total"])
            and int(probes["positive_total"]) > 0
            and int(probes["negative_total"]) > 0
            and not r1.get("error")
            and not r2.get("error")
        )
    except (KeyError, TypeError, ValueError):
        return {"status": "FAIL", "exit_code": 1, "message": "Deployment backend returned incomplete probe measurements"}
    if changed != 0 or not ok_probes:
        return {"status": "FAIL", "exit_code": 1, "message": f"Deploy/probe failed: changed={changed} probes={probes}"}

    rec = _build_receipt(ctx, seq, "DEPLOYED", {"idempotency_run2_changed": changed, "stack_extensions": {"deploy_harden": {"smoke_probes": probes}}})
    receipt_p.parent.mkdir(parents=True, exist_ok=True)
    receipt_p.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"status": "DEPLOYED", "exit_code": 0, "receipt": rec, "receipt_path": str(receipt_p)}


def _handle_rollback(root: Path, ctx: dict[str, Any], seq: int, receipt_p: Path) -> dict[str, Any]:
    prev_ref, is_ver, rc = resolve_rollback_baseline(root, ctx)
    if rc != 0:
        return {"status": "ROLLBACK_FAILED", "exit_code": 20, "message": "Rollback baseline resolution failed closed"}
    rb_fn = ctx.get("rollback_fn") or _rollback_callback
    if not callable(rb_fn):
        return {"status": "ROLLBACK_FAILED", "exit_code": 20, "message": "Rollback backend is not configured"}
    try:
        out = rb_fn(ctx, prev_ref)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        return {"status": "ROLLBACK_FAILED", "exit_code": 20, "message": str(exc)}
    if not isinstance(out, dict) or out.get("ok") is not True:
        return {"status": "ROLLBACK_FAILED", "exit_code": 20, "message": str(out.get("error") if isinstance(out, dict) else "Rollback backend omitted restoration result")}

    rec = _build_receipt(
        ctx,
        seq,
        "ROLLED_BACK",
        {
            "idempotency_run2_changed": None,
            "rollback_target_version": prev_ref if is_ver else None,
            "rollback_target_commit_sha": None if is_ver else prev_ref,
            "stack_extensions": {"deploy_harden": {"action": "uninstall" if prev_ref is None else "restore"}},
        },
    )
    receipt_p.parent.mkdir(parents=True, exist_ok=True)
    receipt_p.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"status": "ROLLED_BACK", "exit_code": 0, "receipt": rec, "action": "uninstall" if prev_ref is None else "restore"}


def run_aadr07(ctx: dict[str, Any]) -> dict[str, Any]:
    """Execute AADR-07 idempotent deploy or target-env runtime rollback."""
    root = Path(str(ctx.get("repo_root") or ".")).resolve()
    tid = str(ctx["task_id"])
    env = str(ctx.get("target_env") or "staging")
    seq = int(ctx.get("receipt_seq") or StateStore.from_repo(root).next_receipt_seq())
    receipt_p = resolve_harness_dir(root) / "runs" / tid / f"deploy_receipt.{env}.json"
    op = str(ctx.get("operation") or "deploy")
    if op == "rollback":
        return _handle_rollback(root, ctx, seq, receipt_p)
    return _handle_deploy(root, ctx, seq, receipt_p)
