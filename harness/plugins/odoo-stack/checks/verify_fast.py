"""odoo-stack VerifyFast dispatcher combining hygiene, anti-gaming, and optional UI checks."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any


def _load_sibling(stem: str) -> Any:
    target = Path(__file__).resolve().parent / f"{stem}.py"
    mod_name = f"_aadr04_checks_{stem}"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    spec = importlib.util.spec_from_file_location(mod_name, str(target))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load check module: {target}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _find_unit_dir(root: Path, unit: str, edited_path: str | None) -> Path | None:
    if edited_path:
        parts = Path(edited_path.replace("\\", "/")).parts
        if len(parts) >= 3 and parts[0] == "02_modules":
            return root / parts[0] / parts[1] / parts[2]
    for tier in ("custom", "apps"):
        cand = root / "02_modules" / tier / unit
        if cand.is_dir():
            return cand
    return None


def _scan_optional_ui(root: Path, unit: str, fpath: Path, state_ctx: dict[str, Any]) -> list[dict[str, Any]]:
    suf = fpath.suffix.lower()
    checks_dir = Path(__file__).resolve().parent
    viols: list[dict[str, Any]] = []
    if suf in {".scss", ".css"} and (checks_dir / "ui_rules_scss.py").is_file():
        mod = _load_sibling("ui_rules_scss")
        viols.extend(mod.scan_scss_file(root, unit, fpath))
    elif suf == ".xml" and (checks_dir / "ui_rules_xml.py").is_file():
        mod = _load_sibling("ui_rules_xml")
        viols.extend(mod.scan_xml_file(root, unit, fpath, state_ctx))
    return viols


def run_verify_fast(ctx: dict[str, Any]) -> dict[str, Any]:
    """Run Odoo VerifyFast AST/hygiene/anti-gaming checks in single-file or full-unit mode."""
    root = Path(str(ctx.get("repo_root") or ".")).resolve()
    unit = str(ctx.get("target_unit") or "").strip()
    edited = str(ctx["edited_path"]).replace("\\", "/") if ctx.get("edited_path") else None
    hyg = _load_sibling("hygiene")
    ag = _load_sibling("anti_gaming")

    if edited:
        target = (root / edited).resolve()
        files = [target] if target.is_file() else []
    else:
        raw_udir = ctx.get("unit_dir")
        raw_upath = ctx.get("target_unit_path")
        if raw_udir and Path(str(raw_udir)).is_dir():
            unit_dir = Path(str(raw_udir)).resolve()
        elif raw_upath and (root / str(raw_upath).strip("/")).is_dir():
            unit_dir = (root / str(raw_upath).strip("/")).resolve()
        else:
            unit_dir = _find_unit_dir(root, unit, None)
        files = sorted(p for p in unit_dir.rglob("*") if p.is_file()) if unit_dir else []

    viols: list[dict[str, Any]] = []
    for fpath in files:
        viols.extend(hyg.scan_hygiene_file(root, unit, fpath))
        viols.extend(ag.scan_odoo_anti_gaming(root, unit, fpath))
        viols.extend(_scan_optional_ui(root, unit, fpath, ctx))

    has_error = any(v.get("severity") == "ERROR" for v in viols)
    return {
        "status": "FAIL" if has_error else "PASS",
        "exit_code": 1 if has_error else 0,
        "violations": viols,
    }
