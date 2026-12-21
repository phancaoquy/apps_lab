"""Self-tests for the deterministic OCA 19.0 Odoo harness and Antigravity hooks."""

from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path

from harness.checks.odoo19_structural import check_addons
from harness.cli import build_parser
from harness.runner import get_repo_root, run_static_gates
from harness.scaffold import scaffold_module


def _scaffold_demo(tmp_path: Path, name: str = "demo_oca_sample") -> Path:
    return scaffold_module(
        name,
        target_root=tmp_path,
        repo_root=get_repo_root(),
    )


def _rule_ids(addon_dir: Path) -> set[str]:
    return {v.rule_id for v in check_addons([addon_dir], repo_root=addon_dir.parent)}


def test_scaffold_passes_all_stage1_static_gates(tmp_path: Path) -> None:
    """A freshly scaffolded module must pass every Stage 1 OCA 19.0 gate."""
    addon_dir = _scaffold_demo(tmp_path)
    results = run_static_gates([addon_dir], fix=False, repo_root=get_repo_root())
    by_name = {r.name: r for r in results}

    for gate_name in (
        "ruff-check",
        "ruff-format",
        "pylint-odoo",
        "oca-checks-odoo-module",
        "odoo19-structural",
        "prettier",
    ):
        gate = by_name[gate_name]
        assert gate.passed, f"{gate_name} failed:\n{gate.stdout}\n{gate.stderr}"

    pylint_out = by_name["pylint-odoo"].stdout + by_name["pylint-odoo"].stderr
    assert "unknown-option-value" not in pylint_out
    assert "bad-option-value" not in pylint_out
    assert "unrecognized-option" not in pylint_out


def test_rejects_xml_tree_tag(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    views_file = addon_dir / "views" / "demo_oca_sample_views.xml"
    views_file.write_text(
        views_file.read_text(encoding="utf-8").replace("<list>", "<tree>").replace("</list>", "</tree>"),
        encoding="utf-8",
    )
    assert "ODOO19-XML-002" in _rule_ids(addon_dir)


def test_rejects_xml_attrs_and_states(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    views_file = addon_dir / "views" / "demo_oca_sample_views.xml"
    views_file.write_text(
        views_file.read_text(encoding="utf-8").replace(
            '<field name="notes" />',
            '<field name="notes" attrs="{\'invisible\': [(\'active\', \'=\', False)]}" />',
        ),
        encoding="utf-8",
    )
    assert "ODOO19-XML-003" in _rule_ids(addon_dir)


def test_rejects_qweb_t_raw(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    qweb_file = addon_dir / "views" / "template.xml"
    qweb_file.write_text(
        '<?xml version="1.0" encoding="utf-8" ?>\n'
        "<odoo><template id=\"t\"><div t-raw=\"val\" /></template></odoo>\n",
        encoding="utf-8",
    )
    assert "ODOO19-XML-004" in _rule_ids(addon_dir)


def test_rejects_sql_constraints_attribute(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    model_file = addon_dir / "models" / "demo_oca_sample.py"
    model_file.write_text(
        model_file.read_text(encoding="utf-8")
        + '\n    _sql_constraints = [("name_uniq", "unique(name)", "Dup")]\n',
        encoding="utf-8",
    )
    assert "ODOO19-PY-001" in _rule_ids(addon_dir)


def test_rejects_groups_id_usage(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    model_file = addon_dir / "models" / "demo_oca_sample.py"
    model_file.write_text(
        model_file.read_text(encoding="utf-8")
        + '\n    def check_user(self):\n        return self.env.user.groups_id\n',
        encoding="utf-8",
    )
    assert "ODOO19-PY-002" in _rule_ids(addon_dir)


def test_rejects_name_get_override(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    model_file = addon_dir / "models" / "demo_oca_sample.py"
    model_file.write_text(
        model_file.read_text(encoding="utf-8")
        + '\n    def name_get(self):\n        return [(r.id, r.name) for r in self]\n',
        encoding="utf-8",
    )
    assert "ODOO19-PY-003" in _rule_ids(addon_dir)


def test_rejects_self_underscore_cr(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    model_file = addon_dir / "models" / "demo_oca_sample.py"
    model_file.write_text(
        model_file.read_text(encoding="utf-8")
        + '\n    def run_sql(self):\n        return self._cr\n',
        encoding="utf-8",
    )
    assert "ODOO19-PY-004" in _rule_ids(addon_dir)


def test_rejects_dynamic_sql_fstring(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    model_file = addon_dir / "models" / "demo_oca_sample.py"
    model_file.write_text(
        model_file.read_text(encoding="utf-8")
        + '\n    def bad_query(self, table):\n        self.env.cr.execute(f"SELECT id FROM {table}")\n',
        encoding="utf-8",
    )
    assert "ODOO19-SEC-003" in _rule_ids(addon_dir)


def test_rejects_unjustified_sudo(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    model_file = addon_dir / "models" / "demo_oca_sample.py"
    model_file.write_text(
        model_file.read_text(encoding="utf-8")
        + '\n    def do_elevated(self):\n        return self.sudo().search([])\n',
        encoding="utf-8",
    )
    assert "ODOO19-SEC-002" in _rule_ids(addon_dir)


def test_accepts_justified_sudo(tmp_path: Path) -> None:
    from harness.core.decisions_store import DecisionInput, append_decision

    addon_dir = _scaffold_demo(tmp_path)
    model_file = addon_dir / "models" / "demo_oca_sample.py"
    base_src = model_file.read_text(encoding="utf-8")
    # Legacy '# sudo:' tag is rejected after full waiver migration.
    model_file.write_text(
        base_src
        + "\n    def do_elevated(self):\n"
        + "        # sudo: legacy comment rejected\n"
        + "        return self.sudo().search([])\n",
        encoding="utf-8",
    )
    assert "ODOO19-SEC-002" in _rule_ids(addon_dir)

    dec = append_decision(
        addon_dir.parent,
        addon_dir.name,
        DecisionInput(
            waiver_kind="sudo",
            reason="Read shared reference records across companies",
            approved_by="reviewer",
        ),
    )
    model_file.write_text(
        base_src
        + "\n    def do_elevated(self):\n"
        + f"        # WAIVER(sudo): {dec['decision_id']}\n"
        + "        return self.sudo().search([])\n",
        encoding="utf-8",
    )
    assert "ODOO19-SEC-002" not in _rule_ids(addon_dir)


def test_rejects_missing_acl_row(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    acl_file = addon_dir / "security" / "ir.model.access.csv"
    acl_file.write_text(
        "id,name,model_id:id,group_id:id,perm_read,perm_write,perm_create,perm_unlink\n",
        encoding="utf-8",
    )
    assert "ODOO19-SEC-001" in _rule_ids(addon_dir)


def test_rejects_bad_manifest_version_and_deprecated_description(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    manifest = addon_dir / "__manifest__.py"
    text = manifest.read_text(encoding="utf-8").replace('"19.0.1.0.0"', '"1.0.0"')
    text = text.replace('"application": False,', '"application": False,\n    "description": "legacy",')
    manifest.write_text(text, encoding="utf-8")
    assert "OCA-MANIFEST-001" in _rule_ids(addon_dir)


def test_rejects_missing_or_unimported_tests(tmp_path: Path) -> None:
    addon_dir = _scaffold_demo(tmp_path)
    (addon_dir / "tests" / "__init__.py").write_text("", encoding="utf-8")
    assert "OCA-STRUCT-003" in _rule_ids(addon_dir)

    (addon_dir / "tests" / "test_demo_oca_sample.py").unlink()
    assert "OCA-STRUCT-002" in _rule_ids(addon_dir)


def _run_hook_from_agents(command: str, payload: dict[str, object]) -> dict[str, object]:
    root = get_repo_root()
    proc = subprocess.run(
        shlex.split(command),
        cwd=str(root / ".agents"),
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert proc.returncode == 0, f"Hook failed: {proc.stderr}"
    return json.loads(proc.stdout)


def test_pre_tool_guard_contract() -> None:
    hooks_cfg = json.loads((get_repo_root() / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    cmd = hooks_cfg["odoo-guardrails"]["PreToolUse"][0]["hooks"][0]["command"]

    deny_base = _run_hook_from_agents(
        cmd,
        {
            "toolCall": {
                "name": "write_file",
                "args": {"Path": "01_base/odoo/models.py"},
            }
        },
    )
    assert deny_base["decision"] == "deny"

    deny_noverify = _run_hook_from_agents(
        cmd,
        {
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "git commit --no-verify -m test"},
            }
        },
    )
    assert deny_noverify["decision"] == "deny"

    allow_custom = _run_hook_from_agents(
        cmd,
        {
            "toolCall": {
                "name": "write_file",
                "args": {"Path": "02_modules/custom/foo/models/a.py"},
            }
        },
    )
    assert allow_custom["decision"] == "allow"


def test_post_edit_lint_contract() -> None:
    root = get_repo_root()
    hooks_cfg = json.loads((root / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    cmd = hooks_cfg["odoo-fast-lint"]["PostToolUse"][0]["hooks"][0]["command"]

    temp_addon_dir = root / "02_modules" / "custom" / "tmp_hook_check_sample"
    try:
        scaffold_module("tmp_hook_check_sample", tier="custom", repo_root=root)
        clean_file = temp_addon_dir / "models" / "tmp_hook_check_sample.py"
        clean_res = _run_hook_from_agents(
            cmd,
            {
                "toolCall": {
                    "name": "write_file",
                    "args": {"Path": str(clean_file)},
                }
            },
        )
        assert clean_res == {}

        clean_file.write_text(
            clean_file.read_text(encoding="utf-8")
            + '\n    def bad(self):\n        return self._cr\n',
            encoding="utf-8",
        )
        dirty_res = _run_hook_from_agents(
            cmd,
            {
                "toolCall": {
                    "name": "edit_file",
                    "args": {"Path": str(clean_file)},
                }
            },
        )
        assert "overwriteResult" in dirty_res
        assert "ODOO19-PY-004" in dirty_res["overwriteResult"]
    finally:
        if temp_addon_dir.exists():
            import shutil

            shutil.rmtree(temp_addon_dir)


def test_verify_cli_defaults_to_stage1_only() -> None:
    parser = build_parser()
    assert parser.parse_args(["verify", "demo"]).with_runtime is False
    assert parser.parse_args(["verify", "demo", "--with-runtime"]).with_runtime is True
