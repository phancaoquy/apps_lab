"""Tests for Gói 1 (P0 + P1 + P2): CE/EE config, arch/anti-slop gates, render-status, CLI --json."""

from __future__ import annotations

import json
from pathlib import Path

from harness.checks.odoo19_structural import check_addons
from harness.cli import main as cli_main
from harness.hooks.pre_tool_guard import evaluate_pre_tool
from harness.runner import get_repo_root
from harness.scaffold import scaffold_module
from harness.state import (
    append_timeline,
    register_feature,
    render_status_markdown,
    save_features,
    save_tasks,
)


def _rule_ids(addon_dir: Path, repo_root: Path) -> set[str]:
    return {v.rule_id for v in check_addons([addon_dir], repo_root=repo_root)}


def test_p0_edition_community_vs_enterprise(tmp_path: Path, monkeypatch: object) -> None:
    (tmp_path / "02_modules" / "custom").mkdir(parents=True)
    addon_dir = scaffold_module("ent_demo", tier="custom", target_root=tmp_path / "02_modules" / "custom")

    manifest = addon_dir / "__manifest__.py"
    manifest.write_text(
        manifest.read_text(encoding="utf-8")
        .replace('"LGPL-3"', '"OEEL-1"')
        .replace('"depends": ["base"]', '"depends": ["base", "web_enterprise"]'),
        encoding="utf-8",
        newline="\n",
    )

    monkeypatch.setenv("ODOO_EDITION", "community")  # type: ignore[attr-defined]
    rules_ce = _rule_ids(addon_dir, tmp_path)
    assert "ODOO19-ED-001" in rules_ce
    assert "OCA-MANIFEST-001" in rules_ce  # OEEL-1 rejected in community mode

    monkeypatch.setenv("ODOO_EDITION", "enterprise")  # type: ignore[attr-defined]
    rules_ee = _rule_ids(addon_dir, tmp_path)
    assert "ODOO19-ED-001" not in rules_ee
    assert "OCA-MANIFEST-001" not in rules_ee


def test_p2_cross_tier_arch_and_sql_primitive_gates(tmp_path: Path) -> None:
    apps_dir = tmp_path / "02_modules" / "apps"
    custom_dir = tmp_path / "02_modules" / "custom"
    apps_dir.mkdir(parents=True)
    custom_dir.mkdir(parents=True)

    scaffold_module("custom_glue", tier="custom", target_root=custom_dir)
    app_mod = scaffold_module("reusable_app", tier="apps", target_root=apps_dir)

    manifest = app_mod / "__manifest__.py"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace('"depends": ["base"]', '"depends": ["base", "custom_glue"]'),
        encoding="utf-8",
        newline="\n",
    )
    model_file = app_mod / "models" / "reusable_app.py"
    model_file.write_text(
        model_file.read_text(encoding="utf-8")
        + "\n    def run_raw(self):\n"
        + '        from odoo.tools import SQL\n'
        + '        return self.env.execute_query(SQL("SELECT 1"))\n',
        encoding="utf-8",
        newline="\n",
    )

    rules = _rule_ids(app_mod, tmp_path)
    assert "ODOO19-ARCH-001" in rules
    assert "ODOO19-ARCH-002" in rules

    # Legacy '# sql-review:' tag is rejected after full waiver migration.
    model_file.write_text(
        model_file.read_text(encoding="utf-8").replace(
            'return self.env.execute_query(SQL("SELECT 1"))',
            '# sql-review: read-only health probe\n        return self.env.execute_query(SQL("SELECT 1"))',
        ),
        encoding="utf-8",
        newline="\n",
    )
    assert "ODOO19-ARCH-002" in _rule_ids(app_mod, tmp_path)

    # Canonical # WAIVER(sql-review): DEC-YYYY-NNN clears ODOO19-ARCH-002
    from harness.core.decisions_store import DecisionInput, append_decision

    dec = append_decision(
        tmp_path,
        app_mod.name,
        DecisionInput(waiver_kind="sql-review", reason="Read-only health probe", approved_by="reviewer"),
    )
    model_file.write_text(
        model_file.read_text(encoding="utf-8").replace(
            "# sql-review: read-only health probe",
            f"# WAIVER(sql-review): {dec['decision_id']}",
        ),
        encoding="utf-8",
        newline="\n",
    )
    assert "ODOO19-ARCH-002" not in _rule_ids(app_mod, tmp_path)


def test_p2_anti_slop_markdown_and_todo_comments(tmp_path: Path) -> None:
    custom_dir = tmp_path / "02_modules" / "custom"
    custom_dir.mkdir(parents=True)
    mod = scaffold_module("slop_demo", tier="custom", target_root=custom_dir)

    (mod / "EXPLANATION.md").write_text("# Slop note\n", encoding="utf-8", newline="\n")
    (mod / "readme").mkdir(exist_ok=True)
    (mod / "readme" / "USAGE.md").write_text("Valid OCA fragment\n", encoding="utf-8", newline="\n")

    model_file = mod / "models" / "slop_demo.py"
    model_file.write_text(
        model_file.read_text(encoding="utf-8") + "\n    # TODO: refactor later\n",
        encoding="utf-8",
        newline="\n",
    )

    viols = check_addons([mod], repo_root=tmp_path)
    rule_ids = {v.rule_id for v in viols}
    assert "ODOO19-SLOP-001" in rule_ids
    assert "ODOO19-SLOP-002" in rule_ids
    assert not any(v.rule_id == "ODOO19-SLOP-001" and "USAGE.md" in v.path for v in viols)


def test_p0_guards_enterprise_and_raw_inputs() -> None:
    root = get_repo_root()
    res_raw = evaluate_pre_tool(
        {"toolCall": {"name": "write_file", "args": {"Path": "docs/00_raw_inputs/note.md"}}},
        repo_root=root,
    )
    assert res_raw["decision"] == "deny"

    res_ee = evaluate_pre_tool(
        {"toolCall": {"name": "edit_file", "args": {"Path": "01_enterprise/web_enterprise/__manifest__.py"}}},
        repo_root=root,
    )
    assert res_ee["decision"] == "deny"


def test_p1_render_status_and_p2_cli_json(tmp_path: Path, capsys: object) -> None:
    (tmp_path / "project").mkdir(parents=True)
    (tmp_path / "docs" / "adr").mkdir(parents=True)
    save_features(tmp_path, {"schema_version": 1, "features": []})
    save_tasks(tmp_path, {"schema_version": 1, "tasks": []})
    append_timeline(tmp_path, event="milestone", summary="Init", commit="abc1234")
    register_feature(tmp_path, module="demo_feat", tier="apps", summary="Demo feature")

    cs_path, rm_path = render_status_markdown(tmp_path)
    assert cs_path.is_file() and "AUTO-GENERATED" in cs_path.read_text(encoding="utf-8")
    assert rm_path.is_file() and "demo_feat" in rm_path.read_text(encoding="utf-8")

    # Test --json CLI outputs on live workspace
    for argv in (
        ["doctor", "--json"],
        ["status", "--json"],
        ["check-state", "--json"],
        ["verify-changed", "--dry-run", "--json"],
    ):
        rc = cli_main(argv)
        assert rc == 0
        captured = capsys.readouterr()  # type: ignore[attr-defined]
        parsed = json.loads(captured.out)
        assert isinstance(parsed, dict)

    rc_gf = cli_main(["guard-freeze", "--json"])
    assert rc_gf in {0, 1}
    gf_json = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert "passed" in gf_json and "violations" in gf_json
