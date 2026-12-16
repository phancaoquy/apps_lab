"""AADR-06 ReviewRender & ReviewValidate hooks for Odoo technical docs delta."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any


def _pkg() -> Any:
    pkg_name = "_aadr08_docs_pkg"
    if pkg_name not in sys.modules:
        init_path = Path(__file__).resolve().parent / "__init__.py"
        spec = importlib.util.spec_from_file_location(pkg_name, init_path, submodule_search_locations=[str(init_path.parent)])
        if spec is None or spec.loader is None:
            raise ImportError("Cannot load _aadr08_docs_pkg")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[pkg_name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[pkg_name]


def _compute_unit_diff(repo_root: Path, target_unit: str) -> dict[str, Any]:
    pkg = _pkg()
    facts_mod = pkg.load_sibling("facts")
    diff_mod = pkg.load_sibling("diff")
    _, addon_dir = pkg.resolve_addon_dir(repo_root, target_unit)
    working = facts_mod.extract_facts(addon_dir, target_unit=target_unit, repo_root=repo_root)
    snap_p = pkg.latest_snapshot_path(repo_root, target_unit)
    snap = json.loads(snap_p.read_text(encoding="utf-8")) if snap_p is not None else None
    diff = diff_mod.diff_facts(snap, working, addon_dir=addon_dir)
    diff["dynamic"] = working["dynamic"]
    return diff


def run_review_render(context: dict[str, Any]) -> dict[str, Any]:
    """Render Technical Delta + security_changed + dynamic[] summary for REVIEW_REPORT.md."""
    root = Path(str(context["repo_root"])).resolve()
    unit = str(context["target_unit"])
    diff = _compute_unit_diff(root, unit)
    sec = bool(diff["security_changed"])
    dyn = diff.get("dynamic") or []
    lines = [
        "### Technical Docs & Version Bump Delta (`AADR-08`)",
        f"- **Required Bump:** `{diff['required_bump']}` (`{diff['prev_version'] or 'unreleased'}` -> `{diff['next_version']}`)",
        f"- **Security Changed (`ACL`/`ir.rule`/`res.groups`):** `{sec}`",
        f"- **Dynamic AST Entries:** {len(dyn)}",
    ]
    if diff["delta_lines"]:
        lines.append("- **Delta Summary:** " + "; ".join(diff["delta_lines"]))
    return {
        "status": "PASS",
        "required_bump": diff["required_bump"],
        "next_version": diff["next_version"],
        "security_changed": sec,
        "markdown": "\n".join(lines) + "\n",
    }


def run_review_validate(context: dict[str, Any]) -> dict[str, Any]:
    """Enforce security_changed_acknowledged & approved_target_version alignment on HITL-4/5."""
    root = Path(str(context["repo_root"])).resolve()
    unit = str(context["target_unit"])
    dec = context.get("review_decision") or {}
    if dec.get("decision") != "APPROVED":
        return {"status": "PASS", "errors": []}
    diff = _compute_unit_diff(root, unit)
    errors: list[str] = []
    sec_ack = bool(
        dec.get("security_changed_acknowledged")
        or ((dec.get("stack_extensions") or {}).get("odoo_stack") or {}).get("security_changed_acknowledged")
    )
    if diff["security_changed"] and not sec_ack:
        errors.append("AADR-06:AC-02: security_changed_acknowledged=true required when ACL/rule/group changed")
    if dec.get("release_approved") is True:
        app_ver = dec.get("approved_target_version")
        if diff["required_bump"] == "none" and app_ver is not None:
            errors.append("AADR-08 Branch A: approved_target_version must be null when required_bump == 'none'")
        elif diff["required_bump"] != "none" and app_ver != diff["next_version"]:
            errors.append(f"AADR-08 Branch B: approved_target_version {app_ver!r} != {diff['next_version']!r}")
    return {"status": "PASS" if not errors else "FAIL", "errors": errors}
