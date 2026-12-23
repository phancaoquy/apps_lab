"""Tests for AADR-08 Odoo Module Technical Docs (docs_pkg)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from harness.core.plugin_loader import (
    load_enabled_plugins,
    load_plugins,
    scan_core_imports,
)
from harness.core.validate_contract import load_schema_registry, validate_artifact

REPO_ROOT = Path(__file__).resolve().parents[1]
ODOO_STACK_DIR = REPO_ROOT / "harness" / "plugins" / "odoo-stack"
DOCS_PKG_DIR = ODOO_STACK_DIR / "docs_pkg"


def _load_docs_mod(name: str) -> Any:
    """Import a module from harness/plugins/odoo-stack/docs_pkg/ without hyphen issues."""
    pkg_name = "_aadr08_docs_pkg"
    if pkg_name not in sys.modules:
        init_path = DOCS_PKG_DIR / "__init__.py"
        spec = importlib.util.spec_from_file_location(
            pkg_name,
            init_path,
            submodule_search_locations=[str(DOCS_PKG_DIR)],
        )
        assert spec is not None and spec.loader is not None
        pkg_mod = importlib.util.module_from_spec(spec)
        sys.modules[pkg_name] = pkg_mod
        spec.loader.exec_module(pkg_mod)
    if name == "__init__":
        return sys.modules[pkg_name]
    full_name = f"{pkg_name}.{name}"
    if full_name not in sys.modules:
        mod_path = DOCS_PKG_DIR / f"{name}.py"
        spec = importlib.util.spec_from_file_location(full_name, mod_path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full_name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[full_name]


def _write_minimal_addon(
    addon_dir: Path,
    *,
    name: str = "x_demo",
    version: str = "19.0.1.0.0",
    depends: list[str] | None = None,
    models_py: str | None = None,
    acl_csv: str | None = None,
    views_xml: str | None = None,
    routes_py: str | None = None,
    i18n_files: dict[str, str] | None = None,
    fragments: dict[str, str] | None = None,
) -> Path:
    addon_dir.mkdir(parents=True, exist_ok=True)
    deps = depends if depends is not None else ["base"]
    data_files: list[str] = []
    if acl_csv is not None:
        (addon_dir / "security").mkdir(exist_ok=True)
        (addon_dir / "security" / "ir.model.access.csv").write_text(acl_csv, encoding="utf-8", newline="\n")
        data_files.append("security/ir.model.access.csv")
    if views_xml is not None:
        (addon_dir / "views").mkdir(exist_ok=True)
        (addon_dir / "views" / "views.xml").write_text(views_xml, encoding="utf-8", newline="\n")
        data_files.append("views/views.xml")
    manifest = {
        "name": name,
        "version": version,
        "license": "LGPL-3",
        "depends": deps,
        "external_dependencies": {"python": [], "bin": []},
        "data": data_files,
        "demo": [],
        "assets": {},
    }
    (addon_dir / "__manifest__.py").write_text(repr(manifest) + "\n", encoding="utf-8", newline="\n")
    (addon_dir / "__init__.py").write_text("from . import models\n", encoding="utf-8", newline="\n")
    (addon_dir / "models").mkdir(exist_ok=True)
    if models_py is None:
        models_py = (
            "from odoo import fields, models\n\n"
            "class XDemo(models.Model):\n"
            "    _name = 'x.demo'\n"
            "    _description = 'Demo'\n"
            "    name = fields.Char(required=True)\n"
        )
    (addon_dir / "models" / "__init__.py").write_text("from . import x_demo\n", encoding="utf-8", newline="\n")
    (addon_dir / "models" / "x_demo.py").write_text(models_py, encoding="utf-8", newline="\n")
    if routes_py is not None:
        (addon_dir / "controllers").mkdir(exist_ok=True)
        (addon_dir / "controllers" / "__init__.py").write_text("from . import main\n", encoding="utf-8", newline="\n")
        (addon_dir / "controllers" / "main.py").write_text(routes_py, encoding="utf-8", newline="\n")
    if i18n_files:
        (addon_dir / "i18n").mkdir(exist_ok=True)
        for fname, content in i18n_files.items():
            (addon_dir / "i18n" / fname).write_text(content, encoding="utf-8", newline="\n")
    (addon_dir / "readme").mkdir(exist_ok=True)
    (addon_dir / "readme" / "DESCRIPTION.md").write_text("Demo addon.\n", encoding="utf-8", newline="\n")
    (addon_dir / "readme" / "USAGE.md").write_text("Use demo.\n", encoding="utf-8", newline="\n")
    if fragments:
        nf = addon_dir / "readme" / "newsfragments"
        nf.mkdir(parents=True, exist_ok=True)
        for fname, content in fragments.items():
            (nf / fname).write_text(content, encoding="utf-8", newline="\n")
    return addon_dir


def test_odoo_stack_plugin_contract_and_isolation() -> None:
    """PLUG-001/PLUG-002 + schema registry load for enabled odoo-stack plugin."""
    pset = load_plugins(REPO_ROOT / "harness" / "plugins", ["verifiers", "dev-pipeline", "ba-pipeline", "odoo-stack"])
    assert pset.violations == []
    assert scan_core_imports(REPO_ROOT) == []
    plugins = load_enabled_plugins(REPO_ROOT)
    assert any(p.plugin_id == "odoo-stack" for p in plugins)
    reg = load_schema_registry(REPO_ROOT, plugins)
    assert "facts" in reg
    assert "tech_index" in reg


def test_ac01_facts_determinism_and_version_invariance(tmp_path: Path) -> None:
    """AADR-08:AC-01: Two consecutive extract_facts runs are byte-identical & source_sha256 ignores version/readme."""
    facts_mod = _load_docs_mod("facts")
    reg = load_schema_registry(REPO_ROOT)
    addon = _write_minimal_addon(
        tmp_path / "x_demo",
        acl_csv="id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink\n"
        "access_x_demo,access_x_demo,model_x_demo,base.group_user,1,1,1,0\n",
        views_xml=(
            "<odoo>\n"
            "  <record id='view_x_demo_form' model='ir.ui.view'>\n"
            "    <field name='name'>x.demo.form</field>\n"
            "    <field name='model'>x.demo</field>\n"
            "    <field name='arch' type='xml'><form><field name='name'/></form></field>\n"
            "  </record>\n"
            "</odoo>\n"
        ),
    )
    f1 = facts_mod.extract_facts(addon, target_unit="x_demo", series="19.0")
    f2 = facts_mod.extract_facts(addon, target_unit="x_demo", series="19.0")
    assert validate_artifact(reg["facts"], f1) == []
    assert facts_mod.facts_to_json(f1) == facts_mod.facts_to_json(f2)

    # Bump version & edit readme -> source_sha256 must stay invariant
    mtxt = (addon / "__manifest__.py").read_text(encoding="utf-8").replace("19.0.1.0.0", "19.0.1.0.1")
    (addon / "__manifest__.py").write_text(mtxt, encoding="utf-8", newline="\n")
    (addon / "README.rst").write_text("Changed README\n", encoding="utf-8", newline="\n")
    f3 = facts_mod.extract_facts(addon, target_unit="x_demo", series="19.0")
    assert f3["source_sha256"] == f1["source_sha256"]


def test_ac02_dynamic_constructs_recorded_not_guessed(tmp_path: Path) -> None:
    """AADR-08:AC-02: setattr field populates dynamic[] with file & line and omits from fields[]."""
    facts_mod = _load_docs_mod("facts")
    addon = _write_minimal_addon(
        tmp_path / "x_dyn",
        name="x_dyn",
        models_py=(
            "from odoo import fields, models\n\n"
            "class XDyn(models.Model):\n"
            "    _name = 'x.dyn'\n"
            "    name = fields.Char()\n\n"
            "setattr(XDyn, 'secret_code', fields.Char())\n"
        ),
    )
    facts = facts_mod.extract_facts(addon, target_unit="x_dyn", series="19.0")
    field_names = {f["name"] for f in facts["models"][0]["fields"]}
    assert "secret_code" not in field_names
    assert any(d["file"] == "models/x_demo.py" and d["line"] == 7 and "setattr" in d["reason"] for d in facts["dynamic"])


def test_ac03_syntax_error_raises_docs_009_no_writes(tmp_path: Path) -> None:
    """AADR-08:AC-03: Python syntax error returns exit_code=2 / DOCS-009 without creating files."""
    pkg = _load_docs_mod("__init__")
    facts_mod = _load_docs_mod("facts")
    addon = _write_minimal_addon(
        tmp_path / "x_bad",
        name="x_bad",
        models_py="class Bad(models.Model):\n    def oops(:\n        pass\n",
    )
    before = sorted(p.relative_to(addon).as_posix() for p in addon.rglob("*"))
    with pytest.raises(pkg.DocsParseError) as exc:
        facts_mod.extract_facts(addon, target_unit="x_bad", series="19.0")
    assert exc.value.exit_code == 2
    assert "DOCS-009" in str(exc.value)
    after = sorted(p.relative_to(addon).as_posix() for p in addon.rglob("*"))
    assert before == after


def test_ac04_bump_classifier_12_pairs(tmp_path: Path) -> None:
    """AADR-08:AC-04: 12 baseline/working pairs covering every §4 row match expected bump levels."""
    facts_mod = _load_docs_mod("facts")
    diff_mod = _load_docs_mod("diff")

    base_dir = _write_minimal_addon(
        tmp_path / "base_mod",
        name="x_diff",
        depends=["base", "mail"],
        models_py=(
            "from odoo import api, fields, models\n\n"
            "class XDiff(models.Model):\n"
            "    _name = 'x.diff'\n"
            "    _inherit = ['mail.thread']\n"
            "    name = fields.Char(required=True)\n"
            "    note = fields.Char()\n"
            "    partner_id = fields.Many2one('res.partner')\n"
            "    def action_run(self):\n"
            "        return True\n"
        ),
        acl_csv="id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink\n"
        "access_x_diff,access_x_diff,model_x_diff,base.group_user,1,1,0,0\n",
        views_xml=(
            "<odoo>\n"
            "  <record id='view_x_diff_form' model='ir.ui.view'>\n"
            "    <field name='name'>x.diff.form</field>\n"
            "    <field name='model'>x.diff</field>\n"
            "    <field name='arch' type='xml'><form><field name='name'/></form></field>\n"
            "  </record>\n"
            "</odoo>\n"
        ),
        routes_py=(
            "from odoo import http\n"
            "class C(http.Controller):\n"
            "    @http.route('/x_diff/ping', type='http', auth='public')\n"
            "    def ping(self):\n"
            "        return 'ok'\n"
        ),
    )
    base_facts = facts_mod.extract_facts(base_dir, target_unit="x_diff", series="19.0")

    def _run_case(case_name: str, **overrides: Any) -> dict[str, Any]:
        work_dir = _write_minimal_addon(
            tmp_path / case_name,
            name="x_diff",
            depends=overrides.get("depends", ["base", "mail"]),
            models_py=overrides.get(
                "models_py",
                "from odoo import api, fields, models\n\n"
                "class XDiff(models.Model):\n"
                "    _name = 'x.diff'\n"
                "    _inherit = ['mail.thread']\n"
                "    name = fields.Char(required=True)\n"
                "    note = fields.Char()\n"
                "    partner_id = fields.Many2one('res.partner')\n"
                "    def action_run(self):\n"
                "        return True\n",
            ),
            acl_csv=overrides.get(
                "acl_csv",
                "id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink\n"
                "access_x_diff,access_x_diff,model_x_diff,base.group_user,1,1,0,0\n",
            ),
            views_xml=overrides.get(
                "views_xml",
                "<odoo>\n"
                "  <record id='view_x_diff_form' model='ir.ui.view'>\n"
                "    <field name='name'>x.diff.form</field>\n"
                "    <field name='model'>x.diff</field>\n"
                "    <field name='arch' type='xml'><form><field name='name'/></form></field>\n"
                "  </record>\n"
                "</odoo>\n",
            ),
            routes_py=overrides.get(
                "routes_py",
                "from odoo import http\n"
                "class C(http.Controller):\n"
                "    @http.route('/x_diff/ping', type='http', auth='public')\n"
                "    def ping(self):\n"
                "        return 'ok'\n",
            ),
            i18n_files=overrides.get("i18n_files"),
            fragments=overrides.get("fragments"),
        )
        work_facts = facts_mod.extract_facts(work_dir, target_unit="x_diff", series="19.0")
        return diff_mod.diff_facts(base_facts, work_facts, addon_dir=work_dir)

    # 1. Delete model -> major
    assert _run_case("c01", models_py="from odoo import models\n")["required_bump"] == "major"
    # 2. Delete field -> major
    assert _run_case(
        "c02",
        models_py=(
            "from odoo import fields, models\n"
            "class XDiff(models.Model):\n"
            "    _name = 'x.diff'\n"
            "    _inherit = ['mail.thread']\n"
            "    name = fields.Char(required=True)\n"
            "    partner_id = fields.Many2one('res.partner')\n"
            "    def action_run(self):\n        return True\n"
        ),
    )["required_bump"] == "major"
    # 3. Add required=True without default -> major
    assert _run_case(
        "c03",
        models_py=(
            "from odoo import fields, models\n"
            "class XDiff(models.Model):\n"
            "    _name = 'x.diff'\n"
            "    _inherit = ['mail.thread']\n"
            "    name = fields.Char(required=True)\n"
            "    note = fields.Char()\n"
            "    partner_id = fields.Many2one('res.partner')\n"
            "    strict_code = fields.Char(required=True)\n"
            "    def action_run(self):\n        return True\n"
        ),
    )["required_bump"] == "major"
    # 4. Change field type or comodel -> major
    assert _run_case(
        "c04",
        models_py=(
            "from odoo import fields, models\n"
            "class XDiff(models.Model):\n"
            "    _name = 'x.diff'\n"
            "    _inherit = ['mail.thread']\n"
            "    name = fields.Char(required=True)\n"
            "    note = fields.Text()\n"
            "    partner_id = fields.Many2one('res.partner')\n"
            "    def action_run(self):\n        return True\n"
        ),
    )["required_bump"] == "major"
    # 5. Tighten route auth public -> user -> major
    assert _run_case(
        "c05",
        routes_py=(
            "from odoo import http\n"
            "class C(http.Controller):\n"
            "    @http.route('/x_diff/ping', type='http', auth='user')\n"
            "    def ping(self):\n        return 'ok'\n"
        ),
    )["required_bump"] == "major"
    # 6. Remove item from depends -> major
    assert _run_case("c06", depends=["base"])["required_bump"] == "major"
    # 7. Add nullable / defaulted required field -> minor
    assert _run_case(
        "c07",
        models_py=(
            "from odoo import fields, models\n"
            "class XDiff(models.Model):\n"
            "    _name = 'x.diff'\n"
            "    _inherit = ['mail.thread']\n"
            "    name = fields.Char(required=True)\n"
            "    note = fields.Char()\n"
            "    partner_id = fields.Many2one('res.partner')\n"
            "    code = fields.Char(required=True, default='NEW')\n"
            "    def action_run(self):\n        return True\n"
        ),
    )["required_bump"] == "minor"
    # 8. Add depends + add view -> minor
    assert _run_case("c08", depends=["base", "mail", "uom"])["required_bump"] == "minor"
    # 9. Change ACL -> minor & security_changed=True
    c09 = _run_case(
        "c09",
        acl_csv="id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink\n"
        "access_x_diff,access_x_diff,model_x_diff,base.group_user,1,1,1,0\n",
    )
    assert c09["required_bump"] == "minor"
    assert c09["security_changed"] is True
    # 10. Method body edit only -> patch
    assert _run_case(
        "c10",
        models_py=(
            "from odoo import api, fields, models\n\n"
            "class XDiff(models.Model):\n"
            "    _name = 'x.diff'\n"
            "    _inherit = ['mail.thread']\n"
            "    name = fields.Char(required=True)\n"
            "    note = fields.Char()\n"
            "    partner_id = fields.Many2one('res.partner')\n"
            "    def action_run(self):\n"
            "        return False\n"
        ),
    )["required_bump"] == "patch"
    # 11. i18n added OR bare doc change with newsfragment -> patch
    assert _run_case("c11a", i18n_files={"vi.po": 'msgid "Demo"\nmsgstr "Mau"\n'})["required_bump"] == "patch"
    assert _run_case("c11b", fragments={"T1.doc.md": "Clarified docs.\n"})["required_bump"] == "patch"
    # 12. Identical source_sha256 & zero newsfragments -> none
    assert _run_case("c12")["required_bump"] == "none"


def test_ac14_aggregate_determinism_and_model_ownership(tmp_path: Path) -> None:
    """AADR-08:AC-14: aggregate_docs emits byte-identical index.json mapping owners vs extenders."""
    facts_mod = _load_docs_mod("facts")
    agg_mod = _load_docs_mod("aggregate")
    reg = load_schema_registry(REPO_ROOT)

    root = tmp_path / "repo"
    mod_a = _write_minimal_addon(
        root / "02_modules" / "apps" / "mod_a",
        name="mod_a",
        models_py=(
            "from odoo import fields, models\n"
            "class ModA(models.Model):\n"
            "    _name = 'x.asset'\n"
            "    name = fields.Char()\n"
        ),
    )
    mod_b = _write_minimal_addon(
        root / "02_modules" / "apps" / "mod_b",
        name="mod_b",
        depends=["base", "mod_a"],
        models_py=(
            "from odoo import fields, models\n"
            "class ModB(models.Model):\n"
            "    _inherit = 'x.asset'\n"
            "    tag = fields.Char()\n"
        ),
    )
    fa = facts_mod.extract_facts(mod_a, target_unit="mod_a", series="19.0")
    fb = facts_mod.extract_facts(mod_b, target_unit="mod_b", series="19.0")
    rel_a = root / "docs" / "06_project" / "modules" / "mod_a" / "releases"
    rel_b = root / "docs" / "06_project" / "modules" / "mod_b" / "releases"
    rel_a.mkdir(parents=True)
    rel_b.mkdir(parents=True)
    (rel_a / "19.0.1.0.0.facts.json").write_text(facts_mod.facts_to_json(fa), encoding="utf-8", newline="\n")
    (rel_b / "19.0.1.0.0.facts.json").write_text(facts_mod.facts_to_json(fb), encoding="utf-8", newline="\n")

    idx1, md1 = agg_mod.aggregate_docs(root, source="release", write=True)
    idx2, md2 = agg_mod.aggregate_docs(root, source="release", write=True)
    assert idx1 == idx2
    assert md1 == md2
    assert (root / "docs" / "06_project" / "modules" / "index.json").read_text(encoding="utf-8") == (
        facts_mod.facts_to_json(idx1)
    )
    assert validate_artifact(reg["tech_index"], idx1) == []
    assert idx1["modules"]["mod_a"]["models_owned"] == ["x.asset"]
    assert idx1["modules"]["mod_b"]["models_owned"] == []
    assert idx1["modules"]["mod_b"]["models_extended"] == ["x.asset"]


def _seed_release_snapshot(root: Path, addon: Path, facts: dict[str, Any], ver: str) -> None:
    facts_mod = _load_docs_mod("facts")
    rel_dir = root / "docs" / "06_project" / "modules" / addon.name / "releases"
    rel_dir.mkdir(parents=True, exist_ok=True)
    snap = rel_dir / f"{ver}.facts.json"
    snap.write_text(facts_mod.facts_to_json(facts), encoding="utf-8", newline="\n")
    (addon / "readme" / "HISTORY.md").write_text(f"## {ver}\n\n- Initial release.\n", encoding="utf-8", newline="\n")
    ledger = root / "docs" / "06_project" / "module_releases.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "schema_version": 1,
        "event": "release",
        "prev_entry_hash": None,
        "entry_hash": "sha256:" + "a" * 64,
        "task_id": "T-SEED",
        "target_unit": addon.name,
        "version": ver,
        "git_tag": f"{addon.name}-{ver}",
        "approved_worktree_sha": "1" * 40,
        "merged_main_sha": "2" * 40,
        "facts_sha256": facts["source_sha256"],
        "stack_extensions": {},
    }
    ledger.write_text(json.dumps(entry, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def test_ac06_readme_render_and_hand_edit_gate(tmp_path: Path) -> None:
    """AADR-08:AC-06: README.rst rendered via oca-gen-addon-readme; 1-byte drift -> DOCS-002 ERROR."""
    facts_mod = _load_docs_mod("facts")
    render_mod = _load_docs_mod("render")
    gate_mod = _load_docs_mod("gate")

    root = tmp_path / "repo"
    (root / "harness").mkdir(parents=True)
    (root / "harness" / "config.yaml").write_text(
        "git:\n  default_branch: main\nplugins:\n  odoo_stack:\n    docs:\n      org_name: apps_lab\n      repo_name: apps_lab\n",
        encoding="utf-8",
        newline="\n",
    )
    addon = _write_minimal_addon(root / "02_modules" / "apps" / "x_demo")
    facts = facts_mod.extract_facts(addon, target_unit="x_demo", series="19.0")
    _seed_release_snapshot(root, addon, facts, "19.0.1.0.0")
    render_mod.render_readme(addon, root, series="19.0")
    rendered = (addon / "README.rst").read_text(encoding="utf-8")
    assert "x_demo" in rendered or "Demo addon." in rendered

    res_ok = gate_mod.check_docs(root, "x_demo", dry_run_root=tmp_path / "dry1")
    assert res_ok["passed"] is True, res_ok["violations"]

    # Hand-edit README.rst by 1 byte -> DOCS-002 ERROR
    (addon / "README.rst").write_text(rendered + " ", encoding="utf-8", newline="\n")
    res_bad = gate_mod.check_docs(root, "x_demo", dry_run_root=tmp_path / "dry2")
    assert res_bad["passed"] is False
    assert any(v["rule_id"] == "DOCS-002" and v["severity"] == "ERROR" for v in res_bad["violations"])


def test_ac07_ac08_ac09_released_module_docs_gates(tmp_path: Path) -> None:
    """AADR-08:AC-07/08/09: DOCS-003 version tamper, DOCS-004 missing fragment, DOCS-005 fragment level."""
    facts_mod = _load_docs_mod("facts")
    render_mod = _load_docs_mod("render")
    gate_mod = _load_docs_mod("gate")

    root = tmp_path / "repo"
    (root / "harness").mkdir(parents=True)
    (root / "harness" / "config.yaml").write_text("git:\n  default_branch: main\n", encoding="utf-8", newline="\n")
    addon = _write_minimal_addon(root / "02_modules" / "apps" / "x_demo")
    base_facts = facts_mod.extract_facts(addon, target_unit="x_demo", series="19.0")
    _seed_release_snapshot(root, addon, base_facts, "19.0.1.0.0")
    render_mod.render_readme(addon, root, series="19.0")
    ref_md = render_mod.render_reference_md(base_facts)
    (root / "docs" / "06_project" / "modules" / "x_demo" / "REFERENCE.md").write_text(ref_md, encoding="utf-8", newline="\n")

    # AC-07: hand-edited manifest version -> DOCS-003 ERROR
    mtxt = (addon / "__manifest__.py").read_text(encoding="utf-8")
    (addon / "__manifest__.py").write_text(mtxt.replace("19.0.1.0.0", "19.0.9.9.9"), encoding="utf-8", newline="\n")
    res_v = gate_mod.check_docs(root, "x_demo", dry_run_root=tmp_path / "dry_v")
    assert any(v["rule_id"] == "DOCS-003" and v["severity"] == "ERROR" for v in res_v["violations"])
    (addon / "__manifest__.py").write_text(mtxt, encoding="utf-8", newline="\n")

    # AC-08: patch code edit with no fragment -> DOCS-004 ERROR; with T1.bugfix.md -> PASS
    (addon / "models" / "x_demo.py").write_text(
        "from odoo import fields, models\n\n"
        "class XDemo(models.Model):\n"
        "    _name = 'x.demo'\n"
        "    _description = 'Demo'\n"
        "    name = fields.Char(required=True)\n"
        "    def helper(self):\n"
        "        return 1\n",
        encoding="utf-8",
        newline="\n",
    )
    res_nf = gate_mod.check_docs(root, "x_demo", dry_run_root=tmp_path / "dry_nf")
    assert any(v["rule_id"] == "DOCS-004" and v["severity"] == "ERROR" for v in res_nf["violations"])

    nf = addon / "readme" / "newsfragments"
    nf.mkdir(parents=True, exist_ok=True)
    (nf / "T1.bugfix.md").write_text("Fix helper.\n", encoding="utf-8", newline="\n")
    fast_patch = gate_mod.run_verify_fast({"repo_root": str(root), "target_unit": "x_demo"})
    assert fast_patch["status"] == "PASS", fast_patch["violations"]
    render_mod.render_readme(addon, root, series="19.0")
    res_patch = gate_mod.check_docs(root, "x_demo", dry_run_root=tmp_path / "dry_p")
    assert res_patch["passed"] is True, res_patch["violations"]

    # AC-09: new nullable field (minor) with only bugfix fragment -> DOCS-005 ERROR
    (addon / "models" / "x_demo.py").write_text(
        "from odoo import fields, models\n\n"
        "class XDemo(models.Model):\n"
        "    _name = 'x.demo'\n"
        "    _description = 'Demo'\n"
        "    name = fields.Char(required=True)\n"
        "    note = fields.Char()\n",
        encoding="utf-8",
        newline="\n",
    )
    res_minor = gate_mod.check_docs(root, "x_demo", dry_run_root=tmp_path / "dry_m")
    assert any(v["rule_id"] == "DOCS-005" and v["severity"] == "ERROR" for v in res_minor["violations"])


def test_ac17_pre_first_release_version_and_no_fragment(tmp_path: Path) -> None:
    """AADR-08:AC-17: Pre-first-release enforces <series>.1.0.0 without needing newsfragments."""
    render_mod = _load_docs_mod("render")
    gate_mod = _load_docs_mod("gate")

    root = tmp_path / "repo"
    (root / "harness").mkdir(parents=True)
    (root / "harness" / "config.yaml").write_text("git:\n  default_branch: main\n", encoding="utf-8", newline="\n")
    addon = _write_minimal_addon(root / "02_modules" / "custom" / "x_init", name="x_init", version="19.0.1.0.0")
    render_mod.render_readme(addon, root, series="19.0")
    res_ok = gate_mod.check_docs(root, "x_init", dry_run_root=tmp_path / "d1")
    assert res_ok["passed"] is True

    _write_minimal_addon(root / "02_modules" / "custom" / "x_init", name="x_init", version="19.0.2.0.0")
    render_mod.render_readme(addon, root, series="19.0")
    res_bad = gate_mod.check_docs(root, "x_init", dry_run_root=tmp_path / "d2")
    assert any(v["rule_id"] == "DOCS-003" and v["severity"] == "ERROR" for v in res_bad["violations"])


def test_ac18_module_initiate_grace_and_cli(tmp_path: Path) -> None:
    """AADR-08:AC-18: Git main_commit_count grace downgrades to WARN until main commit or EndOfTask."""
    import subprocess

    gate_mod = _load_docs_mod("gate")
    cli_mod = _load_docs_mod("cli")
    render_mod = _load_docs_mod("render")

    root = tmp_path / "gitrepo"
    root.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=root, check=True)
    (root / "harness").mkdir()
    (root / "harness" / "config.yaml").write_text("git:\n  default_branch: main\n", encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "checkout", "-b", "feat/x_new"], cwd=root, check=True, capture_output=True)

    addon = _write_minimal_addon(root / "02_modules" / "apps" / "x_new", name="x_new", version="19.0.1.0.0")
    (addon / "readme" / "USAGE.md").unlink()
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "wip ac01"], cwd=root, check=True, capture_output=True)

    # Feature branch commit count > 0, main_commit_count == 0 -> initiate-bypass WARN, exit 0
    fast_res = gate_mod.run_verify_fast({"repo_root": str(root), "target_unit": "x_new", "edited_path": "models/x_demo.py"})
    assert fast_res["status"] == "PASS"
    assert any(v["rule_id"] == "DOCS-001" and v["severity"] == "WARN" for v in fast_res["violations"])

    # EndOfTask enforces missing readme/USAGE.md as ERROR before HITL-4/5
    eot_res = gate_mod.run_end_of_task({"repo_root": str(root), "target_unit": "x_new", "task_id": "T-NEW"})
    assert eot_res["status"] == "FAIL"
    assert any(v["rule_id"] == "DOCS-001" and v["severity"] == "ERROR" for v in eot_res["violations"])

    # Now restore USAGE + README and merge to main -> main_commit_count >= 1 enforces strict ERROR
    (addon / "readme" / "USAGE.md").write_text("Use.\n", encoding="utf-8", newline="\n")
    render_mod.render_readme(addon, root, series="19.0")
    subprocess.run(["git", "checkout", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "merge", "--no-ff", "feat/x_new", "-m", "land x_new"], cwd=root, check=True, capture_output=True)
    (addon / "README.rst").write_text("tampered\n", encoding="utf-8", newline="\n")
    res_main = gate_mod.check_docs(root, "x_new", dry_run_root=tmp_path / "d_main")
    assert res_main["passed"] is False
    assert any(v["rule_id"] == "DOCS-002" and v["severity"] == "ERROR" for v in res_main["violations"])

    # CLI check returns 1 on error and 0 on facts
    assert cli_mod.main(["facts", "x_new", "--repo-root", str(root)]) == 0
    assert cli_mod.main(["check", "x_new", "--repo-root", str(root), "--json"]) == 1


def _setup_real_release_repo(root: Path, *, models_py: str | None = None, acl_csv: str | None = None) -> Path:
    import shutil
    import subprocess

    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=root, check=True)
    (root / "harness" / "core" / "schemas").mkdir(parents=True)
    for fname in ("registry.json", "module_releases.v1.json", "plugin.v1.json"):
        shutil.copy2(REPO_ROOT / "harness" / "core" / "schemas" / fname, root / "harness" / "core" / "schemas" / fname)
    for fname in (
        "decisions.v1.json", "dep_manifest.v1.json", "static_gate.v1.json",
        "aadr_pipeline_contracts.v1.json", "proof_state.v1.json", "review_decision.v1.json",
        "deploy_receipt.v1.json", "ac_contract.v1.json", "approval_lock.v1.json", "qa_review.v1.json",
    ):
        shutil.copy2(REPO_ROOT / "harness" / "core" / "schemas" / fname, root / "harness" / "core" / "schemas" / fname)
    (root / "harness" / "config.yaml").write_text(
        "git:\n  default_branch: main\n"
        "enabled_plugins:\n  - \"odoo-stack\"\n"
        "plugins:\n  odoo_stack:\n    docs:\n      org_name: apps_lab\n      repo_name: apps_lab\n",
        encoding="utf-8",
        newline="\n",
    )
    (root / "docs" / "06_project").mkdir(parents=True, exist_ok=True)
    default_models = (
        "from odoo import fields, models\n\n"
        "class XRel(models.Model):\n"
        "    _name = 'x.rel'\n"
        "    _description = 'Demo'\n"
        "    name = fields.Char(required=True)\n"
    )
    addon = _write_minimal_addon(
        root / "02_modules" / "apps" / "x_rel",
        name="x_rel",
        version="19.0.1.0.0",
        models_py=models_py or default_models,
        acl_csv=acl_csv,
    )
    render_mod = _load_docs_mod("render")
    render_mod.render_readme(addon, root, series="19.0")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "chore: seed main"], cwd=root, check=True, capture_output=True)
    return addon


def test_ac10_docs_006_migration_gate_and_dry_run(tmp_path: Path) -> None:
    """AADR-08:AC-10: Breaking field deletion without migrations/<v>/ -> DOCS-006 ERROR & zero mutation."""
    rel_mod = _load_docs_mod("release")
    gate_mod = _load_docs_mod("gate")
    facts_mod = _load_docs_mod("facts")
    render_mod = _load_docs_mod("render")

    root = tmp_path / "repo_ac10"
    addon = _setup_real_release_repo(
        root,
        models_py=(
            "from odoo import fields, models\n"
            "class XRel(models.Model):\n"
            "    _name = 'x.rel'\n"
            "    name = fields.Char(required=True)\n"
            "    old_code = fields.Char()\n"
        ),
    )
    # Initial release 19.0.1.0.0
    r1 = rel_mod.release_module(root, "x_rel", by="alice", date_str="2026-12-20")
    assert r1["status"] == "PASS" and r1["version"] == "19.0.1.0.0"

    # Now delete old_code without migration script -> DOCS-006 ERROR & no mutation on dry-run
    (addon / "models" / "x_demo.py").write_text(
        "from odoo import fields, models\nclass XRel(models.Model):\n    _name = 'x.rel'\n    name = fields.Char(required=True)\n",
        encoding="utf-8",
        newline="\n",
    )
    nf = addon / "readme" / "newsfragments"
    nf.mkdir(parents=True, exist_ok=True)
    (nf / "T2.breaking.md").write_text("Drop old_code column.\n", encoding="utf-8", newline="\n")
    render_mod.render_readme(addon, root, series="19.0")
    before_manifest = (addon / "__manifest__.py").read_text(encoding="utf-8")

    dry_res = rel_mod.release_module(root, "x_rel", by="alice", date_str="2026-12-21", dry_run=True, deployed_baseline="x_rel-19.0.1.0.0")
    assert dry_res["status"] == "FAIL"
    assert any(v["rule_id"] == "DOCS-006" and v["severity"] == "ERROR" for v in dry_res["violations"])
    assert (addon / "__manifest__.py").read_text(encoding="utf-8") == before_manifest

    chk_res = gate_mod.check_docs(root, "x_rel", deployed_baseline="x_rel-19.0.1.0.0")
    assert any(v["rule_id"] == "DOCS-006" and v["severity"] == "ERROR" for v in chk_res["violations"])

    # Add valid migration + pre_upgrade_seed -> passes DOCS-006 dry-run cleanly
    mig = addon / "migrations" / "19.0.2.0.0"
    mig.mkdir(parents=True)
    (mig / "pre-migrate.py").write_text("def migrate(cr, version):\n    pass\n", encoding="utf-8", newline="\n")
    seed_dir = addon / "tests" / "ac"
    seed_dir.mkdir(parents=True)
    (seed_dir / "pre_upgrade_seed.json").write_text('{"records": []}\n', encoding="utf-8", newline="\n")
    dry_ok = rel_mod.release_module(root, "x_rel", by="alice", date_str="2026-12-21", dry_run=True, deployed_baseline="x_rel-19.0.1.0.0")
    assert dry_ok["status"] == "DRY_RUN", dry_ok
    assert validate_artifact(load_schema_registry(REPO_ROOT)["facts"], facts_mod.extract_facts(addon, target_unit="x_rel", series="19.0")) == []


def test_ac11_ac12_ac15_ac16_atomic_release_rollback_and_docs008(tmp_path: Path) -> None:
    """AADR-08:AC-11/12/15/16: Atomic release, R/M lineage, rollback, ledger tamper, & tag verification."""
    import subprocess

    rel_mod = _load_docs_mod("release")
    chk_mod = _load_docs_mod("check_release")
    reg = load_schema_registry(REPO_ROOT)

    root = tmp_path / "repo_rel"
    addon = _setup_real_release_repo(root)
    r1 = rel_mod.release_module(root, "x_rel", by="phancaoquy", date_str="2026-12-19")
    assert r1["status"] == "PASS"

    # Minor change on worktree/branch
    (addon / "models" / "x_demo.py").write_text(
        "from odoo import fields, models\n"
        "class XRel(models.Model):\n"
        "    _name = 'x.rel'\n"
        "    _description = 'Demo'\n"
        "    name = fields.Char(required=True)\n"
        "    status_note = fields.Char()\n",
        encoding="utf-8",
        newline="\n",
    )
    nf = addon / "readme" / "newsfragments"
    nf.mkdir(parents=True, exist_ok=True)
    (nf / "T12.feature.md").write_text("Add status_note field.\n", encoding="utf-8", newline="\n")
    _load_docs_mod("render").render_readme(addon, root, series="19.0")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "feat: add status_note"], cwd=root, check=True, capture_output=True)
    m_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True).stdout.strip()

    # AC-15: Simulated mid-flight failure after creating R + tag rolls cleanly back to M
    with pytest.raises(RuntimeError, match="simulated_midflight"):
        rel_mod.release_module(
            root, "x_rel", by="phancaoquy", date_str="2026-12-20",
            merged_main_sha=m_sha, approved_worktree_sha=m_sha, fail_after_stage="tag",
        )
    assert subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True).stdout.strip() == m_sha
    assert subprocess.run(["git", "status", "--porcelain"], cwd=root, check=True, capture_output=True, text=True).stdout.strip() == ""
    assert not (root / "docs" / "06_project" / "modules" / "x_rel" / "releases" / "19.0.1.1.0.facts.json").exists()
    tags_after_rb = subprocess.run(["git", "tag"], cwd=root, check=True, capture_output=True, text=True).stdout.splitlines()
    assert "x_rel-19.0.1.1.0" not in tags_after_rb

    # AC-11: Real release commit R + tag + ledger + snapshot + index
    r2 = rel_mod.release_module(
        root, "x_rel", by="phancaoquy", date_str="2026-12-20",
        merged_main_sha=m_sha, approved_worktree_sha=m_sha,
    )
    assert r2["status"] == "PASS" and r2["version"] == "19.0.1.1.0"
    r_sha = r2["release_commit_sha"]
    assert subprocess.run(["git", "rev-parse", f"{r_sha}^1"], cwd=root, check=True, capture_output=True, text=True).stdout.strip() == m_sha
    assert not list(nf.glob("*.md"))
    history_txt = (addon / "readme" / "HISTORY.md").read_text(encoding="utf-8")
    assert "## 19.0.1.1.0 (2026-12-20)" in history_txt and "Technical delta" in history_txt
    assert (root / "docs" / "06_project" / "modules" / "index.json").is_file()

    ledger_lines = (root / "docs" / "06_project" / "module_releases.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(ledger_lines) == 2
    latest_entry = json.loads(ledger_lines[-1])
    assert validate_artifact(reg["module_releases"], latest_entry) == []
    assert "release_commit_sha" not in latest_entry
    assert chk_mod.validate_releases(root) == []

    # AC-12: 1-byte tamper on ledger -> DOCS-008 ERROR
    orig_ledger = (root / "docs" / "06_project" / "module_releases.jsonl").read_text(encoding="utf-8")
    tampered = orig_ledger.replace("T-MANUAL", "X-MANUAL", 1) if "T-MANUAL" in orig_ledger else orig_ledger.replace("phancaoquy", "phancaoqux", 1)
    (root / "docs" / "06_project" / "module_releases.jsonl").write_text(tampered, encoding="utf-8", newline="\n")
    assert chk_mod.validate_releases(root)
    (root / "docs" / "06_project" / "module_releases.jsonl").write_text(orig_ledger, encoding="utf-8", newline="\n")

    # AC-16: Orphan tag & deleted tag -> DOCS-008 ERROR
    subprocess.run(["git", "tag", "-a", "x_rel-19.0.9.9.9", "-m", "orphan"], cwd=root, check=True)
    assert any("orphan" in e.lower() for e in chk_mod.validate_releases(root))
    subprocess.run(["git", "tag", "-d", "x_rel-19.0.9.9.9"], cwd=root, check=True)
    subprocess.run(["git", "tag", "-d", "x_rel-19.0.1.1.0"], cwd=root, check=True)
    assert any("missing" in e.lower() for e in chk_mod.validate_releases(root))


def test_aadr06_ac02_review_render_and_validate(tmp_path: Path) -> None:
    """AADR-06:AC-02: ReviewRender surfaces docs diff + security_changed; ReviewValidate requires ack."""
    rel_mod = _load_docs_mod("release")
    rev_mod = _load_docs_mod("review_hooks")

    root = tmp_path / "repo_rev"
    addon = _setup_real_release_repo(root)
    assert rel_mod.release_module(root, "x_rel", by="alice", date_str="2026-12-19")["status"] == "PASS"

    # Change ACL -> security_changed=True
    (addon / "security").mkdir(exist_ok=True)
    (addon / "security" / "ir.model.access.csv").write_text(
        "id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink\n"
        "access_x_rel,access_x_rel,model_x_rel,base.group_user,1,1,1,0\n",
        encoding="utf-8",
        newline="\n",
    )
    rendered = rev_mod.run_review_render({"repo_root": str(root), "target_unit": "x_rel"})
    assert rendered["security_changed"] is True
    assert "security" in rendered["markdown"].lower()

    v_fail = rev_mod.run_review_validate({
        "repo_root": str(root), "target_unit": "x_rel",
        "review_decision": {"decision": "APPROVED", "release_approved": True, "approved_target_version": rendered["next_version"], "security_changed_acknowledged": False},
    })
    assert v_fail["status"] == "FAIL"

    v_ok = rev_mod.run_review_validate({
        "repo_root": str(root), "target_unit": "x_rel",
        "review_decision": {"decision": "APPROVED", "release_approved": True, "approved_target_version": rendered["next_version"], "security_changed_acknowledged": True},
    })
    assert v_ok["status"] == "PASS"

    # Live check_project_state dispatches ReleaseValidate cleanly via Handler
    from harness.checks.state_check import check_project_state

    docs_viols = [v for v in check_project_state(REPO_ROOT) if v.rule_id == "DOCS-008"]
    assert docs_viols == []


def test_history_md_prettier_compliance_initial_and_multi_release(tmp_path: Path) -> None:
    """Negative + positive proof: generated HISTORY.md passes repo Prettier config."""
    import subprocess

    bin_name = "prettier.cmd" if sys.platform.startswith("win") else "prettier"
    prettier_exe = REPO_ROOT / "node_modules" / ".bin" / bin_name
    cfg_path = REPO_ROOT / "prettier.config.cjs"
    assert prettier_exe.is_file() and cfg_path.is_file()

    def _prettier_check(target: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(prettier_exe), "--config", str(cfg_path), "--check", str(target)],
            cwd=str(REPO_ROOT),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    # Negative proof: legacy format (missing blank line + double trailing LF) fails Prettier.
    legacy = tmp_path / "legacy_HISTORY.md"
    legacy.write_text(
        "## 19.0.1.0.0 (2026-12-23)\n\n"
        "**Technical delta** (generated)\n"
        "- Initial release of `x_rel`\n\n",
        encoding="utf-8",
        newline="\n",
    )
    assert _prettier_check(legacy).returncode != 0

    rel_mod = _load_docs_mod("release")
    gate_mod = _load_docs_mod("gate")
    root = tmp_path / "repo_prettier"
    addon = _setup_real_release_repo(root)

    # Positive proof 1: pure-Python initial release without local node_modules.
    r1 = rel_mod.release_module(root, "x_rel", by="phancaoquy", date_str="2026-12-23")
    assert r1["status"] == "PASS"
    history_path = addon / "readme" / "HISTORY.md"
    hist_v1 = history_path.read_text(encoding="utf-8")
    assert not hist_v1.endswith("\n\n")
    assert _prettier_check(history_path).returncode == 0
    assert gate_mod.check_docs(root, "x_rel")["passed"] is True

    # Positive proof 2: multi-entry release remains Prettier-clean and DOCS-002 compliant.
    (addon / "models" / "x_demo.py").write_text(
        "from odoo import fields, models\n"
        "class XRel(models.Model):\n"
        "    _name = 'x.rel'\n"
        "    _description = 'Demo'\n"
        "    name = fields.Char(required=True)\n"
        "    note = fields.Char()\n",
        encoding="utf-8",
        newline="\n",
    )
    nf = addon / "readme" / "newsfragments"
    nf.mkdir(parents=True, exist_ok=True)
    (nf / "T99.feature.md").write_text("Add note field.\n", encoding="utf-8", newline="\n")
    _load_docs_mod("render").render_readme(addon, root, series="19.0")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "feat: add note"], cwd=root, check=True, capture_output=True)
    r2 = rel_mod.release_module(root, "x_rel", by="phancaoquy", date_str="2026-12-24")
    assert r2["status"] == "PASS" and r2["version"] == "19.0.1.1.0"
    assert _prettier_check(history_path).returncode == 0
    assert gate_mod.check_docs(root, "x_rel")["passed"] is True

    # Positive proof 3: > 88-char bullet line wrapped by repo Prettier when node_modules exists.
    long_text = (
        "Add extended counterpart reconciliation reporting summary with automatic "
        "multi-company ledger verification across posted journal entries."
    )
    long_history = tmp_path / "wrapped_HISTORY.md"
    rel_mod._prepend_history(
        long_history,
        rel_mod._build_history_entry(
            "19.0.1.2.0",
            "2026-12-25",
            {"fragments": [{"category": "feature", "text": long_text}], "delta_lines": []},
        ),
        repo_root=REPO_ROOT,
    )
    assert _prettier_check(long_history).returncode == 0
