"""DEP-002 (cycles), DEP-003 (apps->custom), DEP-004 (ext_deps), DEP-005 (lock), DEP-009 (subset)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from packaging.requirements import InvalidRequirement, Requirement

from . import sha256_file

PYPI_ALIASES = {
    "pil": "pillow",
    "yaml": "pyyaml",
    "bs4": "beautifulsoup4",
    "cv2": "opencv-python",
    "sklearn": "scikit-learn",
    "dateutil": "python-dateutil",
}


def find_cycles(target_unit: str, addons: dict[str, tuple[str, Path, dict[str, Any]]]) -> list[list[str]]:
    """Detect dependency cycles reachable from target_unit via 3-color DFS (DEP-002)."""
    state: dict[str, int] = {}
    stack: list[str] = []
    cycles: list[list[str]] = []

    def dfs(node: str) -> None:
        state[node] = 1
        stack.append(node)
        deps = [str(d) for d in addons[node][2].get("depends", []) if str(d) in addons] if node in addons else []
        for nxt in deps:
            if state.get(nxt, 0) == 1:
                idx = stack.index(nxt)
                cycles.append([*stack[idx:], nxt])
            elif state.get(nxt, 0) == 0:
                dfs(nxt)
        stack.pop()
        state[node] = 2

    if target_unit in addons:
        dfs(target_unit)
    return cycles


def _load_dep_map(
    repo_root: Path,
    addons: dict[str, tuple[str, Path, dict[str, Any]]],
) -> dict[str, list[str]]:
    import ast

    from harness.checks.odoo19_index import load_upstream_core_index

    dep_map: dict[str, list[str]] = {}
    core = load_upstream_core_index(repo_root)
    for mod_name, meta in core.items():
        dep_map[mod_name] = [str(d) for d in meta.get("depends", [])]
    for ed in ("community", "enterprise"):
        for sub in ("odoo/addons", "addons"):
            base_addons = repo_root / "01_base" / ed / sub
            if not base_addons.is_dir():
                continue
            for mfile in base_addons.glob("*/__manifest__.py"):
                mod = mfile.parent.name
                try:
                    data = ast.literal_eval(mfile.read_text(encoding="utf-8", errors="replace"))
                except (OSError, SyntaxError, ValueError):
                    continue
                if isinstance(data, dict):
                    dep_map[mod] = [str(d) for d in data.get("depends", [])]
    for unit, (_, _, man) in addons.items():
        dep_map[unit] = [str(d) for d in man.get("depends", [])]
    return dep_map


def transitive_all_deps(
    repo_root: Path,
    target_unit: str,
    addons: dict[str, tuple[str, Path, dict[str, Any]]],
) -> list[str]:
    """Collect sorted workspace + upstream Odoo transitive dependency names."""
    dep_map = _load_dep_map(repo_root, addons)
    seen: set[str] = set()
    queue = list(dep_map.get(target_unit, []))
    while queue:
        cur = queue.pop(0)
        if cur in seen or cur == target_unit:
            continue
        seen.add(cur)
        queue.extend(dep_map.get(cur, []))
    return sorted(seen)


def transitive_workspace_deps(target_unit: str, addons: dict[str, tuple[str, Path, dict[str, Any]]]) -> list[str]:
    """Collect sorted workspace dependency unit names reachable from target_unit."""
    seen: set[str] = set()
    queue = [str(d) for d in addons[target_unit][2].get("depends", [])] if target_unit in addons else []
    while queue:
        cur = queue.pop(0)
        if cur in seen or cur == target_unit:
            continue
        seen.add(cur)
        if cur in addons:
            queue.extend(str(d) for d in addons[cur][2].get("depends", []))
    return sorted(seen)


def check_apps_custom_isolation(target_unit: str, addons: dict[str, tuple[str, Path, dict[str, Any]]], unit_rel: str) -> list[dict[str, Any]]:
    """DEP-003 (consolidated with ODOO19-ARCH-001): apps must never depend on custom."""
    if target_unit not in addons or addons[target_unit][0] != "apps":
        return []
    out: list[dict[str, Any]] = []
    for dep in [str(d) for d in addons[target_unit][2].get("depends", [])]:
        if dep in addons and addons[dep][0] == "custom":
            out.append({"rule_id": "DEP-003", "severity": "ERROR", "path": f"{unit_rel}/__manifest__.py", "message": f"apps addon {target_unit} must not depend on custom addon {dep}"})
    return out


def _approved_maps(repo_root: Path) -> tuple[dict[str, str], set[str]]:
    ap_path = repo_root / "harness" / "plugins" / "odoo-stack" / "approved_dependencies.json"
    if not ap_path.is_file():
        return {}, set()
    data = json.loads(ap_path.read_text(encoding="utf-8"))
    py_map = {str(p["name"]).lower(): str(p["specifier"]) for p in data.get("python_packages", [])}
    bin_set = {str(b["name"]).lower() for b in data.get("bin_packages", [])}
    return py_map, bin_set


def check_external_deps(repo_root: Path, manifest: dict[str, Any], unit_rel: str) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """DEP-004: Verify external_dependencies.{python,bin} against approved_dependencies.json."""
    py_map, bin_set = _approved_maps(repo_root)
    ext = manifest.get("external_dependencies") or {}
    violations: list[dict[str, Any]] = []
    approved: list[str] = []
    unapproved: list[str] = []
    stdlib = getattr(sys, "stdlib_module_names", frozenset())

    for raw_pkg in ext.get("python") or []:
        name = str(raw_pkg).strip()
        if name in stdlib:
            approved.append(name)
            continue
        canon = PYPI_ALIASES.get(name.lower(), name.lower())
        spec = py_map.get(canon) or py_map.get(name.lower())
        if spec is None:
            unapproved.append(name)
            violations.append({"rule_id": "DEP-004", "severity": "ERROR", "path": f"{unit_rel}/__manifest__.py", "message": f"Unapproved Python dependency {name!r}"})
            continue
        try:
            Requirement(f"{canon}{spec}")
        except InvalidRequirement as exc:
            violations.append({"rule_id": "DEP-004", "severity": "ERROR", "path": f"{unit_rel}/__manifest__.py", "message": f"Invalid PEP 440 specifier for {name}: {exc}"})
            continue
        approved.append(name)

    for raw_bin in ext.get("bin") or []:
        bname = str(raw_bin).strip()
        if bname.lower() not in bin_set:
            unapproved.append(bname)
            violations.append({"rule_id": "DEP-004", "severity": "ERROR", "path": f"{unit_rel}/__manifest__.py", "message": f"Unapproved binary dependency {bname!r}"})
        else:
            approved.append(bname)
    return violations, sorted(approved), sorted(unapproved)


def check_approval_lock(repo_root: Path, target_unit: str) -> tuple[list[dict[str, Any]], str | None, dict[str, Any]]:
    """DEP-005: Read ac_contract.json + approval_lock.json and validate SHA binding."""
    sdir = repo_root / "docs" / "02_specs" / target_unit
    ac_p = sdir / "ac_contract.json"
    lock_p = sdir / "approval_lock.json"
    if not ac_p.is_file() or not lock_p.is_file():
        return [{"rule_id": "DEP-005", "severity": "ERROR", "path": f"docs/02_specs/{target_unit}/approval_lock.json", "message": "Missing approval_lock.json or ac_contract.json"}], None, {}
    ac_data = json.loads(ac_p.read_text(encoding="utf-8"))
    lock_data = json.loads(lock_p.read_text(encoding="utf-8"))
    if lock_data.get("ac_contract_sha256") != sha256_file(ac_p):
        return [{"rule_id": "DEP-005", "severity": "ERROR", "path": f"docs/02_specs/{target_unit}/approval_lock.json", "message": "approval_lock ac_contract_sha256 mismatch"}], None, ac_data
    return [], sha256_file(lock_p), ac_data


def check_subset_parity(depends: list[str], ac_data: dict[str, Any], unit_rel: str) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """DEP-009: Enforce set(manifest.depends) <= set(allowed_depends)."""
    allowed = ((ac_data.get("stack_extensions") or {}).get("odoo_stack") or {}).get("allowed_depends")
    if allowed is None:
        return [], list(depends), []
    allowed_list = [str(x) for x in allowed]
    drift = sorted(set(depends) - set(allowed_list))
    viols = (
        [{"rule_id": "DEP-009", "severity": "ERROR", "path": f"{unit_rel}/__manifest__.py", "message": f"Unauthorized depends outside allowed_depends: {drift}"}]
        if drift
        else []
    )
    return viols, allowed_list, drift
