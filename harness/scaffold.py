"""Version-generic OCA module scaffolding for greenfield addons."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from harness.standards import get_effective_odoo_version, load_standards_profile

MODULE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
VALID_TIERS = {"apps", "custom"}


def _to_class_name(module_name: str) -> str:
    """Convert snake_case module name into CamelCase Python class name."""
    return "".join(part.capitalize() for part in module_name.split("_") if part)


def _to_title(module_name: str) -> str:
    """Convert snake_case module name into a human-readable title."""
    return " ".join(part.capitalize() for part in module_name.split("_") if part)


def _scaffold_owl_layers(
    module_dir: Path,
    *,
    name: str,
    class_name: str,
    forbid_qunit: bool = True,
) -> None:
    """Create Pure Core domain/ + thin OWL component/ + JS test skeleton."""
    (module_dir / "domain").mkdir(parents=True, exist_ok=True)
    (module_dir / "static" / "src" / "domain").mkdir(parents=True, exist_ok=True)
    (module_dir / "static" / "src" / "components").mkdir(parents=True, exist_ok=True)
    (module_dir / "static" / "tests").mkdir(parents=True, exist_ok=True)

    (module_dir / "domain" / "__init__.py").write_text(
        "from . import rules\n",
        encoding="utf-8",
        newline="\n",
    )
    (module_dir / "domain" / "rules.py").write_text(
        '"""Pure Python domain helpers (no Odoo ORM imports)."""\n\n\n'
        "def normalize_record_title(raw_name: str) -> str:\n"
        '    """Normalize whitespace in a display title deterministically."""\n'
        '    return " ".join(raw_name.split())\n',
        encoding="utf-8",
        newline="\n",
    )

    js_domain = (
        "/**\n"
        " * Pure domain helpers for OWL components (no framework/DOM I/O).\n"
        " *\n"
        " * @param {String} label\n"
        " * @returns {String}\n"
        " */\n"
        "export function formatPanelTitle(label) {\n"
        '  const trimmed = String(label || "").trim();\n'
        '  return trimmed || "Untitled";\n'
        "}\n"
    )
    (module_dir / "static" / "src" / "domain" / f"{name}_logic.js").write_text(
        js_domain,
        encoding="utf-8",
        newline="\n",
    )

    js_component = (
        'import {Component, useState} from "@odoo/owl";\n'
        f'import {{formatPanelTitle}} from "../domain/{name}_logic";\n\n'
        f"export class {class_name}Panel extends Component {{\n"
        f'  static template = "{name}.{class_name}Panel";\n'
        "  static props = {\n"
        "    title: {type: String, optional: true},\n"
        "  };\n\n"
        "  setup() {\n"
        "    this.state = useState({expanded: true});\n"
        "  }\n\n"
        "  get formattedTitle() {\n"
        "    return formatPanelTitle(this.props.title);\n"
        "  }\n"
        "}\n"
    )
    (module_dir / "static" / "src" / "components" / f"{name}_panel.js").write_text(
        js_component,
        encoding="utf-8",
        newline="\n",
    )

    xml_component = (
        '<?xml version="1.0" encoding="UTF-8" ?>\n'
        '<templates xml:space="preserve">\n'
        f'  <t t-name="{name}.{class_name}Panel">\n'
        f'    <div class="o_{name}_panel">\n'
        '      <span t-out="formattedTitle" />\n'
        "    </div>\n"
        "  </t>\n"
        "</templates>\n"
    )
    (module_dir / "static" / "src" / "components" / f"{name}_panel.xml").write_text(
        xml_component,
        encoding="utf-8",
        newline="\n",
    )

    if forbid_qunit:
        js_test = (
            'import {describe, expect, test} from "@odoo/hoot";\n'
            f'import {{formatPanelTitle}} from "../src/domain/{name}_logic";\n\n'
            f'describe("{name} pure domain", () => {{\n'
            '  test("formats panel titles deterministically", () => {\n'
            '    expect(formatPanelTitle("  Demo  ")).toBe("Demo");\n'
            '    expect(formatPanelTitle("")).toBe("Untitled");\n'
            "  });\n"
            "});\n"
        )
    else:
        js_test = (
            f'import {{formatPanelTitle}} from "../src/domain/{name}_logic";\n\n'
            f'QUnit.module("{name} pure domain");\n'
            'QUnit.test("formats panel titles deterministically", (assert) => {\n'
            '  assert.strictEqual(formatPanelTitle("  Demo  "), "Demo");\n'
            '  assert.strictEqual(formatPanelTitle(""), "Untitled");\n'
            "});\n"
        )
    (module_dir / "static" / "tests" / f"{name}_logic.test.js").write_text(
        js_test,
        encoding="utf-8",
        newline="\n",
    )


def _render_model_source(title: str, model_name: str, class_name: str, py_prof: dict[str, Any]) -> str:
    if py_prof.get("forbid_sql_constraints", True):
        constraint_block = (
            "    _name_unique = models.Constraint(\n"
            '        "UNIQUE(name)",\n'
            f'        "A {title} record with this name already exists.",\n'
            "    )\n"
        )
    else:
        constraint_block = (
            "    _sql_constraints = [\n"
            "        (\n"
            '            "name_unique",\n'
            '            "UNIQUE(name)",\n'
            f'            "A {title} record with this name already exists.",\n'
            "        ),\n"
            "    ]\n"
        )
    return (
        "from odoo import fields, models\n\n\n"
        f"class {class_name}(models.Model):\n"
        f'    """{title} record."""\n\n'
        f'    _name = "{model_name}"\n'
        f'    _description = "{title}"\n'
        '    _order = "name, id"\n\n'
        "    name = fields.Char(required=True)\n"
        "    active = fields.Boolean(default=True)\n"
        "    notes = fields.Text()\n\n"
        f"{constraint_block}"
    )


def _render_views_source(
    name: str,
    title: str,
    model_name: str,
    xml_prof: dict[str, Any],
) -> str:
    list_tag = "list" if xml_prof.get("forbid_tree_tag", True) else "tree"
    view_mode = (
        "list,form" if xml_prof.get("forbid_tree_in_view_mode", True) else "tree,form"
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" ?>\n'
        "<odoo>\n"
        f'  <record id="{name}_view_list" model="ir.ui.view">\n'
        f'    <field name="name">{model_name}.{list_tag}</field>\n'
        f'    <field name="model">{model_name}</field>\n'
        '    <field name="arch" type="xml">\n'
        f"      <{list_tag}>\n"
        '        <field name="name" />\n'
        '        <field name="active" optional="hide" />\n'
        f"      </{list_tag}>\n"
        "    </field>\n"
        "  </record>\n\n"
        f'  <record id="{name}_view_form" model="ir.ui.view">\n'
        f'    <field name="name">{model_name}.form</field>\n'
        f'    <field name="model">{model_name}</field>\n'
        '    <field name="arch" type="xml">\n'
        "      <form>\n"
        "        <sheet>\n"
        "          <group>\n"
        '            <field name="name" />\n'
        '            <field name="active" />\n'
        "          </group>\n"
        "          <group>\n"
        '            <field name="notes" />\n'
        "          </group>\n"
        "        </sheet>\n"
        "      </form>\n"
        "    </field>\n"
        "  </record>\n\n"
        f'  <record id="{name}_action" model="ir.actions.act_window">\n'
        f'    <field name="name">{title}</field>\n'
        f'    <field name="res_model">{model_name}</field>\n'
        f'    <field name="view_mode">{view_mode}</field>\n'
        "  </record>\n"
        "</odoo>\n"
    )


def _try_render_oca_readme(base: Path, module_dir: Path, series: str) -> None:
    """Render README.rst via oca-gen-addon-readme when available (LF normalized)."""
    import shutil
    import subprocess
    import sys

    from harness.config import load_harness_config

    py_dir = Path(sys.executable).resolve().parent
    exe = next((str(p) for p in (py_dir / "oca-gen-addon-readme.exe", py_dir / "oca-gen-addon-readme") if p.is_file()), None) or shutil.which("oca-gen-addon-readme")
    if not exe:
        return
    cfg = load_harness_config(base)
    docs_cfg = ((cfg.get("plugins") or {}).get("odoo_stack") or {}).get("docs") or {}
    org = str(docs_cfg.get("org_name") or "apps_lab")
    repo = str(docs_cfg.get("repo_name") or "apps_lab")
    proc = subprocess.run(
        [exe, "--org-name", org, "--repo-name", repo, "--branch", str(series), "--no-gen-html", "--addon-dir", str(module_dir)],
        cwd=str(base),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    rst = module_dir / "README.rst"
    if proc.returncode == 0 and rst.is_file():
        rst.write_text(rst.read_text(encoding="utf-8").replace("\r\n", "\n"), encoding="utf-8", newline="\n")


def scaffold_module(
    name: str,
    *,
    tier: str = "custom",
    summary: str = "",
    author: str = "Apps Lab",
    license_name: str = "LGPL-3",
    depends: Iterable[str] = ("base",),
    target_root: Path | None = None,
    repo_root: Path | None = None,
    register_state: bool = False,
    with_owl: bool = False,
) -> Path:
    """Create a complete version-appropriate OCA compliant Odoo module skeleton."""
    if not MODULE_NAME_RE.match(name):
        raise ValueError(
            f"Invalid module name {name!r}: must match ^[a-z][a-z0-9_]*$."
        )
    if tier not in VALID_TIERS:
        raise ValueError(f"Invalid tier {tier!r}: expected one of {sorted(VALID_TIERS)}.")

    base = repo_root or Path.cwd()
    modules_dir = target_root if target_root is not None else (base / "02_modules" / tier)
    module_dir = modules_dir / name
    if module_dir.exists():
        raise FileExistsError(f"Module directory already exists: {module_dir}")

    title = _to_title(name)
    class_name = _to_class_name(name)
    model_name = name.replace("_", ".")
    model_xml_id = f"model_{name}"
    odoo_ver = get_effective_odoo_version(base)
    profile = load_standards_profile(odoo_ver, base)
    py_prof = dict(profile.get("python") or {})
    xml_prof = dict(profile.get("xml") or {})
    fe_prof = dict(profile.get("frontend") or {})
    summary_text = summary.strip() or f"{title} management for Odoo {odoo_ver}"
    depends_list = [dep.strip() for dep in depends if dep.strip()] or ["base"]
    if with_owl and "web" not in depends_list:
        depends_list.append("web")
    depends_repr = ", ".join(f'"{dep}"' for dep in depends_list)

    (module_dir / "models").mkdir(parents=True, exist_ok=False)
    (module_dir / "security").mkdir(parents=True, exist_ok=False)
    (module_dir / "views").mkdir(parents=True, exist_ok=False)
    (module_dir / "tests").mkdir(parents=True, exist_ok=False)

    init_line = "from . import domain, models\n" if with_owl else "from . import models\n"
    (module_dir / "__init__.py").write_text(
        init_line,
        encoding="utf-8",
        newline="\n",
    )

    assets_block = ""
    if with_owl:
        assets_block = (
            '    "assets": {\n'
            '        "web.assets_backend": [\n'
            f'            "{name}/static/src/domain/{name}_logic.js",\n'
            f'            "{name}/static/src/components/{name}_panel.js",\n'
            f'            "{name}/static/src/components/{name}_panel.xml",\n'
            "        ],\n"
            "    },\n"
        )

    manifest_content = (
        "{\n"
        f'    "name": "{title}",\n'
        f'    "summary": "{summary_text}",\n'
        f'    "version": "{odoo_ver}.1.0.0",\n'
        '    "category": "Tools",\n'
        f'    "author": "{author}",\n'
        '    "website": "https://example.com",\n'
        f'    "license": "{license_name}",\n'
        f'    "depends": [{depends_repr}],\n'
        '    "data": [\n'
        '        "security/ir.model.access.csv",\n'
        f'        "views/{name}_views.xml",\n'
        "    ],\n"
        f"{assets_block}"
        '    "installable": True,\n'
        '    "application": False,\n'
        "}\n"
    )
    (module_dir / "__manifest__.py").write_text(
        manifest_content,
        encoding="utf-8",
        newline="\n",
    )

    readme_dir = module_dir / "readme"
    readme_dir.mkdir(parents=True, exist_ok=True)
    (readme_dir / "DESCRIPTION.md").write_text(f"{summary_text}.\n", encoding="utf-8", newline="\n")
    (readme_dir / "USAGE.md").write_text(
        f"Install the `{name}` module and configure records under its menu.\n",
        encoding="utf-8",
        newline="\n",
    )

    underline = "=" * len(title)
    readme_content = (
        f"{underline}\n"
        f"{title}\n"
        f"{underline}\n\n"
        f"{summary_text}.\n\n"
        "**Table of contents**\n\n"
        ".. contents::\n"
        "   :local:\n\n"
        "Usage\n"
        "=====\n\n"
        f"Install the ``{name}`` module and configure records under its menu.\n\n"
        "Bug Tracker\n"
        "===========\n\n"
        "Report issues internally via the project tracker.\n"
    )
    (module_dir / "README.rst").write_text(readme_content, encoding="utf-8", newline="\n")
    _try_render_oca_readme(base, module_dir, odoo_ver)

    (module_dir / "models" / "__init__.py").write_text(
        f"from . import {name}\n",
        encoding="utf-8",
        newline="\n",
    )

    model_content = _render_model_source(title, model_name, class_name, py_prof)
    (module_dir / "models" / f"{name}.py").write_text(
        model_content,
        encoding="utf-8",
        newline="\n",
    )

    acl_content = (
        "id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink\n"
        f"access_{name}_user,{model_name} user,{model_xml_id},base.group_user,1,1,1,0\n"
        f"access_{name}_system,{model_name} system,{model_xml_id},base.group_system,1,1,1,1\n"
    )
    (module_dir / "security" / "ir.model.access.csv").write_text(
        acl_content,
        encoding="utf-8",
        newline="\n",
    )

    views_content = _render_views_source(name, title, model_name, xml_prof)
    (module_dir / "views" / f"{name}_views.xml").write_text(
        views_content,
        encoding="utf-8",
        newline="\n",
    )

    (module_dir / "tests" / "__init__.py").write_text(
        f"from . import test_{name}\n",
        encoding="utf-8",
        newline="\n",
    )

    test_content = (
        "from odoo.tests import TransactionCase, tagged\n\n\n"
        '@tagged("post_install", "-at_install")\n'
        f"class Test{class_name}(TransactionCase):\n"
        f'    """Tests for {name}."""\n\n'
        "    def test_create_record(self):\n"
        f'        """Ensure a {model_name} record can be created cleanly."""\n'
        f'        record = self.env["{model_name}"].create({{"name": "Sample Record"}})\n'
        '        self.assertEqual(record.name, "Sample Record")\n'
        "        self.assertTrue(record.active)\n"
    )
    (module_dir / "tests" / f"test_{name}.py").write_text(
        test_content,
        encoding="utf-8",
        newline="\n",
    )

    if with_owl:
        _scaffold_owl_layers(
            module_dir,
            name=name,
            class_name=class_name,
            forbid_qunit=bool(fe_prof.get("forbid_qunit", True)),
        )

    if register_state and target_root is None:
        from harness.state import append_timeline, features_path, register_feature

        if features_path(base).is_file():
            register_feature(
                base,
                module=name,
                tier=tier,
                summary=summary_text,
                status="in_progress",
            )
            append_timeline(
                base,
                event="scaffold",
                module=name,
                summary=f"Scaffolded OCA {odoo_ver} module {name} under 02_modules/{tier}/",
                next_step=f"Implement models/security/views/tests and run `uv run odoo-harness verify {name}`",
            )

    return module_dir
