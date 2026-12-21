"""Extended deterministic tests for cross-module refs, security, MC, migrations, PO, spec, and Docker."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from harness.checks.odoo19_structural import check_addons
from harness.checks.spec_check import check_spec_for_addon
from harness.cli import build_parser
from harness.hooks.pre_tool_guard import evaluate_pre_tool
from harness.runner import get_repo_root, run_static_gates
from harness.scaffold import scaffold_module


def _scaffold_demo(tmp_path: Path, name: str = "demo_ext_sample") -> Path:
    return scaffold_module(
        name,
        target_root=tmp_path,
        repo_root=get_repo_root(),
    )


def _rule_ids(addon_dir: Path, repo_root: Path | None = None) -> set[str]:
    return {
        v.rule_id
        for v in check_addons([addon_dir], repo_root=repo_root or addon_dir.parent)
    }


def test_rejects_unknown_manifest_dependency(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    manifest = addon_dir / "__manifest__.py"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace('["base"]', '["nonexistent_odoo_mod"]'),
        encoding="utf-8",
    )
    assert "ODOO19-DEP-001" in _rule_ids(addon_dir)


def test_rejects_missing_inherit_dependency(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    model_file = addon_dir / "models" / "demo_ext_sample.py"
    model_file.write_text(
        "from odoo import models\n\n\n"
        "class MailThreadExt(models.Model):\n"
        '    _inherit = "mail.thread"\n',
        encoding="utf-8",
    )
    # mail.thread requires 'mail' in depends, not just 'base'
    assert "ODOO19-DEP-002" in _rule_ids(addon_dir)


def test_rejects_external_python_dep_missing_from_docker_requirements(tmp_path: Path) -> None:
    (tmp_path / "docker").mkdir()
    (tmp_path / "docker" / "requirements.txt").write_text("requests==2.32.3\n", encoding="utf-8")
    addons_dir = tmp_path / "02_modules" / "custom"
    addons_dir.mkdir(parents=True)
    addon_dir = scaffold_module("ext_dep_mod", tier="custom", repo_root=tmp_path)
    manifest = addon_dir / "__manifest__.py"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            '"application": False,',
            '"external_dependencies": {"python": ["cryptography"]},\n    "application": False,',
        ),
        encoding="utf-8",
    )
    assert "ODOO19-DEP-003" in _rule_ids(addon_dir, repo_root=tmp_path)

    (tmp_path / "docker" / "requirements.txt").write_text("cryptography>=43.0\n", encoding="utf-8")
    assert "ODOO19-DEP-003" not in _rule_ids(addon_dir, repo_root=tmp_path)


def test_cross_module_xml_ref_validation_against_base(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    views_file = addon_dir / "views" / "demo_ext_sample_views.xml"
    # Valid base.view_partner_form ref
    views_file.write_text(
        '<?xml version="1.0" encoding="utf-8" ?>\n'
        "<odoo>\n"
        '  <record id="partner_ext_form" model="ir.ui.view">\n'
        '    <field name="name">res.partner.ext</field>\n'
        '    <field name="model">res.partner</field>\n'
        '    <field name="inherit_id" ref="base.view_partner_form" />\n'
        '    <field name="arch" type="xml"><xpath expr="//sheet" position="inside"><group /></xpath></field>\n'
        "  </record>\n"
        "</odoo>\n",
        encoding="utf-8",
    )
    rules = _rule_ids(addon_dir)
    assert "ODOO19-XML-006" not in rules
    assert "ODOO19-XML-007" not in rules

    # Nonexistent XML ID in base
    views_file.write_text(
        views_file.read_text(encoding="utf-8").replace(
            "base.view_partner_form", "base.view_partner_does_not_exist_999"
        ),
        encoding="utf-8",
    )
    assert "ODOO19-XML-007" in _rule_ids(addon_dir)

    # Cross-module XML ID referencing undeclared dependency 'mail'
    views_file.write_text(
        views_file.read_text(encoding="utf-8").replace(
            "base.view_partner_does_not_exist_999", "mail.mail_message_view_form"
        ),
        encoding="utf-8",
    )
    assert "ODOO19-XML-006" in _rule_ids(addon_dir)


def test_rejects_transient_model_missing_acl_and_groupless_acl(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    wiz_dir = addon_dir / "wizard"
    wiz_dir.mkdir()
    (wiz_dir / "__init__.py").write_text("from . import demo_wizard\n", encoding="utf-8")
    (wiz_dir / "demo_wizard.py").write_text(
        "from odoo import fields, models\n\n\n"
        "class DemoWizard(models.TransientModel):\n"
        '    _name = "demo.ext.wizard"\n'
        '    _description = "Demo Wizard"\n'
        "    note = fields.Char()\n",
        encoding="utf-8",
    )
    assert "ODOO19-SEC-001" in _rule_ids(addon_dir)

    acl = addon_dir / "security" / "ir.model.access.csv"
    acl.write_text(
        acl.read_text(encoding="utf-8")
        + "access_demo_wizard,demo.ext.wizard,model_demo_ext_wizard,,1,1,1,0\n",
        encoding="utf-8",
    )
    rules = _rule_ids(addon_dir)
    assert "ODOO19-SEC-001" not in rules
    assert "ODOO19-SEC-005" in rules


def test_route_security_and_jsonrpc_checks(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    ctrl_dir = addon_dir / "controllers"
    ctrl_dir.mkdir()
    (ctrl_dir / "__init__.py").write_text("from . import main\n", encoding="utf-8")
    ctrl_file = ctrl_dir / "main.py"
    ctrl_file.write_text(
        "from odoo import http\n\n\n"
        "class DemoCtrl(http.Controller):\n"
        '    @http.route("/demo/ping", type="json", auth="public", csrf=False)\n'
        "    def ping(self):\n"
        '        return {"ok": True}\n',
        encoding="utf-8",
    )
    rules = _rule_ids(addon_dir)
    assert "ODOO19-PY-008" in rules
    assert "ODOO19-SEC-004" in rules

    # Legacy '# auth-review:' / '# csrf-review:' tags are rejected.
    ctrl_file.write_text(
        "from odoo import http\n\n\n"
        "class DemoCtrl(http.Controller):\n"
        "    # auth-review: public health ping returns no tenant data\n"
        "    # csrf-review: stateless read-only JSON-RPC probe\n"
        '    @http.route("/demo/ping", type="jsonrpc", auth="public", csrf=False)\n'
        "    def ping(self):\n"
        '        return {"ok": True}\n',
        encoding="utf-8",
    )
    assert "ODOO19-SEC-004" in _rule_ids(addon_dir)

    from harness.core.decisions_store import DecisionInput, append_decision

    d_auth = append_decision(
        addon_dir.parent,
        addon_dir.name,
        DecisionInput(waiver_kind="auth-review", reason="Public health ping", approved_by="reviewer"),
    )
    d_csrf = append_decision(
        addon_dir.parent,
        addon_dir.name,
        DecisionInput(waiver_kind="csrf-review", reason="Stateless JSON-RPC probe", approved_by="reviewer"),
    )
    ctrl_file.write_text(
        "from odoo import http\n\n\n"
        "class DemoCtrl(http.Controller):\n"
        f"    # WAIVER(auth-review): {d_auth['decision_id']}\n"
        f"    # WAIVER(csrf-review): {d_csrf['decision_id']}\n"
        '    @http.route("/demo/ping", type="jsonrpc", auth="public", csrf=False)\n'
        "    def ping(self):\n"
        '        return {"ok": True}\n',
        encoding="utf-8",
    )
    rules_ok = _rule_ids(addon_dir)
    assert "ODOO19-PY-008" not in rules_ok
    assert "ODOO19-SEC-004" not in rules_ok


def test_rejects_deprecated_odoo19_python_apis(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    model_file = addon_dir / "models" / "demo_ext_sample.py"
    base_src = model_file.read_text(encoding="utf-8")
    model_file.write_text(
        "from odoo.osv import expression\n"
        + base_src
        + "\n    def legacy(self):\n"
        '        self.check_access_rights("read")\n'
        '        return self.read_group([], ["name"], ["name"])\n',
        encoding="utf-8",
    )
    rules = _rule_ids(addon_dir)
    assert "ODOO19-PY-006" in rules
    assert "ODOO19-PY-007" in rules
    assert "ODOO19-PY-009" in rules


def test_multi_company_checks_fail_pass_and_exempt(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    model_file = addon_dir / "models" / "demo_ext_sample.py"
    model_file.write_text(
        "from odoo import fields, models\n\n\n"
        "class DemoMc(models.Model):\n"
        '    _name = "demo.ext.sample"\n'
        '    _description = "Demo MC"\n'
        "    name = fields.Char(required=True)\n"
        '    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)\n'
        '    partner_id = fields.Many2one("res.partner")\n',
        encoding="utf-8",
    )
    rules = _rule_ids(addon_dir)
    assert {"ODOO19-MC-001", "ODOO19-MC-002", "ODOO19-MC-003"}.issubset(rules)

    # Fix all 3 MC requirements
    model_file.write_text(
        "from odoo import fields, models\n\n\n"
        "class DemoMc(models.Model):\n"
        '    _name = "demo.ext.sample"\n'
        '    _description = "Demo MC"\n'
        "    _check_company_auto = True\n"
        "    name = fields.Char(required=True)\n"
        '    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)\n'
        '    partner_id = fields.Many2one("res.partner", check_company=True)\n',
        encoding="utf-8",
    )
    sec_xml = addon_dir / "security" / "demo_ext_sample_security.xml"
    sec_xml.write_text(
        '<?xml version="1.0" encoding="utf-8" ?>\n'
        "<odoo>\n"
        '  <record id="rule_demo_ext_sample_company" model="ir.rule">\n'
        '    <field name="name">Demo MC rule</field>\n'
        '    <field name="model_id" ref="model_demo_ext_sample" />\n'
        "    <field name=\"domain_force\">[('company_id', 'in', company_ids)]</field>\n"
        "  </record>\n"
        "</odoo>\n",
        encoding="utf-8",
    )
    manifest = addon_dir / "__manifest__.py"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            '"security/ir.model.access.csv",',
            '"security/demo_ext_sample_security.xml",\n        "security/ir.model.access.csv",',
        ),
        encoding="utf-8",
    )
    rules_fixed = _rule_ids(addon_dir)
    assert not ({"ODOO19-MC-001", "ODOO19-MC-002", "ODOO19-MC-003"} & rules_fixed)


def test_migrations_manifest_order_and_app_icon_checks(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)

    # Bad migration version & missing migrate()
    bad_mig = addon_dir / "migrations" / "18.0.1.0.0"
    bad_mig.mkdir(parents=True)
    good_mig = addon_dir / "migrations" / "19.0.1.0.1"
    good_mig.mkdir(parents=True)
    (good_mig / "post-migrate.py").write_text("def wrong_name(): pass\n", encoding="utf-8")
    assert "ODOO19-MIG-001" in _rule_ids(addon_dir)

    # Application=True without icon
    manifest = addon_dir / "__manifest__.py"
    manifest.write_text(
        manifest.read_text(encoding="utf-8")
        .replace('"application": False,', '"application": True,')
        .replace(
            '"security/ir.model.access.csv",\n        "views/demo_ext_sample_views.xml",',
            '"views/demo_ext_sample_views.xml",\n        "security/ir.model.access.csv",',
        ),
        encoding="utf-8",
    )
    rules = _rule_ids(addon_dir)
    assert "OCA-STRUCT-004" in rules
    assert "OCA-MANIFEST-003" in rules


def test_oca_checks_po_integration(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    i18n_dir = addon_dir / "i18n"
    i18n_dir.mkdir()
    po_file = i18n_dir / "fr.po"
    po_file.write_text(
        'msgid ""\n'
        'msgstr ""\n'
        '"Content-Type: text/plain; charset=UTF-8\\n"\n\n'
        'msgid "Hello %s"\n'
        'msgstr "Bonjour"\n',
        encoding="utf-8",
    )
    results = run_static_gates([addon_dir], fix=False, repo_root=get_repo_root())
    by_name = {r.name: r for r in results}
    assert not by_name["oca-checks-po"].skipped
    assert not by_name["oca-checks-po"].passed


def test_spec_schema_and_ac_traceability(tmp_path: Path) -> None:
    (tmp_path / "specs").mkdir()
    addons_root = tmp_path / "02_modules" / "apps"
    addons_root.mkdir(parents=True)
    addon_dir = scaffold_module("spec_demo", tier="apps", repo_root=tmp_path)

    spec_file = tmp_path / "specs" / "spec_demo.md"
    spec_file.write_text(
        "# Spec Demo\n\n"
        "## Problem Statement\nNeeded.\n\n"
        "## Module Scope\nApps.\n\n"
        "## Security & Multi-Company\nUsers only.\n\n"
        "## Acceptance Criteria\n"
        "- [ ] **AC-01**: Record creation works.\n"
        "- [ ] **AC-02**: Unauthorized user is rejected.\n",
        encoding="utf-8",
    )
    viols = check_spec_for_addon("spec_demo", addon_dir, repo_root=tmp_path)
    assert any(v.rule_id == "SPEC-TRACE-001" and "AC-01" in v.message for v in viols)
    assert any(v.rule_id == "SPEC-TRACE-001" and "AC-02" in v.message for v in viols)

    test_file = addon_dir / "tests" / "test_spec_demo.py"
    test_file.write_text(
        test_file.read_text(encoding="utf-8") + "\n        # Verifies AC-01 and AC-02\n",
        encoding="utf-8",
    )
    assert check_spec_for_addon("spec_demo", addon_dir, repo_root=tmp_path) == []


def test_pre_tool_guard_blocks_clean_and_01_base_shell_mutation() -> None:
    res_clean = evaluate_pre_tool(
        {"toolCall": {"name": "run_command", "args": {"CommandLine": "git clean -fd"}}}
    )
    assert res_clean["decision"] == "deny"

    res_rm = evaluate_pre_tool(
        {"toolCall": {"name": "run_command", "args": {"CommandLine": "rm -rf 01_base/addons"}}}
    )
    assert res_rm["decision"] == "deny"

    res_branch = evaluate_pre_tool(
        {"toolCall": {"name": "run_command", "args": {"CommandLine": "git branch -D feature"}}}
    )
    assert res_branch["decision"] == "deny"


def test_docker_compose_prod_and_test_configs_valid() -> None:
    root = get_repo_root()
    test_proc = subprocess.run(
        ["docker", "compose", "-f", "docker/docker-compose.yml", "--profile", "test", "config", "--quiet"],
        cwd=str(root),
        capture_output=True,
        text=True,
    )
    assert test_proc.returncode == 0, test_proc.stderr

    env = os.environ.copy()
    env.setdefault("POSTGRES_DB", "odoo_prod")
    env.setdefault("POSTGRES_USER", "odoo")
    env.setdefault("POSTGRES_PASSWORD", "odoo")
    prod_proc = subprocess.run(
        ["docker", "compose", "-f", "docker/docker-compose.prod.yml", "config", "--quiet"],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
    )
    assert prod_proc.returncode == 0, prod_proc.stderr


def test_cli_new_subcommands_parse() -> None:
    parser = build_parser()
    assert parser.parse_args(["build-index"]).command == "build-index"
    assert parser.parse_args(["check-spec", "demo"]).module_name == "demo"
    assert parser.parse_args(["verify", "--all"]).all is True
