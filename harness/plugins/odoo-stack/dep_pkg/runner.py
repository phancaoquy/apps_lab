"""AADR-03 runner, CLI (`check-deps`, `init-base`), and AADR-03/OuterFence/EndOfTask hooks."""

from __future__ import annotations

import argparse
import importlib.util
import os
import sys
from pathlib import Path
from typing import Any

from harness.core.fsm.store import resolve_harness_dir


def _pkg() -> Any:
    pkg_name = "_aadr03_dep_pkg"
    if pkg_name not in sys.modules:
        init_p = Path(__file__).resolve().parent / "__init__.py"
        spec = importlib.util.spec_from_file_location(pkg_name, init_p, submodule_search_locations=[str(init_p.parent)])
        if spec is None or spec.loader is None:
            raise ImportError("Cannot load _aadr03_dep_pkg")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[pkg_name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[pkg_name]


def _build_dep_manifest_payload(ctx: dict[str, Any]) -> dict[str, Any]:
    all_v = ctx["all_v"]
    ok = not any(v["severity"] == "ERROR" for v in all_v)
    base_res = ctx["base_res"]
    coup = ctx["coup"]
    return {
        "schema_version": 1,
        "task_id": ctx["task_id"],
        "target_unit": ctx["target_unit"],
        "approval_lock_sha256": ctx["lock_sha"],
        "status": "PASS" if ok else "FAIL",
        "allowed_depends": ctx["allowed_deps"],
        "transitive_dep_paths": ctx["tpaths"],
        "circular_dependencies": ctx["cycles"],
        "layer_violations": ctx["layer_msgs"],
        "hidden_coupling_violations": coup["hidden_coupling_violations"],
        "redundant_dependencies": coup["redundant_dependencies"],
        "contract_drift_dependencies": ctx["drift_deps"],
        "violations": all_v,
        "stack_extensions": {
            "odoo_stack": {
                "module_role": ctx["role"],
                "core_sources": {
                    "community_release_sha256": base_res["community_release_sha256"],
                    "enterprise_enabled": base_res["enterprise_enabled"],
                    "enterprise_sha256": base_res["enterprise_sha256"],
                },
                "core_modified_files": base_res["core_modified_files"],
                "module_dependencies": {ctx["target_unit"]: ctx["depends"]},
                "allowed_depends": ctx["allowed_deps"],
                "dependency_footprints": coup["footprints"],
                "tier_violations": [v["message"] for v in ctx["app_v"]],
                "python_packages_approved": ctx["ext_ok"],
                "unapproved_packages_detected": ctx["ext_bad"],
            }
        },
        "exit_code": 0 if ok else 1,
    }


def _write_dep_manifest(root: Path, task_id: str, result: dict[str, Any]) -> Path:
    """Write dependency evidence to the Git-common task run directory."""
    out_path = resolve_harness_dir(root) / "runs" / task_id / "dep_manifest.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    artifact = {key: value for key, value in result.items() if key != "exit_code"}
    out_path.write_text(_pkg().canonical_json(artifact), encoding="utf-8", newline="\n")
    return out_path


def check_deps(repo_root: Path, target_unit: str, options: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
    """Run DEP-001..009 returning dep_manifest.v1.json-compliant dict + exit_code."""
    pkg = _pkg()
    opts = {**(options or {}), **kwargs}
    root = repo_root.resolve()
    task_id = str(opts.get("task_id") or "T-CHECK")
    try:
        addons = pkg.discover_all_addons(root)
    except pkg.DepParseError as exc:
        return {"status": "FAIL", "exit_code": 2, "target_unit": target_unit, "task_id": task_id, "violations": [{"rule_id": "DEP-009", "severity": "ERROR", "path": target_unit, "message": str(exc)}]}
    if target_unit not in addons:
        return {"status": "FAIL", "exit_code": 2, "target_unit": target_unit, "task_id": task_id, "violations": [{"rule_id": "DEP-005", "severity": "ERROR", "path": target_unit, "message": f"Addon not found: {target_unit}"}]}

    base_mod, graph_mod, layer_mod, foot_mod = (pkg.load_sibling(n) for n in ("base_integrity", "graph", "layering", "footprint"))
    _, addon_dir, manifest = addons[target_unit]
    unit_rel = addon_dir.resolve().relative_to(root).as_posix()
    depends = [str(d) for d in manifest.get("depends", [])]

    base_res = base_mod.check_base_integrity(root, fast_stat=bool(opts.get("fast_stat", False)))
    cycles = graph_mod.find_cycles(target_unit, addons)
    tdeps = graph_mod.transitive_workspace_deps(target_unit, addons)
    tdeps_all = graph_mod.transitive_all_deps(root, target_unit, addons)
    tpaths = sorted(addons[d][1].resolve().relative_to(root).as_posix() for d in tdeps if d in addons)
    ext_v, ext_ok, ext_bad = graph_mod.check_external_deps(root, manifest, unit_rel)
    lock_v, lock_sha, ac_data = graph_mod.check_approval_lock(root, target_unit)
    sub_v, allowed_deps, drift_deps = graph_mod.check_subset_parity(depends, ac_data, unit_rel)
    layer_v, role, layer_msgs = layer_mod.check_layering(root, target_unit, addons)
    coup = foot_mod.analyze_coupling_and_footprint(root, target_unit, addons, {"transitive_deps": tdeps_all, "end_of_task": bool(opts.get("end_of_task", False))})
    cyc_v = [{"rule_id": "DEP-002", "severity": "ERROR", "path": f"{unit_rel}/__manifest__.py", "message": f"Dependency cycle: {' -> '.join(c)}"} for c in cycles]
    app_v = graph_mod.check_apps_custom_isolation(target_unit, addons, unit_rel)
    all_v = [*base_res["violations"], *cyc_v, *app_v, *ext_v, *lock_v, *sub_v, *layer_v, *coup["violations"]]
    result = _build_dep_manifest_payload(
        {"task_id": task_id, "target_unit": target_unit, "lock_sha": lock_sha, "allowed_deps": allowed_deps, "tpaths": tpaths, "cycles": cycles, "layer_msgs": layer_msgs, "coup": coup, "drift_deps": drift_deps, "all_v": all_v, "role": role, "base_res": base_res, "depends": depends, "app_v": app_v, "ext_ok": ext_ok, "ext_bad": ext_bad}
    )
    if opts.get("write_artifact") and os.environ.get("ODOO_HARNESS_AGENT") != "1":
        _write_dep_manifest(root, task_id, result)
    return result


def run_aadr03(context: dict[str, Any]) -> dict[str, Any]:
    """AADR-03 stage hook entrypoint."""
    res = check_deps(Path(str(context["repo_root"])), str(context["target_unit"]), task_id=context.get("task_id") or "T-AADR03", write_artifact=bool(context.get("write_artifact", True)))
    return {k: v for k, v in res.items()}


def run_outer_fence(context: dict[str, Any]) -> dict[str, Any]:
    """OuterFence hook verifying DEP-001 (full SHA-256) and DEP-002..009 pre-commit."""
    return check_deps(Path(str(context["repo_root"])), str(context["target_unit"]), task_id=context.get("task_id") or "T-FENCE", end_of_task=bool(context.get("end_of_task", True)))


def run_end_of_task(context: dict[str, Any]) -> dict[str, Any]:
    """EndOfTask hook enforcing full DEP-008 + re-emitting dep_manifest.json."""
    return check_deps(Path(str(context["repo_root"])), str(context["target_unit"]), task_id=context.get("task_id") or "T-EOT", end_of_task=True, write_artifact=bool(context.get("write_artifact", True)))


def cli_check_deps(argv: list[str] | None = None) -> int:
    """CLI entrypoint for `odoo-harness check-deps <mod> [--end-of-task] [--task-id ID] [--json]`."""
    p = argparse.ArgumentParser(prog="odoo-harness check-deps")
    p.add_argument("module")
    p.add_argument("--repo-root", default=None)
    p.add_argument("--task-id", default=None)
    p.add_argument("--end-of-task", action="store_true")
    p.add_argument("--json", dest="json_output", action="store_true")
    args = p.parse_args(argv or [])
    from harness.runner import get_repo_root

    root = Path(args.repo_root).resolve() if args.repo_root else get_repo_root()
    res = check_deps(root, args.module, task_id=args.task_id, end_of_task=bool(args.end_of_task), write_artifact=bool(args.task_id))
    payload = {k: v for k, v in res.items() if k != "exit_code"}
    if args.json_output:
        sys.stdout.write(_pkg().canonical_json(payload))
    else:
        for v in res.get("violations", []):
            sys.stdout.write(f"[{v['severity']}] {v['rule_id']} {v['path']}: {v['message']}\n")
    return int(res["exit_code"])


def cli_init_base(argv: list[str] | None = None) -> int:
    """CLI entrypoint for `odoo-harness init-base [--lock-ro]`."""
    p = argparse.ArgumentParser(prog="odoo-harness init-base")
    p.add_argument("--repo-root", default=None)
    p.add_argument("--lock-ro", action="store_true")
    args = p.parse_args(argv or [])
    from harness.runner import get_repo_root

    root = Path(args.repo_root).resolve() if args.repo_root else get_repo_root()
    rep = _pkg().load_sibling("base_integrity").init_base(root, lock_ro=bool(args.lock_ro))
    sys.stdout.write(f"[OK] init-base editions={sorted(rep['editions'].keys())}\n")
    return 0
