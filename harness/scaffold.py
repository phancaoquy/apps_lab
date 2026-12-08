"""OCA 19.0 module scaffolding for greenfield addons."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

MODULE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
VALID_TIERS = {"apps", "custom"}


def _to_class_name(module_name: str) -> str:
    """Convert snake_case module name into CamelCase Python class name."""
    return "".join(part.capitalize() for part in module_name.split("_") if part)


def _to_title(module_name: str) -> str:
    """Convert snake_case module name into a human-readable title."""
    return " ".join(part.capitalize() for part in module_name.split("_") if part)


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
) -> Path:
    """Create a complete OCA 19.0 compliant Odoo module skeleton."""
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
    summary_text = summary.strip() or f"{title} management for Odoo 19"
    depends_list = [dep.strip() for dep in depends if dep.strip()] or ["base"]
    depends_repr = ", ".join(f'"{dep}"' for dep in depends_list)

    (module_dir / "models").mkdir(parents=True, exist_ok=False)
    (module_dir / "security").mkdir(parents=True, exist_ok=False)
    (module_dir / "views").mkdir(parents=True, exist_ok=False)
    (module_dir / "tests").mkdir(parents=True, exist_ok=False)

    (module_dir / "__init__.py").write_text(
        "from . import models\n",
        encoding="utf-8",
        newline="\n",
    )

    manifest_content = (
        "{\n"
        f'    "name": "{title}",\n'
        f'    "summary": "{summary_text}",\n'
        '    "version": "19.0.1.0.0",\n'
        '    "category": "Tools",\n'
        f'    "author": "{author}",\n'
        '    "website": "https://example.com",\n'
        f'    "license": "{license_name}",\n'
        f'    "depends": [{depends_repr}],\n'
        '    "data": [\n'
        '        "security/ir.model.access.csv",\n'
        f'        "views/{name}_views.xml",\n'
        "    ],\n"
        '    "installable": True,\n'
        '    "application": False,\n'
        "}\n"
    )
    (module_dir / "__manifest__.py").write_text(
        manifest_content,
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
    (module_dir / "README.rst").write_text(
        readme_content,
        encoding="utf-8",
        newline="\n",
    )

    (module_dir / "models" / "__init__.py").write_text(
        f"from . import {name}\n",
        encoding="utf-8",
        newline="\n",
    )

    model_content = (
        "from odoo import fields, models\n\n\n"
        f"class {class_name}(models.Model):\n"
        f'    """{title} record."""\n\n'
        f'    _name = "{model_name}"\n'
        f'    _description = "{title}"\n'
        '    _order = "name, id"\n\n'
        "    name = fields.Char(required=True)\n"
        "    active = fields.Boolean(default=True)\n"
        "    notes = fields.Text()\n\n"
        "    _name_unique = models.Constraint(\n"
        '        "UNIQUE(name)",\n'
        f'        "A {title} record with this name already exists.",\n'
        "    )\n"
    )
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

    views_content = (
        '<?xml version="1.0" encoding="utf-8" ?>\n'
        "<odoo>\n"
        f'  <record id="{name}_view_list" model="ir.ui.view">\n'
        f'    <field name="name">{model_name}.list</field>\n'
        f'    <field name="model">{model_name}</field>\n'
        '    <field name="arch" type="xml">\n'
        "      <list>\n"
        '        <field name="name" />\n'
        '        <field name="active" optional="hide" />\n'
        "      </list>\n"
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
        '    <field name="view_mode">list,form</field>\n'
        "  </record>\n"
        "</odoo>\n"
    )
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
                summary=f"Scaffolded OCA 19.0 module {name} under 02_modules/{tier}/",
                next_step=f"Implement models/security/views/tests and run `uv run odoo-harness verify {name}`",
            )

    return module_dir
