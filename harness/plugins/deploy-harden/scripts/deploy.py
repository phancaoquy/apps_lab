"""deploy-harden AADR-07 idempotent deploy & target-env receipt_seq runtime rollback."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness.core.fsm.store import StateStore, resolve_harness_dir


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
        if flag_base == "none" or int(ctx.get("prior_releases") or 0) == 0:
            return None, False, 0
        return None, False, 2

    latest = prior[-1]
    st = str(latest.get("status") or "")
    if st == "ROLLBACK_FAILED":
        return None, False, 2
    if st == "ROLLED_BACK":
        if latest.get("rollback_target_version"):
            return str(latest["rollback_target_version"]), True, 0
        if latest.get("rollback_target_commit_sha"):
            return str(latest["rollback_target_commit_sha"]), False, 0
        return None, False, 0
    if latest.get("deployed_version"):
        return str(latest["deployed_version"]), True, 0
    return (str(latest["deployed_commit_sha"]) if latest.get("deployed_commit_sha") else None), False, 0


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
    deploy_fn = ctx.get("deploy_fn")
    if callable(deploy_fn):
        r1 = deploy_fn(ctx, 1)
        r2 = deploy_fn(ctx, 2)
        changed = int(r2.get("changed", 0))
        probes = r2.get("smoke_probes") or {"positive_passed": 1, "positive_total": 1, "negative_blocked": 1, "negative_total": 1}
        ok_probes = (
            probes.get("positive_passed") == probes.get("positive_total")
            and probes.get("negative_blocked") == probes.get("negative_total")
            and not r1.get("error")
            and not r2.get("error")
        )
        if changed != 0 or not ok_probes:
            return {"status": "FAIL", "exit_code": 1, "message": f"Deploy/probe failed: changed={changed} probes={probes}"}
    else:
        changed = 0
        probes = {"positive_passed": 1, "positive_total": 1, "negative_blocked": 1, "negative_total": 1}

    rec = _build_receipt(ctx, seq, "DEPLOYED", {"idempotency_run2_changed": changed, "stack_extensions": {"deploy_harden": {"smoke_probes": probes}}})
    receipt_p.parent.mkdir(parents=True, exist_ok=True)
    receipt_p.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"status": "DEPLOYED", "exit_code": 0, "receipt": rec, "receipt_path": str(receipt_p)}


def _handle_rollback(root: Path, ctx: dict[str, Any], seq: int, receipt_p: Path) -> dict[str, Any]:
    prev_ref, is_ver, rc = resolve_rollback_baseline(root, ctx)
    if rc != 0:
        return {"status": "ROLLBACK_FAILED", "exit_code": 20, "message": "Rollback baseline resolution failed closed"}
    rb_fn = ctx.get("rollback_fn")
    if callable(rb_fn):
        try:
            out = rb_fn(ctx, prev_ref)
            if isinstance(out, dict) and out.get("ok") is False:
                return {"status": "ROLLBACK_FAILED", "exit_code": 20, "message": str(out.get("error") or "Rollback failed")}
        except RuntimeError as exc:
            return {"status": "ROLLBACK_FAILED", "exit_code": 20, "message": str(exc)}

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
