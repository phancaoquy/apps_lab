"""AADR-05:AC-12 DOCS-006 migration presence, per-model pre_upgrade_seed.json, and non-NULL verification."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from harness.core.fsm.store import resolve_harness_dir


def _load_receipts(root: Path, ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """Load `<harness_dir>/runs/*/deploy_receipt.*.json`; raise ValueError on malformed or unreadable JSON."""
    if isinstance(ctx.get("deploy_receipts"), list):
        return [r for r in ctx["deploy_receipts"] if isinstance(r, dict)]
    receipts: list[dict[str, Any]] = []
    for path in sorted((resolve_harness_dir(root) / "runs").glob("*/deploy_receipt.*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"unreadable deploy receipt {path.name}: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"deploy receipt {path.name} is not a JSON object")
        receipts.append(data)
    return receipts


def resolve_baseline_version(ctx: dict[str, Any], root: Path) -> tuple[str | None, int]:
    """Resolve baseline version by monotonic receipt_seq on (target_unit, target_env); return (ver, exit_code)."""
    unit = str(ctx.get("target_unit") or "")
    env = str(ctx.get("target_env") or "staging")
    flag_base = ctx.get("deployed_baseline")
    prior_releases = int(ctx.get("prior_releases") or 0)
    try:
        receipts = _load_receipts(root, ctx)
        matched = [r for r in receipts if r.get("target_unit") == unit and r.get("target_env") == env]
        matched.sort(key=lambda r: int(r.get("receipt_seq") or 0))
    except (ValueError, TypeError):
        return None, 2
    if not matched:
        if flag_base == "none":
            return None, 0
        if prior_releases >= 1:
            return None, 2
        return (str(flag_base) if flag_base else None), 0
    latest = matched[-1]
    status = str(latest.get("status") or "")
    if status == "ROLLBACK_FAILED":
        return None, 2
    if status == "ROLLED_BACK":
        rb_ver = latest.get("rollback_target_version")
        return (str(rb_ver) if rb_ver else None), 0
    return (str(latest["deployed_version"]) if latest.get("deployed_version") else None), 0


def _has_nonempty_migration(unit_dir: Path, target_ver: str) -> bool:
    mig_dir = unit_dir / "migrations" / target_ver
    if not mig_dir.is_dir():
        return False
    for name in ("pre-migrate.py", "post-migrate.py"):
        p = mig_dir / name
        if p.is_file() and p.read_text(encoding="utf-8").strip():
            return True
    return False


def _validate_seed_file(seed_file: Path, affected_models: list[str]) -> bool:
    if not seed_file.is_file():
        return False
    data = json.loads(seed_file.read_text(encoding="utf-8"))
    models_map = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models_map, dict):
        return False
    return all(isinstance(models_map.get(m), list) and len(models_map[m]) >= 1 for m in affected_models)


def _check_post_upgrade_invariants(res: dict[str, Any], affected: list[str], new_req_cols: list[str]) -> dict[str, Any]:
    pre_c = res.get("pre_counts") or {}
    post_c = res.get("post_counts") or {}
    null_c = res.get("null_counts") or {}
    for m in affected:
        if int(pre_c.get(m, 0)) < 1 or int(post_c.get(m, 0)) < int(pre_c.get(m, 0)):
            return {"status": "FAIL", "exit_code": 1, "rule_id": "MIGRATION-INVARIANT-FAIL", "message": f"Seeded count regression on model {m}", "migrations_checked": False}
    for col in new_req_cols:
        if int(null_c.get(col, 0)) > 0:
            return {"status": "FAIL", "exit_code": 1, "rule_id": "MIGRATION-NULL-FAIL", "message": f"Non-zero NULL rows on required stored column {col}", "migrations_checked": False}
    return {"status": "PASS", "exit_code": 0, "migrations_checked": True}


def run_migration_check(ctx: dict[str, Any]) -> dict[str, Any]:
    """Verify AADR-05:AC-12 baseline resolution, migrations/<v>/, pre_upgrade_seed.json, and post>=pre>=1."""
    root = Path(str(ctx.get("repo_root") or ".")).resolve()
    base_ver, rc = resolve_baseline_version(ctx, root)
    if rc != 0:
        return {"status": "FAIL", "exit_code": 2, "rule_id": "MIGRATION-BASELINE-ERR", "message": "Invalid or ROLLBACK_FAILED deployment baseline", "migrations_checked": False}
    if base_ver is None:
        return {"status": "PASS", "exit_code": 0, "migrations_checked": None}

    diff = ctx.get("schema_diff") or {}
    if not diff.get("is_major"):
        return {"status": "PASS", "exit_code": 0, "migrations_checked": True}

    unit_dir = Path(str(ctx.get("unit_dir") or root))
    new_ver = str(ctx.get("new_version") or "")
    affected = [str(m) for m in (diff.get("affected_models") or [])]
    new_req_cols = [str(c) for c in (diff.get("new_required_columns") or [])]
    if not _has_nonempty_migration(unit_dir, new_ver):
        return {"status": "FAIL", "exit_code": 1, "rule_id": "DOCS-006-MIGRATION", "message": f"Missing non-empty pre/post-migrate.py in migrations/{new_ver}", "migrations_checked": False}
    if not _validate_seed_file(unit_dir / "tests" / "ac" / "pre_upgrade_seed.json", affected):
        return {"status": "FAIL", "exit_code": 2, "rule_id": "MIGRATION-SEED-MISSING", "message": "Missing or incomplete tests/ac/pre_upgrade_seed.json for affected models", "migrations_checked": False}

    runner = ctx.get("upgrade_runner")
    if runner is None:
        return {"status": "FAIL", "exit_code": 2, "rule_id": "MIGRATION-RUNNER-ABSENT", "message": "Stage 2 upgrade_runner required for major migration check", "migrations_checked": False}
    return _check_post_upgrade_invariants(runner(ctx), affected, new_req_cols)
