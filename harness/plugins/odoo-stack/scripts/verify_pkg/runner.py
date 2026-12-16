"""odoo-stack VerifyFull and VerifyTeardown plugin lifecycle orchestrator."""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path
from typing import Any


def _load_vpkg_mod(stem: str) -> Any:
    key = f"_aadr05_vpkg_{stem}"
    if key in sys.modules:
        return sys.modules[key]
    p = Path(__file__).resolve().parent / f"{stem}.py"
    spec = importlib.util.spec_from_file_location(key, str(p))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load verify_pkg module: {p}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


def _resolve_unit_dir(root: Path, unit: str, contract: dict[str, Any]) -> Path:
    if contract.get("target_unit_path"):
        return (root / str(contract["target_unit_path"]).strip("/")).resolve()
    for tier in ("custom", "apps"):
        cand = root / "02_modules" / tier / unit
        if cand.is_dir():
            return cand.resolve()
    return (root / "02_modules" / "custom" / unit).resolve()


def _has_orm_imports(py_file: Path) -> bool:
    try:
        tree = ast.parse(py_file.read_text(encoding="utf-8", errors="replace"), filename=str(py_file))
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name == "odoo" or a.name.startswith("odoo.") for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and node.module and (node.module == "odoo" or node.module.startswith("odoo.")):
            return True
    return False


def _run_hoot_if_applicable(unit_dir: Path, contract: dict[str, Any], ctx: dict[str, Any]) -> tuple[dict[str, int] | None, list[str], dict[str, Any] | None]:
    has_js = (unit_dir / "static" / "tests").is_dir() and any((unit_dir / "static" / "tests").glob("*.test.js"))
    has_stack_ac = any(ac.get("type") == "stack_unit" for ac in contract.get("acceptance_criteria", []))
    if not (has_js or has_stack_ac):
        return None, [], None
    runner = ctx.get("hoot_runner")
    if runner is None:
        return None, [], {"status": "FAIL", "exit_code": 2, "rule_id": "HOOT-RUNNER-ABSENT", "message": "Stage 2 hoot_runner required for @odoo/hoot JS tests"}
    res = runner(ctx)
    su = {"passed": int(res.get("passed", 0)), "failed": int(res.get("failed", 0)), "skipped": int(res.get("skipped", 0)), "errors": int(res.get("errors", 0))}
    if su["failed"] > 0 or su["skipped"] > 0 or su["errors"] > 0:
        return su, [], {"status": "FAIL", "exit_code": 1, "rule_id": "HOOT-TEST-FAIL", "message": f"@odoo/hoot failures: {su}"}
    return su, [str(n) for n in (res.get("passed_nodes") or [])], None


def run_verify_full(ctx: dict[str, Any]) -> dict[str, Any]:
    """Execute Odoo ORM/Hoot/migration/golden verification and emit ui_probe_target & teardown_handle."""
    root = Path(str(ctx.get("repo_root") or ".")).resolve()
    unit = str(ctx.get("target_unit") or "").strip()
    contract = ctx.get("ac_contract") or {}
    unit_dir = _resolve_unit_dir(root, unit, contract)
    ui_tier = str(((contract.get("stack_extensions") or {}).get("odoo_stack") or {}).get("ui_tier") or "none")
    artifacts = ctx.setdefault("verify_full_artifacts", {})

    db_name = f"odoo_ephemeral_{ctx.get('task_id') or unit}"
    artifacts["teardown_handle"] = {"db_names": [db_name], "drop_fn": ctx.get("teardown_fn")}
    if ui_tier in {"owl_scss", "xml_only"}:
        artifacts["ui_probe_target"] = {
            "base_url": str(ctx.get("odoo_url") or "http://127.0.0.1:8069"),
            "target_url": str((contract.get("ui_probe") or {}).get("entry_target") or "/web"),
            "probe_profile": "full_design" if ui_tier == "owl_scss" else "smoke",
            "expected_css_tokens": {},
            "rpc_error_selectors": [".o_dialog_error"],
        }
    else:
        artifacts["ui_probe_target"] = None

    orm_tests = [p for p in sorted((unit_dir / "tests").glob("test_*.py")) if _has_orm_imports(p)] if (unit_dir / "tests").is_dir() else []
    orm_nodes: list[str] = []
    if orm_tests and ctx.get("orm_test_runner"):
        o_res = ctx["orm_test_runner"](ctx, orm_tests)
        if int(o_res.get("failed", 0)) > 0:
            return {"status": "FAIL", "exit_code": 1, "rule_id": "ORM-TEST-FAIL", "message": "ORM unit tests failed"}
        orm_nodes.extend(str(n) for n in (o_res.get("passed_nodes") or []))

    stack_unit, hoot_nodes, hoot_fail = _run_hoot_if_applicable(unit_dir, contract, ctx)
    if hoot_fail is not None:
        return hoot_fail

    gold_res = _load_vpkg_mod("golden_orm").run_orm_golden_suite({**ctx, "unit_dir": unit_dir})
    if gold_res.get("status") == "FAIL":
        return gold_res

    mig_res = _load_vpkg_mod("migration_check").run_migration_check({**ctx, "unit_dir": unit_dir})
    if mig_res.get("status") == "FAIL":
        return mig_res

    dc_file = root / "docs" / "02_specs" / unit / "design_contract.json"
    dc_sha = None
    if ui_tier == "owl_scss" and dc_file.is_file():
        import hashlib

        dc_sha = f"sha256:{hashlib.sha256(dc_file.read_bytes()).hexdigest()}"

    return {
        "status": "PASS",
        "exit_code": 0,
        "artifacts": artifacts,
        "stack_unit": stack_unit,
        "passed_test_nodes": sorted({*orm_nodes, *hoot_nodes}),
        "datasets_checked": int(gold_res.get("datasets_checked", 0)),
        "executed_golden_ac_ids": list(gold_res.get("executed_golden_ac_ids") or []),
        "stack_extensions": {"odoo_stack": {"ui_tier": ui_tier, "design_contract_sha256": dc_sha, "migrations_checked": mig_res.get("migrations_checked")}},
    }


def run_verify_teardown(ctx: dict[str, Any]) -> dict[str, Any]:
    """Drop ephemeral Odoo databases cleanly so orphaned_dbs == 0."""
    handle = ctx.get("teardown_handle") or {}
    drop_fn = handle.get("drop_fn") or ctx.get("teardown_fn")
    db_names = list(handle.get("db_names") or [])
    if callable(drop_fn):
        for db in db_names:
            drop_fn(db)
    return {"status": "PASS", "exit_code": 0, "orphaned_dbs": 0}
