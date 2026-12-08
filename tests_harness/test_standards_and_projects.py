"""Tests for version detection, standards sync, and multi-project management."""

from __future__ import annotations

import shutil
from pathlib import Path

import yaml

from harness.checks.odoo19_structural import check_single_addon
from harness.cli import build_parser
from harness.installer import InstallOptions, install_or_update
from harness.projects import (
    ProjectEntry,
    list_projects,
    register_project,
    sync_projects,
    unregister_project,
)
from harness.standards import (
    SyncOptions,
    detect_project_odoo_version,
    list_available_versions,
    probe_base_capabilities,
    sync_standards,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_fake_addon(root: Path, *, ver: str = "19.0") -> Path:
    addon = root / "02_modules" / "custom" / "demo_rules"
    for sub in (
        "models",
        "security",
        "views",
        "tests",
        "static/src/components",
        "static/tests",
    ):
        (addon / sub).mkdir(parents=True, exist_ok=True)
    (addon / "__init__.py").write_text("from . import models\n", encoding="utf-8")
    (addon / "__manifest__.py").write_text(
        "{\n"
        '    "name": "Demo Rules",\n'
        f'    "version": "{ver}.1.0.0",\n'
        '    "author": "Test",\n'
        '    "license": "LGPL-3",\n'
        '    "depends": ["base"],\n'
        '    "data": ["security/ir.model.access.csv", "views/demo_views.xml"],\n'
        '    "assets": {\n'
        '        "web.assets_qunit": ["demo_rules/static/tests/demo.test.js"],\n'
        "    },\n"
        "}\n",
        encoding="utf-8",
    )
    (addon / "README.rst").write_text("Demo\n====\n", encoding="utf-8")
    (addon / "security" / "ir.model.access.csv").write_text(
        "id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink\n"
        "access_demo_user,demo user,model_demo_rules,base.group_user,1,1,1,0\n",
        encoding="utf-8",
    )
    (addon / "models" / "__init__.py").write_text(
        "from . import demo\n", encoding="utf-8"
    )
    (addon / "models" / "demo.py").write_text(
        "from odoo import api, fields, models\n\n\n"
        "class DemoRules(models.Model):\n"
        '    _name = "demo.rules"\n'
        '    _description = "Demo Rules"\n\n'
        "    name = fields.Char()\n"
        "    line_ids = fields.One2many('res.partner', 'parent_id')\n\n"
        "    def create(self, vals):\n"
        "        for rec in self:\n"
        '            self.env["res.partner"].search([("id", "=", rec.id)])\n'
        '        vals["line_ids"] = [(0, 0, {"name": "child"})]\n'
        "        return super().create(vals)\n",
        encoding="utf-8",
    )
    (addon / "views" / "demo_views.xml").write_text(
        "<odoo>\n"
        '  <record id="demo_action" model="ir.actions.act_window">\n'
        '    <field name="name">Demo</field>\n'
        '    <field name="res_model">demo.rules</field>\n'
        '    <field name="view_mode">tree,form</field>\n'
        '    <field name="groups_id" eval="[(4, ref(\'base.group_user\'))]" />\n'
        "  </record>\n"
        '  <record id="demo_cron" model="ir.cron">\n'
        '    <field name="name">Demo Cron</field>\n'
        '    <field name="numbercall">-1</field>\n'
        "  </record>\n"
        '  <template id="demo_tpl">\n'
        '    <span t-esc="doc.name" />\n'
        "  </template>\n"
        "</odoo>\n",
        encoding="utf-8",
    )
    (addon / "static" / "src" / "components" / "demo_panel.xml").write_text(
        '<templates><t t-name="demo_rules.Panel">'
        '<div t-foreach="items" t-as="it"><span t-out="it"/></div>'
        "</t></templates>\n",
        encoding="utf-8",
    )
    (addon / "static" / "src" / "components" / "demo_panel.js").write_text(
        'odoo.define("demo_rules.panel", [], function () {\n  return {};\n});\n',
        encoding="utf-8",
    )
    (addon / "static" / "tests" / "demo.test.js").write_text(
        'QUnit.test("legacy test", function () {});\n',
        encoding="utf-8",
    )
    (addon / "tests" / "__init__.py").write_text(
        "from . import test_demo\n", encoding="utf-8"
    )
    (addon / "tests" / "test_demo.py").write_text(
        "from odoo.tests import TransactionCase\n\n"
        "class TestDemo(TransactionCase):\n"
        "    def test_ok(self):\n"
        "        self.assertTrue(True)\n",
        encoding="utf-8",
    )
    return addon


def test_detect_version_priority_and_live_workspace(tmp_path: Path) -> None:
    """Verify multi-source detection priority and live Odoo 19.0 workspace probing."""
    live = detect_project_odoo_version(REPO_ROOT)
    assert live.version == "19.0"
    assert live.owl_version == "2.8.4"
    assert live.unit_test_framework == "hoot"

    caps = probe_base_capabilities(REPO_ROOT / "01_base" / "community")
    assert caps["xml"]["forbid_cron_numbercall"] is True
    assert caps["xml"]["forbid_xml_groups_id"] is True
    assert caps["python"]["forbid_sql_constraints"] is True
    assert caps["python"]["forbid_route_type_json"] is True
    assert caps["frontend"]["forbid_qunit"] is True

    # Compose beats config.yaml; release.py beats compose
    repo = tmp_path / "prio"
    (repo / "docker").mkdir(parents=True)
    (repo / "harness").mkdir(parents=True)
    (repo / "harness" / "config.yaml").write_text(
        "odoo:\n  version: '16.0'\n", encoding="utf-8"
    )
    assert detect_project_odoo_version(repo).version == "16.0"

    (repo / "docker" / "docker-compose.yml").write_text(
        "services:\n  odoo:\n    image: odoo:17.0\n",
        encoding="utf-8",
    )
    assert detect_project_odoo_version(repo).version == "17.0"

    rel_dir = repo / "01_base" / "community" / "odoo"
    rel_dir.mkdir(parents=True)
    (rel_dir / "release.py").write_text("serie = '18.0'\n", encoding="utf-8")
    det = detect_project_odoo_version(repo)
    assert det.version == "18.0"
    assert det.source == "01_base/release.py"


def test_version_profile_drives_new_deterministic_rules(tmp_path: Path) -> None:
    """New Odoo 19 rules enforce on 19.0 and avoid false positives on 17.0."""
    repo19 = tmp_path / "repo19"
    (repo19 / "harness").mkdir(parents=True)
    (repo19 / "harness" / "config.yaml").write_text(
        "odoo:\n  version: '19.0'\n", encoding="utf-8"
    )
    addon19 = _write_fake_addon(repo19, ver="19.0")
    ids19 = {v.rule_id for v in check_single_addon(addon19, repo_root=repo19)}
    expected_19 = {
        "ODOO19-ASSET-001",
        "ODOO19-XML-008",
        "ODOO19-XML-009",
        "ODOO19-XML-010",
        "ODOO19-XML-011",
        "ODOO19-OWL-001",
        "ODOO19-PY-010",
        "ODOO19-PY-011",
        "ODOO19-PERF-001",
        "CODE-ORG-JS-006",
        "CODE-ORG-JS-007",
    }
    assert expected_19 <= ids19

    # Same anti-patterns evaluated under Odoo 17.0 profile must skip 18/19-only breaks
    repo17 = tmp_path / "repo17"
    (repo17 / "harness").mkdir(parents=True)
    (repo17 / "harness" / "config.yaml").write_text(
        "odoo:\n  version: '17.0'\n", encoding="utf-8"
    )
    addon17 = _write_fake_addon(repo17, ver="17.0")
    ids17 = {v.rule_id for v in check_single_addon(addon17, repo_root=repo17)}
    for skipped_in_17 in (
        "ODOO19-ASSET-001",
        "ODOO19-XML-008",
        "ODOO19-XML-009",
        "ODOO19-XML-010",
        "CODE-ORG-JS-007",
    ):
        assert skipped_in_17 not in ids17
    assert {
        "ODOO19-XML-011",
        "ODOO19-OWL-001",
        "ODOO19-PY-010",
        "ODOO19-PY-011",
    } <= ids17


def test_sync_standards_additive_and_apply(tmp_path: Path) -> None:
    """sync_standards crawls mocked docs additively and updates drifted config."""
    ws = tmp_path / "ws"
    shutil.copytree(
        REPO_ROOT / "harness" / "standards" / "versions",
        ws / "harness" / "standards" / "versions",
    )
    (ws / "harness" / "config.yaml").write_text(
        "odoo:\n  version: '18.0'\n", encoding="utf-8"
    )
    (ws / ".pylintrc-mandatory").write_text(
        "[ODOOLINT]\nvalid-odoo-versions=18.0\n", encoding="utf-8"
    )
    rel_dir = ws / "01_base" / "community" / "odoo"
    rel_dir.mkdir(parents=True)
    (rel_dir / "release.py").write_text("serie = '19.0'\n", encoding="utf-8")

    def fake_fetch(url: str, _timeout: int) -> str:
        if url.endswith(".rst"):
            return "OCA Technical Standard\n"
        return (
            "<html><body><h1>Odoo Docs</h1>"
            "<p>Use models.Constraint and @odoo/hoot.</p></body></html>"
        )

    rep_21 = sync_standards(
        ws,
        options=SyncOptions(version="21.0", offline=False, crawl=True, apply=False),
        fetcher=fake_fetch,
    )
    assert rep_21.version == "21.0"
    assert rep_21.crawl.fetched >= 10
    assert (
        ws
        / "harness"
        / "standards"
        / "versions"
        / "21.0"
        / "references"
        / "backend_orm.txt"
    ).is_file()
    versions_after = list_available_versions(ws)
    for required in ("16.0", "17.0", "18.0", "19.0", "20.0", "21.0"):
        assert required in versions_after

    rep_apply = sync_standards(
        ws,
        options=SyncOptions(version="auto", offline=True, crawl=False, apply=True),
    )
    assert rep_apply.version == "19.0"
    assert rep_apply.applied is True
    assert 'version: "19.0"' in (ws / "harness" / "config.yaml").read_text(
        encoding="utf-8"
    )
    assert "valid-odoo-versions=19.0" in (ws / ".pylintrc-mandatory").read_text(
        encoding="utf-8"
    )


def test_multi_project_registry_and_version_aware_sync(tmp_path: Path) -> None:
    """Central harness manages multiple consumer repos across Odoo versions."""
    src = tmp_path / "central"
    (src / "harness" / "standards" / "versions").mkdir(parents=True)
    (src / "scripts").mkdir(parents=True)
    (src / "AGENTS.md").write_text(
        "<!-- HARNESS:BEGIN -->\nCore\n<!-- HARNESS:END -->\n", encoding="utf-8"
    )
    (src / "harness" / "config.yaml").write_text(
        "odoo:\n  version: '19.0'\n", encoding="utf-8"
    )
    (src / ".pylintrc-mandatory").write_text(
        "[ODOOLINT]\nvalid-odoo-versions=19.0\n", encoding="utf-8"
    )
    (src / "scripts" / "harness-install-files.txt").write_text(
        "AGENTS.md\nharness/config.yaml\n.pylintrc-mandatory\n",
        encoding="utf-8",
    )

    proj17 = tmp_path / "proj_17"
    (proj17 / "01_base" / "community" / "odoo").mkdir(parents=True)
    (proj17 / "01_base" / "community" / "odoo" / "release.py").write_text(
        "serie = '17.0'\n", encoding="utf-8"
    )

    proj19 = tmp_path / "proj_19"
    (proj19 / "01_base" / "community" / "odoo").mkdir(parents=True)
    (proj19 / "01_base" / "community" / "odoo" / "release.py").write_text(
        "serie = '19.0'\n", encoding="utf-8"
    )

    reg_path = tmp_path / "projects.yaml"
    register_project(
        ProjectEntry(name="erp17", path=str(proj17)), registry_path=reg_path
    )
    register_project(
        ProjectEntry(name="erp19", path=str(proj19)), registry_path=reg_path
    )

    pre = {s.name: s for s in list_projects(src, registry_path=reg_path)}
    assert pre["erp17"].detected_version == "17.0"
    assert pre["erp19"].detected_version == "19.0"
    assert pre["erp17"].in_sync is False

    sync_res = sync_projects(
        src,
        opts=InstallOptions(mode="merge", is_update=True),
        registry_path=reg_path,
    )
    assert all(r.ok for r in sync_res)
    p17_cfg = yaml.safe_load(
        (proj17 / "harness" / "config.yaml").read_text(encoding="utf-8")
    )
    assert p17_cfg["odoo"]["version"] == "17.0"
    assert "valid-odoo-versions=17.0" in (proj17 / ".pylintrc-mandatory").read_text(
        encoding="utf-8"
    )
    p19_cfg = yaml.safe_load(
        (proj19 / "harness" / "config.yaml").read_text(encoding="utf-8")
    )
    assert p19_cfg["odoo"]["version"] == "19.0"

    post = {s.name: s for s in list_projects(src, registry_path=reg_path)}
    assert post["erp17"].in_sync is True
    assert post["erp19"].in_sync is True

    # Direct single-repo install also auto-detects target version cleanly
    rep = install_or_update(
        src, proj17, opts=InstallOptions(mode="merge", is_update=True)
    )
    assert rep.detected_version == "17.0"

    assert unregister_project("erp17", registry_path=reg_path) is True
    assert unregister_project("erp17", registry_path=reg_path) is False


def test_cli_standards_and_project_subcommands(tmp_path: Path) -> None:
    """Verify CLI parser handles detect-version, sync-standards, and project."""
    parser = build_parser()
    assert (
        parser.parse_args(
            ["detect-version", "--target", str(tmp_path), "--json"]
        ).command
        == "detect-version"
    )
    ns_sync = parser.parse_args(
        ["sync-standards", "--version", "19.0", "--offline", "--apply", "--json"]
    )
    assert ns_sync.command == "sync-standards"
    assert ns_sync.apply is True
    ns_reg = parser.parse_args(
        ["project", "register", "demo", str(tmp_path), "--version", "18.0"]
    )
    assert ns_reg.project_action == "register"
    assert ns_reg.version == "18.0"
    assert parser.parse_args(["project", "list", "--json"]).project_action == "list"
    assert parser.parse_args(["project", "sync", "--all", "--dry-run"]).all is True
    assert (
        parser.parse_args(["install", str(tmp_path), "--version", "17.0"]).version
        == "17.0"
    )
