"""odoo-stack VerifyFull and VerifyTeardown plugin lifecycle orchestrator."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

HOOT_ADAPTER_TIMEOUT_SECONDS = 300
HOOT_ADAPTER_OUTPUT_LIMIT = 65536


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


def _default_runtime_adapters(ctx: dict[str, Any]) -> tuple[Any, Any]:
    """Resolve the repository's disposable Docker runner as the default Stage 2 provider."""
    from harness.runner import run_runtime_gate

    unit = str(ctx.get("target_unit") or "")
    root = Path(str(ctx.get("repo_root") or ".")).resolve()
    cleanup_results: list[dict[str, Any] | None] = []

    def run_suite(*, test_tags: str | None = None, upgrade: bool = False) -> bool:
        results = run_runtime_gate(unit, upgrade=upgrade, test_tags=test_tags, repo_root=root)
        cleanup = next((gate for gate in results if gate.name == "odoo19-database-cleanup"), None)
        cleanup_results.append(cleanup.to_dict() if cleanup else None)
        install = next((gate for gate in results if gate.name == "odoo19-install-and-test"), None)
        return bool(install and all(gate.passed for gate in results) and (install.details or {}).get("tests_executed"))

    def run_nodes(_ctx: dict[str, Any], files: list[Path]) -> dict[str, Any]:
        contract = _ctx.get("ac_contract") or {}
        file_nodes = {p.relative_to(_resolve_unit_dir(root, unit, contract)).as_posix() for p in files}
        nodes = [
            str(ac.get("test_node"))
            for ac in contract.get("acceptance_criteria", [])
            if ac.get("type") in {"unit", "stack_unit"}
            and ac.get("test_node")
            and str(ac["test_node"]).split("::", 1)[0].replace("\\", "/") in file_nodes
        ]
        passed: list[str] = []
        if not run_suite(upgrade=True):
            return {"passed": 0, "failed": 1, "skipped": 0, "errors": 0, "passed_nodes": []}
        for node in nodes:
            match = re.fullmatch(r"tests/(?:ac/)?test_[^:]+\.py::([^:]+)::(test_[^:]+)", node)
            if not match:
                return {"passed": len(passed), "failed": 0, "skipped": 0, "errors": 1, "passed_nodes": passed, "message": f"Unsupported locked ORM node: {node}"}
            tags = f"/{unit}:{match.group(1)}.{match.group(2)}"
            if not run_suite(test_tags=tags):
                return {"passed": len(passed), "failed": 1, "skipped": 0, "errors": 0, "passed_nodes": passed}
            passed.append(node)
        return {"passed": len(passed), "failed": 0, "skipped": 0, "errors": 0, "passed_nodes": passed}

    def teardown(_db_name: str) -> bool:
        return bool(cleanup_results) and all(
            g and g.get("passed") and g.get("details", {}).get("cleanup_confirmed") for g in cleanup_results
        )

    return run_nodes, teardown


def _run_configured_hoot(ctx: dict[str, Any]) -> dict[str, Any]:
    """Run the operator-configured Hoot adapter and validate exact result lineage."""
    root = Path(str(ctx.get("repo_root") or ".")).resolve()
    config = yaml.safe_load((root / "harness" / "config.yaml").read_text(encoding="utf-8")) or {}
    settings = (((config.get("plugins") or {}).get("odoo_stack") or {}).get("hoot") or {})
    executable = settings.get("executable")
    timeout = settings.get("timeout_seconds", HOOT_ADAPTER_TIMEOUT_SECONDS)
    if not isinstance(executable, str) or not Path(executable).is_absolute() or not Path(executable).is_file():
        raise RuntimeError("No valid absolute plugins.odoo_stack.hoot.executable configured")
    if os.name != "nt" and not os.access(executable, os.X_OK):
        raise RuntimeError("Configured Hoot executable is not executable")
    if not isinstance(timeout, int) or not 1 <= timeout <= HOOT_ADAPTER_TIMEOUT_SECONDS:
        raise RuntimeError("Configured Hoot timeout_seconds is outside the allowed range")

    proc = subprocess.run(
        [executable], input=json.dumps({"schema_version": 1, "task_id": str(ctx["task_id"]), "target_unit": str(ctx["target_unit"]), "commit_sha": _checked_commit_sha(root), "test_nodes": sorted(_expected_hoot_nodes(ctx))}, sort_keys=True),
        capture_output=True, text=True, encoding="utf-8", timeout=timeout, check=False, cwd=str(root),
    )
    if proc.returncode != 0 or len(proc.stdout.encode("utf-8")) > HOOT_ADAPTER_OUTPUT_LIMIT:
        raise RuntimeError("Configured Hoot provider failed or returned oversized output")
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Configured Hoot provider returned invalid JSON") from exc
    expected_nodes = _expected_hoot_nodes(ctx)
    observed_nodes = result.get("passed_nodes") if isinstance(result, dict) else None
    identity_matches = (
        isinstance(result, dict)
        and result.get("schema_version") == 1
        and result.get("task_id") == ctx.get("task_id")
        and result.get("target_unit") == ctx.get("target_unit")
        and result.get("commit_sha") == _checked_commit_sha(root)
    )
    if not identity_matches or not isinstance(observed_nodes, list) or set(observed_nodes) != expected_nodes:
        raise RuntimeError("Configured Hoot result identity or exact passed_nodes did not match request")
    return result


def _expected_hoot_nodes(ctx: dict[str, Any]) -> set[str]:
    return {str(ac["test_node"]) for ac in (ctx.get("ac_contract") or {}).get("acceptance_criteria", []) if ac.get("type") == "stack_unit" and ac.get("test_node")}


def _checked_commit_sha(root: Path) -> str:
    proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(root), capture_output=True, text=True, check=False)
    commit = proc.stdout.strip()
    if proc.returncode != 0 or not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise RuntimeError("Cannot bind Hoot results to a checked Git revision")
    return commit


def _run_hoot_if_applicable(unit_dir: Path, contract: dict[str, Any], ctx: dict[str, Any]) -> tuple[dict[str, int] | None, list[str], dict[str, Any] | None]:
    has_js = (unit_dir / "static" / "tests").is_dir() and any((unit_dir / "static" / "tests").glob("*.test.js"))
    has_stack_ac = any(ac.get("type") == "stack_unit" for ac in contract.get("acceptance_criteria", []))
    if not (has_js or has_stack_ac):
        return None, [], None
    runner = ctx.get("hoot_runner") or _run_configured_hoot
    try:
        res = runner(ctx)
    except Exception as exc:
        return None, [], {"status": "FAIL", "exit_code": 2, "rule_id": "HOOT-RUNNER-ABSENT", "message": str(exc)}
    counts = ("passed", "failed", "skipped", "errors")
    if not isinstance(res, dict) or any(type(res.get(key)) is not int or res[key] < 0 for key in counts):
        return None, [], {"status": "FAIL", "exit_code": 1, "rule_id": "HOOT-TEST-FAIL", "message": "Hoot must return four measured integer counts"}
    su = {key: res[key] for key in counts}
    passed_nodes = res.get("passed_nodes")
    expected_nodes = _expected_hoot_nodes({"ac_contract": contract})
    nodes_valid = (
        bool(expected_nodes) and isinstance(passed_nodes, list) and all(isinstance(node, str) for node in passed_nodes)
        and len(passed_nodes) == len(expected_nodes) == su["passed"] and set(passed_nodes) == expected_nodes
    )
    if not nodes_valid or any(su[key] for key in counts[1:]):
        return su, [], {"status": "FAIL", "exit_code": 1, "rule_id": "HOOT-TEST-FAIL", "message": f"@odoo/hoot failed or did not attribute locked nodes: expected={sorted(expected_nodes)}, observed={passed_nodes}, counts={su}"}
    return su, passed_nodes, None


def run_verify_full(ctx: dict[str, Any]) -> dict[str, Any]:
    """Execute Odoo ORM/Hoot/migration/golden verification and emit ui_probe_target & teardown_handle."""
    root = Path(str(ctx.get("repo_root") or ".")).resolve()
    unit = str(ctx.get("target_unit") or "").strip()
    contract = ctx.get("ac_contract") or {}
    unit_dir = _resolve_unit_dir(root, unit, contract)
    ui_tier = str(((contract.get("stack_extensions") or {}).get("odoo_stack") or {}).get("ui_tier") or "none")
    artifacts = ctx.setdefault("verify_full_artifacts", {})

    default_orm_runner, default_teardown = _default_runtime_adapters(ctx)
    orm_runner = ctx.get("orm_test_runner") or default_orm_runner
    hoot_runner = ctx.get("hoot_runner")
    db_name = f"odoo_ephemeral_{ctx.get('task_id') or unit}"
    artifacts["teardown_handle"] = {"cleanup_required": False, "cleanup_results": []}
    if callable(ctx.get("teardown_fn")):
        artifacts["teardown_handle"] = {"cleanup_required": True, "db_names": [db_name], "drop_fn": ctx["teardown_fn"]}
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
    for ac in contract.get("acceptance_criteria", []):
        if ac.get("type") not in {"unit", "stack_unit"} or not ac.get("test_node"):
            continue
        rel_test = str(ac["test_node"]).split("::", 1)[0].replace("\\", "/")
        ac_test = unit_dir / rel_test
        if rel_test.startswith("tests/ac/") and ac_test.is_file() and _has_orm_imports(ac_test) and ac_test not in orm_tests:
            orm_tests.append(ac_test)
    orm_tests.sort()
    orm_nodes: list[str] = []
    if orm_tests:
        if not callable(orm_runner):
            return {"status": "FAIL", "exit_code": 2, "rule_id": "ORM-RUNNER-ABSENT", "message": "Stage 2 orm_test_runner is required when addon ORM tests exist"}
        artifacts["teardown_handle"]["cleanup_required"] = True
        if artifacts["teardown_handle"].get("drop_fn") is None:
            artifacts["teardown_handle"].update(db_names=["runtime-checks"], drop_fn=default_teardown)
        o_res = orm_runner(ctx, orm_tests)
        if any(int(o_res.get(key, 0)) > 0 for key in ("failed", "skipped", "errors")):
            return {"status": "FAIL", "exit_code": 1, "rule_id": "ORM-TEST-FAIL", "message": "ORM unit tests failed"}
        orm_nodes.extend(str(n) for n in (o_res.get("passed_nodes") or []))

    expected_orm_nodes = {
        str(ac.get("test_node"))
        for ac in contract.get("acceptance_criteria", [])
        if ac.get("type") in {"unit", "stack_unit"} and ac.get("test_node")
        and (unit_dir / str(ac["test_node"]).split("::", 1)[0].replace("\\", "/")).is_file()
        and _has_orm_imports(unit_dir / str(ac["test_node"]).split("::", 1)[0].replace("\\", "/"))
    }
    missing_orm_nodes = expected_orm_nodes - set(orm_nodes)
    if missing_orm_nodes:
        return {"status": "FAIL", "exit_code": 1, "rule_id": "ORM-AC-NODE-MISSING", "message": f"Locked ORM AC nodes were not reported as passed: {sorted(missing_orm_nodes)}"}

    stack_unit, hoot_nodes, hoot_fail = _run_hoot_if_applicable(unit_dir, contract, {**ctx, "hoot_runner": hoot_runner})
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
    if handle.get("cleanup_required") is False:
        return {"status": "PASS", "exit_code": 0, "orphaned_dbs": 0, "cleanup_observed": True, "cleanup_required": False}
    if not callable(drop_fn) or not db_names:
        return {"status": "FAIL", "exit_code": 2, "orphaned_dbs": len(db_names), "message": "Stage 2 teardown provider and database handles are required"}
    try:
        for db in db_names:
            result = drop_fn(db)
            if result is False:
                raise RuntimeError(f"Teardown provider did not confirm database removal: {db}")
    except Exception as exc:
        return {"status": "FAIL", "exit_code": 1, "orphaned_dbs": len(db_names), "message": str(exc)}
    return {"status": "PASS", "exit_code": 0, "orphaned_dbs": 0, "cleanup_observed": True}
