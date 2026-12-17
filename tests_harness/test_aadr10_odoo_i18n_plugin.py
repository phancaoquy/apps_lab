"""AADR-10:AC-10..14 tests for optional standalone odoo-i18n plugin (I18N-001..005)."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import yaml
import z3

from harness.core.plugin_loader import (
    load_enabled_plugins,
    ordered_handlers,
    scan_core_imports,
)
from harness.core.skill_governance import validate_skill_dir
from harness.core.validate_contract import load_schema_registry, validate_artifact

REPO_ROOT = Path(__file__).resolve().parents[1]
I18N_DIR = REPO_ROOT / "harness" / "plugins" / "odoo-i18n"


def _load_mod(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _copy_minimal_harness(repo: Path, *, enable_i18n: bool) -> None:
    shutil.copytree(REPO_ROOT / "harness" / "core", repo / "harness" / "core")
    shutil.copy2(REPO_ROOT / "harness" / "aadr_pipeline_contracts.yaml", repo / "harness" / "aadr_pipeline_contracts.yaml")
    cfg = yaml.safe_load((REPO_ROOT / "harness" / "config.yaml").read_text(encoding="utf-8"))
    if enable_i18n and "odoo-i18n" not in cfg["enabled_plugins"]:
        cfg["enabled_plugins"].append("odoo-i18n")
    (repo / "harness" / "config.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    for pid in cfg["enabled_plugins"]:
        shutil.copytree(REPO_ROOT / "harness" / "plugins" / pid, repo / "harness" / "plugins" / pid)
    (repo / ".agents").mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO_ROOT / ".agents" / "hooks.json", repo / ".agents" / "hooks.json")


def test_ac10_manifest_schemas_z3_and_optional_disable(tmp_path: Path) -> None:
    """AC-10 & SKILL-GOV-003/004: Manifest, 19 schemas with S3, Z3 policy UNSAT when enabled; clean without it."""
    default_cfg = yaml.safe_load((REPO_ROOT / "harness" / "config.yaml").read_text(encoding="utf-8"))
    assert "odoo-i18n" not in default_cfg["enabled_plugins"]
    assert scan_core_imports(REPO_ROOT) == []
    assert validate_skill_dir(I18N_DIR / "skills" / "odoo-i18n", expected_layer="odoo-i18n") == []

    repo = tmp_path / "with_i18n"
    _copy_minimal_harness(repo, enable_i18n=True)
    plugins = load_enabled_plugins(repo)
    assert "odoo-i18n" in {p.plugin_id for p in plugins}
    assert len(load_schema_registry(repo, plugins)) == 19

    # Verify ordering >= 30 on shared hooks so odoo-i18n never preempts odoo-stack (PLUG-001).
    for ev in ("VerifyFast", "VerifyFull", "ReviewRender", "EndOfTask"):
        ids = [h.plugin_id for h in ordered_handlers(plugins, ev)]
        if "odoo-stack" in ids and "odoo-i18n" in ids:
            assert ids.index("odoo-stack") < ids.index("odoo-i18n")

    z3_mod = _load_mod("_t_z3_policy", repo / "harness" / "plugins" / "verifiers" / "z3_smt" / "policy_solver.py")
    assert z3_mod.check_policy_unsat(repo, z3) == []


def test_ac11_i18n001_ast_flags_fstrings_and_unwrapped_exceptions(tmp_path: Path) -> None:
    """AC-11 (I18N-001): Flag _(f'...'), self.env._(f'...'), and unwrapped UserError/AccessError."""
    chk = _load_mod("_t_i18n_chk", I18N_DIR / "scripts" / "i18n_check.py")
    addon = tmp_path / "02_modules" / "custom" / "x_mod"
    (addon / "models").mkdir(parents=True)
    bad_py = addon / "models" / "sale.py"
    bad_py.write_text(
        'from odoo import _\nfrom odoo.exceptions import UserError, AccessError\n'
        'def fn(self, name):\n'
        '    a = _(f"Hello {name}")\n'
        '    b = self.env._(f"Hi {name}")\n'
        '    if not a:\n        raise UserError("Bad value")\n'
        '    raise AccessError("Denied")\n',
        encoding="utf-8",
    )
    errs = chk.check_i18n_ast(addon)
    assert len(errs) == 4
    assert all(e["rule_id"] == "I18N-001" for e in errs)

    good_py = addon / "models" / "sale.py"
    good_py.write_text(
        'from odoo import _\nfrom odoo.exceptions import UserError\n'
        'def fn(self, name):\n'
        '    msg = _("Hello %s", name)\n'
        '    if not msg:\n        raise UserError(_("Bad value"))\n',
        encoding="utf-8",
    )
    assert chk.check_i18n_ast(addon) == []


def test_ac12_i18n002_deterministic_pot_export_and_diff_error(tmp_path: Path) -> None:
    """AC-12 (I18N-002): Normalized .pot deterministic across 2 runs; missing DB msgid fails ERROR."""
    ext = _load_mod("_t_i18n_ext", I18N_DIR / "scripts" / "i18n_extract.py")
    addon = tmp_path / "02_modules" / "custom" / "x_mod"
    (addon / "models").mkdir(parents=True)
    (addon / "i18n").mkdir(parents=True)
    (addon / "models" / "m.py").write_text('from odoo import _\nX = _("Alpha")\nY = _("Beta")\n', encoding="utf-8")
    (addon / "i18n" / "x_mod.pot").write_text(
        'msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"\n\nmsgid "Alpha"\nmsgstr ""\n',
        encoding="utf-8",
    )
    res1 = ext.run_verify_full({"repo_root": str(tmp_path), "task_id": "T-I18N-1", "target_unit": "x_mod", "target_unit_path": str(addon)})
    res2 = ext.run_verify_full({"repo_root": str(tmp_path), "task_id": "T-I18N-1", "target_unit": "x_mod", "target_unit_path": str(addon)})
    assert res1["status"] == "ERROR"
    assert res1["normalized_pot"] == res2["normalized_pot"]
    diff_txt = tmp_path / ".harness" / "runs" / "T-I18N-1" / "i18n_pot_diff.txt"
    assert diff_txt.is_file() and "Beta" in diff_txt.read_text(encoding="utf-8")


def test_ac13_ac14_po_grace_sync_syntax_and_review_report(tmp_path: Path) -> None:
    """AC-13/AC-14 (I18N-003..005): Duplicate .po, grace WARN vs ERROR, sync, I18N-004, ReviewRender."""
    chk = _load_mod("_t_i18n_chk2", I18N_DIR / "scripts" / "i18n_check.py")
    sync = _load_mod("_t_i18n_sync", I18N_DIR / "scripts" / "i18n_sync.py")
    gate_mod = _load_mod("_t_docs_gate", REPO_ROOT / "harness" / "plugins" / "odoo-stack" / "docs_pkg" / "gate.py")
    docs_diff = gate_mod._pkg().load_sibling("diff")

    # Resolving vi_VN from 01_base/community/odoo/addons/base/data/res.lang.csv -> vi.po
    assert chk.resolve_po_filename(REPO_ROOT, "vi_VN") == "vi.po"

    addon = tmp_path / "02_modules" / "custom" / "x_mod"
    (addon / "i18n").mkdir(parents=True)
    (addon / "models").mkdir(parents=True)
    (addon / "models" / "m.py").write_text('from odoo import _\nX = _("Alpha %s", 1)\n', encoding="utf-8")
    (addon / "i18n" / "x_mod.pot").write_text('msgid "Alpha %s"\nmsgstr ""\n', encoding="utf-8")

    # Duplicate vi_VN.po + vi.po -> ERROR
    (addon / "i18n" / "vi_VN.po").write_text('msgid "Alpha %s"\nmsgstr "Anpha %s"\n', encoding="utf-8")
    (addon / "i18n" / "vi.po").write_text('msgid "Alpha %s"\nmsgstr "Anpha %s"\n', encoding="utf-8")
    dup_res = chk.check_po_locales(REPO_ROOT, addon, ["vi_VN"], counts=(0, 0))
    assert dup_res["status"] == "ERROR"
    (addon / "i18n" / "vi_VN.po").unlink()

    # Placeholder mismatch (I18N-004) -> ERROR even when main_commit_count == 0
    (addon / "i18n" / "vi.po").write_text('msgid "Alpha %s"\nmsgstr "Anpha %d %s"\n', encoding="utf-8")
    bad_fmt = chk.check_po_locales(REPO_ROOT, addon, ["vi_VN"], counts=(0, 0))
    assert bad_fmt["status"] == "ERROR" and any(v["rule_id"] == "I18N-004" for v in bad_fmt["violations"])

    # Untranslated entry -> WARN in grace (0 commits, 0 releases), ERROR once main_commit_count >= 1
    (addon / "i18n" / "vi.po").write_text('msgid "Alpha %s"\nmsgstr ""\n', encoding="utf-8")
    grace_warn = chk.check_po_locales(REPO_ROOT, addon, ["vi_VN"], counts=(0, 0))
    assert grace_warn["status"] == "WARN"
    strict_err = chk.check_po_locales(REPO_ROOT, addon, ["vi_VN"], counts=(1, 0))
    assert strict_err["status"] == "ERROR"

    # Sync CLI updates .pot and .po cleanly
    assert sync.main(["sync", "x_mod", "--repo-root", str(tmp_path), "--unit-path", str(addon), "--locales", "vi_VN", "--json"]) == 0
    (addon / "i18n" / "vi.po").write_text('msgid "Alpha %s"\nmsgstr "Anpha %s"\n', encoding="utf-8")
    ok_res = chk.run_end_of_task(
        {"repo_root": str(tmp_path), "task_id": "T-I18N-2", "target_unit": "x_mod", "target_unit_path": str(addon), "locales": ["vi_VN"], "main_commit_count": 1}
    )
    assert ok_res["status"] == "PASS"

    rep_p = tmp_path / ".harness" / "runs" / "T-I18N-2" / "i18n_report.json"
    schema = json.loads((I18N_DIR / "schemas" / "i18n_report.v1.json").read_text(encoding="utf-8"))
    assert validate_artifact(schema, json.loads(rep_p.read_text(encoding="utf-8"))) == []

    rr = chk.run_review_render({"repo_root": str(tmp_path), "task_id": "T-I18N-2", "target_unit": "x_mod"})
    assert "vi_VN" in rr["markdown"] and "i18n" in rr["markdown"].lower()

    # AC-14: translation-only delta in AADR-08 classifies as patch
    base_f = {
        "target_unit": "x_mod",
        "series": "19.0",
        "manifest": {"version": "19.0.1.0.0", "depends": []},
        "models": {},
        "security": {"groups": [], "acl": [], "rules": []},
        "ui": {"views": [], "actions": [], "menus": [], "reports": [], "owl_registries": []},
        "automation": {"crons": [], "server_actions": []},
        "data_records": [],
        "routes": [],
        "source_sha256": "sha256:" + "0" * 64,
        "i18n": [],
    }
    work_f = {**base_f, "i18n": ["vi_VN"]}
    assert docs_diff.diff_facts(base_f, work_f, addon_dir=addon)["required_bump"] == "patch"
    assert not any(m.startswith("odoo") or "odoo_stack" in m for m in sys.modules)
