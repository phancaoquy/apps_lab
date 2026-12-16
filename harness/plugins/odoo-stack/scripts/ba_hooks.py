"""odoo-stack AADR-01 BA hook handler (BA-ENUM-001 & BA-DEP-001)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _v(rule_id: str, path: str, msg: str) -> dict[str, Any]:
    return {"rule_id": rule_id, "severity": "ERROR", "path": path, "line": 1, "message": msg}


def _resolve_role(root: Path, dep: str) -> str:
    ac_p = root / "docs" / "02_specs" / dep / "ac_contract.json"
    if ac_p.is_file():
        data = json.loads(ac_p.read_text(encoding="utf-8"))
        role = ((data.get("stack_extensions") or {}).get("odoo_stack") or {}).get("module_role")
        if role in {"core", "feature", "bridge"}:
            return str(role)
    if dep.endswith("_bridge"):
        return "bridge"
    if (root / "02_modules" / "apps" / dep).is_dir() or dep.endswith("_core"):
        return "core"
    return "feature"


def _check_ba_enum(odoo_ext: dict[str, Any], contract: dict[str, Any], ac_rel: str) -> list[dict[str, Any]]:
    ui_tier = str(odoo_ext.get("ui_tier") or "none")
    probe = contract.get("ui_probe") or {}
    mode = str(probe.get("mode") or "backend_only")
    entry = str(probe.get("entry_target") or "").strip()
    out: list[dict[str, Any]] = []
    if ui_tier == "none" and mode != "backend_only":
        out.append(_v("BA-ENUM-001", ac_rel, f"ui_tier=='none' requires ui_probe.mode=='backend_only' (got {mode!r})"))
    elif ui_tier in {"xml_only", "owl_scss"}:
        if mode not in {"single_ui", "full_flow"}:
            out.append(_v("BA-ENUM-001", ac_rel, f"ui_tier=={ui_tier!r} requires ui_probe.mode in ['single_ui', 'full_flow']"))
        if not entry:
            out.append(_v("BA-ENUM-001", ac_rel, f"ui_tier=={ui_tier!r} requires non-empty ui_probe.entry_target"))
    return out


def _check_ba_dep(root: Path, odoo_ext: dict[str, Any], contract: dict[str, Any], ac_rel: str) -> list[dict[str, Any]]:
    deps = [str(d) for d in (odoo_ext.get("allowed_depends") or [])]
    ws = contract.get("write_scope") or {}
    unit_path = str(ws.get("target_unit_path") or "").rstrip("/")
    allowed_paths = {str(p) for p in (ws.get("allowed_paths") or [])}
    role = str(odoo_ext.get("module_role") or ("bridge" if str(contract.get("target_unit", "")).endswith("_bridge") else ("core" if unit_path.startswith("02_modules/apps/") else "feature")))
    out: list[dict[str, Any]] = []

    if len(deps) != len(set(deps)):
        out.append(_v("BA-DEP-001", ac_rel, f"Duplicate entries in allowed_depends: {deps}"))
    if "base" in deps and len(deps) > 1:
        out.append(_v("BA-DEP-001", ac_rel, "Explicit 'base' shortcut forbidden when len(allowed_depends) > 1"))

    is_apps = unit_path.startswith("02_modules/apps/")
    for dep in deps:
        is_ws = (root / "02_modules" / "apps" / dep).is_dir() or (root / "02_modules" / "custom" / dep).is_dir()
        if not is_ws:
            continue
        if is_apps and (root / "02_modules" / "custom" / dep).is_dir():
            out.append(_v("BA-DEP-001", ac_rel, f"apps unit must not depend on custom addon {dep!r}"))
        dep_role = _resolve_role(root, dep)
        if dep_role == "bridge" or (role in {"core", "feature"} and dep_role in {"feature", "bridge"}):
            out.append(_v("BA-DEP-001", ac_rel, f"Invalid layering {role} -> {dep_role} ({dep}) in allowed_depends"))

    if str(contract.get("work_kind")) == "bugfix" and unit_path:
        init_p = f"{unit_path}/tests/__init__.py"
        if init_p not in allowed_paths and f"{unit_path}/**" not in allowed_paths and f"{unit_path}/tests/**" not in allowed_paths:
            out.append(_v("BA-DEP-001", ac_rel, f"bugfix write_scope.allowed_paths must include {init_p}"))
    return out


def run_aadr01(context: dict[str, Any]) -> dict[str, Any]:
    """AADR-01 priority-20 hook checking BA-ENUM-001 & BA-DEP-001 when odoo_stack present."""
    root = Path(str(context["repo_root"])).resolve()
    unit = str(context.get("unit") or context.get("target_unit") or "")
    ac_rel = f"docs/02_specs/{unit}/ac_contract.json"
    ac_path = root / ac_rel
    if not unit or not ac_path.is_file():
        return {"passed": True, "exit_code": 0, "violations": []}
    contract = json.loads(ac_path.read_text(encoding="utf-8"))
    odoo_ext = (contract.get("stack_extensions") or {}).get("odoo_stack")
    if not isinstance(odoo_ext, dict):
        return {"passed": True, "exit_code": 0, "violations": []}

    viols = [*_check_ba_enum(odoo_ext, contract, ac_rel), *_check_ba_dep(root, odoo_ext, contract, ac_rel)]
    return {"passed": not viols, "exit_code": 1 if viols else 0, "violations": viols}
