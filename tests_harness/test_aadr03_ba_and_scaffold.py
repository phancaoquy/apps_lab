"""Tests for T-004b odoo-stack AADR-01 BA hooks (BA-ENUM-001/BA-DEP-001) and OCA scaffold."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

from harness.cli import main as cli_main
from harness.core.plugin_loader import load_enabled_plugins
from harness.scaffold import scaffold_module

REPO_ROOT = Path(__file__).resolve().parents[1]
ODOO_STACK = REPO_ROOT / "harness" / "plugins" / "odoo-stack"


def _load_script(rel: str, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, ODOO_STACK / rel)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_docs_gate() -> Any:
    import sys

    pkg_name = "_aadr08_docs_pkg"
    if pkg_name not in sys.modules:
        dp = ODOO_STACK / "docs_pkg"
        spec = importlib.util.spec_from_file_location(pkg_name, dp / "__init__.py", submodule_search_locations=[str(dp)])
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[pkg_name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[pkg_name].load_sibling("gate")


def _write_odoo_ac(
    root: Path,
    unit: str,
    *,
    ui_tier: str = "xml_only",
    ui_probe: dict[str, Any] | None = None,
    module_role: str = "feature",
    allowed_depends: list[str] | None = None,
    work_kind: str = "workflow",
    allowed_paths: list[str] | None = None,
) -> Path:
    sdir = root / "docs" / "02_specs" / unit
    sdir.mkdir(parents=True, exist_ok=True)
    ac = {
        "schema_version": 1,
        "task_id": "T-401",
        "target_unit": unit,
        "lifecycle_mode": "new",
        "work_kind": work_kind,
        "verification_tier": "standard",
        "ui_probe": ui_probe or {"mode": "single_ui", "entry_target": "menu_root"},
        "write_scope": {
            "target_unit_path": f"02_modules/custom/{unit}",
            "allowed_paths": allowed_paths if allowed_paths is not None else [f"02_modules/custom/{unit}/**"],
        },
        "stack_extensions": {
            "odoo_stack": {
                "ui_tier": ui_tier,
                "module_role": module_role,
                "allowed_depends": allowed_depends if allowed_depends is not None else ["sale"],
            }
        },
        "acs": [],
    }
    (sdir / "ac_contract.json").write_text(json.dumps(ac, indent=2) + "\n", encoding="utf-8", newline="\n")
    return sdir / "ac_contract.json"


def test_plugin_registers_aadr01_hook() -> None:
    """T-004b registers priority-20 AADR-01 hook in odoo-stack/plugin.json."""
    plugins = load_enabled_plugins(REPO_ROOT)
    odoo_p = next(p for p in plugins if p.plugin_id == "odoo-stack")
    aadr01 = [h for h in odoo_p.manifest.get("hook_handlers", []) if h["event"] == "AADR-01"]
    assert aadr01 and aadr01[0]["priority"] == 20


def test_aadr01_ac04_ba_enum_and_ba_dep_rules(tmp_path: Path) -> None:
    """AADR-01:AC-04 + BA-DEP-001: validate ui_tier/ui_probe consistency, layering, and bugfix tests/__init__.py."""
    ba_hooks = _load_script("scripts/ba_hooks.py", "_test_odoo_ba_hooks")
    root = tmp_path / "repo"

    # ui_tier == none with full_flow -> BA-ENUM-001 FAIL
    _write_odoo_ac(root, "mod_bad_enum", ui_tier="none", ui_probe={"mode": "full_flow", "entry_target": "menu"})
    r1 = ba_hooks.run_aadr01({"repo_root": str(root), "unit": "mod_bad_enum"})
    assert r1["exit_code"] == 1
    assert any(v["rule_id"] == "BA-ENUM-001" for v in r1["violations"])

    # ui_tier == xml_only missing entry_target -> BA-ENUM-001 FAIL
    _write_odoo_ac(root, "mod_no_entry", ui_tier="xml_only", ui_probe={"mode": "single_ui", "entry_target": ""})
    r2 = ba_hooks.run_aadr01({"repo_root": str(root), "unit": "mod_no_entry"})
    assert r2["exit_code"] == 1
    assert any(v["rule_id"] == "BA-ENUM-001" for v in r2["violations"])

    # feature depending on another feature addon + duplicate depends + bugfix missing tests/__init__.py -> BA-DEP-001
    (root / "02_modules" / "custom" / "other_feat").mkdir(parents=True)
    (root / "02_modules" / "custom" / "other_feat" / "__manifest__.py").write_text("{'name': 'Other', 'depends': ['base']}\n", encoding="utf-8", newline="\n")
    _write_odoo_ac(
        root,
        "mod_bad_dep",
        ui_tier="none",
        ui_probe={"mode": "backend_only", "entry_target": None},
        module_role="feature",
        allowed_depends=["other_feat", "other_feat", "base"],
        work_kind="bugfix",
        allowed_paths=["02_modules/custom/mod_bad_dep/models/**"],
    )
    r3 = ba_hooks.run_aadr01({"repo_root": str(root), "unit": "mod_bad_dep"})
    assert r3["exit_code"] == 1
    assert sum(1 for v in r3["violations"] if v["rule_id"] == "BA-DEP-001") >= 3

    # Valid contract passes cleanly
    _write_odoo_ac(
        root,
        "mod_ok",
        ui_tier="xml_only",
        ui_probe={"mode": "single_ui", "entry_target": "menu_mod_ok"},
        module_role="feature",
        allowed_depends=["sale"],
        work_kind="bugfix",
        allowed_paths=["02_modules/custom/mod_ok/models/**", "02_modules/custom/mod_ok/tests/__init__.py"],
    )
    r_ok = ba_hooks.run_aadr01({"repo_root": str(root), "unit": "mod_ok"})
    assert r_ok["exit_code"] == 0 and r_ok["passed"] is True

    # Verify detect_version wrapper returns active Odoo series
    det = _load_script("scripts/detect_version.py", "_test_odoo_det")
    assert det.detect_version(REPO_ROOT)["version"] == "19.0"
    assert callable(cli_main)


def test_aadr08_ac05_scaffold_generates_compliant_readme_and_docs(tmp_path: Path) -> None:
    """AADR-08:AC-05: Freshly scaffolded addon passes DOCS-001 & DOCS-002 (oca-gen-addon-readme) with 0 manual edits."""
    gate = _load_docs_gate()
    root = tmp_path / "repo"
    (root / "harness").mkdir(parents=True)
    (root / "harness" / "config.yaml").write_text(
        "git:\n  default_branch: main\nplugins:\n  odoo_stack:\n    docs:\n      org_name: apps_lab\n      repo_name: apps_lab\n",
        encoding="utf-8",
        newline="\n",
    )
    (root / "01_base" / "community" / "odoo").mkdir(parents=True)
    (root / "01_base" / "community" / "odoo" / "release.py").write_text("version_info = (19, 0, 0, 'final', 0, '')\n", encoding="utf-8", newline="\n")

    scaf = _load_script("scripts/scaffold.py", "_test_odoo_scaffold")
    res = scaf.scaffold_unit(
        root,
        name="x_scaf",
        tier="apps",
        summary="Clean scaffold test",
        depends=["base"],
        with_owl=False,
    )
    addon = Path(res["module_dir"])
    assert (addon / "readme" / "DESCRIPTION.md").is_file()
    assert (addon / "readme" / "USAGE.md").is_file()
    assert (addon / "README.rst").is_file()
    chk = gate.check_docs(root, "x_scaf", dry_run_root=tmp_path / "dry_scaf")
    assert chk["passed"] is True, chk["violations"]
    assert callable(scaffold_module)
