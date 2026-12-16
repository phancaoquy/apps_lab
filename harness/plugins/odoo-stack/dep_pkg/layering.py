"""DEP-006 Anti-Spaghetti Layering (core / feature / bridge)."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

FANOUT_BUDGET = {"core": 3, "feature": 6, "bridge": 8}


def resolve_module_role(repo_root: Path, unit: str, tier: str) -> str:
    """Resolve module_role from ac_contract.json or deterministic naming/tier fallback."""
    ac_p = repo_root / "docs" / "02_specs" / unit / "ac_contract.json"
    if ac_p.is_file():
        data = json.loads(ac_p.read_text(encoding="utf-8"))
        role = ((data.get("stack_extensions") or {}).get("odoo_stack") or {}).get("module_role")
        if role in {"core", "feature", "bridge"}:
            return str(role)
    if unit.endswith("_bridge"):
        return "bridge"
    if tier == "apps" or unit.endswith("_core"):
        return "core"
    return "feature"


def _is_standalone_persistent_class(node: ast.ClassDef) -> bool:
    bases = [ast.unparse(b) for b in node.bases]
    if not any(b.endswith(".Model") or b == "Model" for b in bases) or any("TransientModel" in b or "AbstractModel" in b for b in bases):
        return False
    names = {
        stmt.targets[0].id
        for stmt in node.body
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name)
    }
    return "_name" in names and "_inherit" not in names


def _bridge_has_persistent_model(addon_dir: Path) -> bool:
    for py in sorted(addon_dir.rglob("*.py")):
        if "__pycache__" in py.parts or "tests" in py.parts:
            continue
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        if any(isinstance(node, ast.ClassDef) and _is_standalone_persistent_class(node) for node in tree.body):
            return True
    return False


def check_layering(repo_root: Path, target_unit: str, addons: dict[str, tuple[str, Path, dict[str, Any]]]) -> tuple[list[dict[str, Any]], str, list[str]]:
    """Enforce DEP-006 downward layering, bridge rules, and custom fan-out budgets."""
    if target_unit not in addons:
        return [], "feature", []
    roles = {u: resolve_module_role(repo_root, u, meta[0]) for u, meta in addons.items()}
    role = roles[target_unit]
    _, addon_dir, man = addons[target_unit]
    unit_rel = addon_dir.resolve().relative_to(repo_root.resolve()).as_posix()
    deps = [str(d) for d in man.get("depends", [])]
    custom_deps = [d for d in deps if d in addons]
    msgs: list[str] = []

    for dep in custom_deps:
        dep_role = roles[dep]
        if dep_role == "bridge":
            msgs.append(f"{target_unit} cannot depend on bridge addon {dep}")
        elif role == "core" and dep_role in {"feature", "bridge"}:
            msgs.append(f"core addon {target_unit} cannot depend on {dep_role} addon {dep}")
        elif role == "feature" and dep_role in {"feature", "bridge"}:
            msgs.append(f"feature addon {target_unit} cannot depend on {dep_role} addon {dep}")

    if role == "bridge":
        feat_deps = [d for d in custom_deps if roles[d] == "feature"]
        ext = man.get("external_dependencies") or {}
        if len(feat_deps) < 2 and not ext.get("python") and not ext.get("bin"):
            msgs.append(f"bridge addon {target_unit} needs >=2 custom feature deps or non-empty external_dependencies")
        if _bridge_has_persistent_model(addon_dir):
            msgs.append(f"bridge addon {target_unit} must not define standalone persistent models")

    if len(custom_deps) > FANOUT_BUDGET[role]:
        msgs.append(f"{role} addon {target_unit} exceeds custom fan-out budget ({len(custom_deps)} > {FANOUT_BUDGET[role]})")

    viols = [{"rule_id": "DEP-006", "severity": "ERROR", "path": f"{unit_rel}/__manifest__.py", "message": m} for m in msgs]
    return viols, role, msgs
