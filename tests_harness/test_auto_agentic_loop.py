"""Tests for Stage 1 Auto Agentic Loop: naming, anti-gaming, impact, debug, SLP."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from harness.checks.anti_gaming import check_anti_gaming
from harness.checks.circuit_breaker import (
    build_proof_state,
    record_goal_outcome,
)
from harness.checks.debug_gate import (
    debug_propose,
    debug_repro,
    debug_start,
    debug_verify,
)
from harness.checks.freeze_lock import is_frozen_harness_path
from harness.checks.impact_graph import ImpactOptions, analyze_impact
from harness.checks.naming_conventions import check_naming_conventions
from harness.cli import build_parser
from harness.cli import main as cli_main
from harness.hooks.pre_tool_guard import evaluate_pre_tool
from harness.hooks.stop_gate import evaluate_stop_gate
from harness.installer import expand_install_manifest
from harness.runner import get_repo_root, run_static_gates
from harness.scaffold import scaffold_module
from harness.state import (
    load_tasks,
    register_feature,
    save_features,
    save_tasks,
    split_module_tasks,
)


def _setup_workspace(tmp_path: Path, name: str = "demo_loop") -> tuple[Path, Path]:
    (tmp_path / "02_modules" / "custom").mkdir(parents=True, exist_ok=True)
    save_features(tmp_path, {"schema_version": 1, "features": []})
    save_tasks(tmp_path, {"schema_version": 1, "tasks": []})
    register_feature(tmp_path, module=name, tier="custom", summary="Loop test")
    mod = scaffold_module(
        name,
        target_root=tmp_path / "02_modules" / "custom",
        repo_root=get_repo_root(),
        with_owl=True,
        register_state=False,
    )
    return tmp_path, mod


def test_naming_conventions_catches_all_sabotage_and_passes_clean(
    tmp_path: Path,
) -> None:
    """Verify OCA-NAME-001..005 catches bad names and passes clean scaffold."""
    root, mod = _setup_workspace(tmp_path)
    assert check_naming_conventions([mod], repo_root=root) == []

    bad_dir = mod.parent / "BadModule"
    bad_dir.mkdir()
    (bad_dir / "__manifest__.py").write_text("{'name': 'Bad'}\n", encoding="utf-8")
    assert any(
        v.rule_id == "OCA-NAME-001"
        for v in check_naming_conventions([bad_dir], repo_root=root)
    )

    extra_model = mod / "models" / "wrong_filename.py"
    extra_model.write_text(
        "from odoo import api, fields, models\n\n\n"
        "class AnotherThing(models.Model):\n"
        "    _name = 'another.thing'\n"
        "    _description = 'Another'\n"
        "    amount = fields.Float(compute='calc_amt')\n\n"
        "    @api.depends('amount')\n"
        "    def bad_compute_fn(self):\n"
        "        return None\n",
        encoding="utf-8",
    )
    bad_view = mod / "views" / "bad_layout.xml"
    bad_view.write_text(
        '<?xml version="1.0" encoding="UTF-8" ?>\n'
        "<odoo>\n"
        '  <record id="custom_layout_xyz" model="ir.ui.view">\n'
        '    <field name="name">demo</field>\n'
        "  </record>\n"
        "</odoo>\n",
        encoding="utf-8",
    )
    rules = {v.rule_id for v in check_naming_conventions([mod], repo_root=root)}
    assert {"OCA-NAME-002", "OCA-NAME-003", "OCA-NAME-004", "OCA-NAME-005"} <= rules


def test_anti_gaming_catches_sorry_skips_and_suppressions(tmp_path: Path) -> None:
    """Verify LEAN-SORRY-001..003 rejects stubs, test skips, and suppressions."""
    root, mod = _setup_workspace(tmp_path)
    assert check_anti_gaming([mod], repo_root=root) == []

    stub_file = mod / "domain" / "stubs.py"
    stub_file.write_text(
        "from abc import ABC, abstractmethod\n\n\n"
        "class BaseRule(ABC):\n"
        "    @abstractmethod\n"
        "    def ok_abstract(self):\n"
        "        pass\n\n\n"
        "def fake_logic():\n"
        "    raise NotImplementedError()\n\n\n"
        "def silent_pass():\n"
        "    pass\n\n\n"
        "def suppressed():  # noqa: E501\n"
        "    return 1\n",
        encoding="utf-8",
    )
    test_file = mod / "tests" / "test_demo_loop.py"
    test_file.write_text(
        "import unittest\n\n\n"
        "class TestSkip:\n"
        "    @unittest.skip('bypass')\n"
        "    def test_skipped(self):\n"
        "        assert True\n",
        encoding="utf-8",
    )
    rules = {v.rule_id for v in check_anti_gaming([mod], repo_root=root)}
    assert {"LEAN-SORRY-001", "LEAN-SORRY-002", "LEAN-SORRY-003"} <= rules


def test_impact_graph_scopes_micro_tinker_vs_cascade(tmp_path: Path) -> None:
    """Verify label edit yields micro_tinker while _inherit+rdep yields cascade."""
    root, _mod = _setup_workspace(tmp_path, "base_demo")
    rdep_mod = tmp_path / "02_modules" / "custom" / "ext_demo"
    rdep_mod.mkdir(parents=True)
    (rdep_mod / "__manifest__.py").write_text(
        "{'name': 'Ext', 'depends': ['base_demo']}\n",
        encoding="utf-8",
    )

    label_diff = (
        "+++ b/02_modules/custom/base_demo/views/base_demo_views.xml\n"
        '-<field name="name" string="Old Title" />\n'
        '+<field name="name" string="New Title" />\n'
    )
    rep_tinker = analyze_impact(
        root,
        ImpactOptions(module="base_demo", diff_text=label_diff),
    )
    assert rep_tinker.scope_tier == "micro_tinker"
    assert rep_tinker.view_render_hint is True
    assert "pylint-odoo" not in rep_tinker.required_gates

    inherit_diff = (
        "+++ b/02_modules/custom/base_demo/models/base_demo.py\n"
        '+    _inherit = "res.partner"\n'
        "+    extra_code = fields.Char()\n"
    )
    rep_cascade = analyze_impact(
        root,
        ImpactOptions(module="base_demo", diff_text=inherit_diff),
    )
    assert rep_cascade.scope_tier == "cross_module_cascade"
    assert rep_cascade.requires_db_upgrade is True
    assert "ext_demo" in rep_cascade.affected_modules
    assert "flowchart LR" in rep_cascade.to_mermaid()


def test_task_split_creates_one_writer_per_scope_idempotently(tmp_path: Path) -> None:
    """Verify split_module_tasks partitions slices with non-overlapping scopes."""
    root, _ = _setup_workspace(tmp_path, "inv_app")
    specs = root / "docs" / "02_specs"
    specs.mkdir(parents=True, exist_ok=True)
    (specs / "inv_app.md").write_text(
        "# Inv\n\n## Acceptance Criteria\n"
        "- AC-01: Given valid amount, compute balance cleanly.\n"
        "- AC-02: Given unauthorized user, raise AccessError on security rule.\n"
        "- AC-03: Given OWL panel view, render status list.\n",
        encoding="utf-8",
    )
    dry = split_module_tasks(root, "inv_app", with_owl=True, dry_run=True)
    assert len(dry) == 5
    created = split_module_tasks(root, "inv_app", with_owl=True)
    assert len(created) == 5
    assert split_module_tasks(root, "inv_app", with_owl=True) == []
    by_key = {t["slice_key"]: t for t in load_tasks(root)["tasks"]}
    assert "AC-02" in by_key["slice:models_security"]["ac_ids"]
    assert "AC-03" in by_key["slice:owl"]["ac_ids"]
    assert by_key["slice:models_security"]["blocked_by"] == [
        by_key["slice:domain"]["id"]
    ]


def test_debug_gate_and_pre_tool_guard_protections(tmp_path: Path) -> None:
    """Verify debug RED->READY_TO_FIX->RESOLVED and golden/prod write locks."""
    root, mod = _setup_workspace(tmp_path, "dbg_mod")
    spec_dir = root / "docs" / "02_specs" / "dbg_mod"
    spec_dir.mkdir(parents=True, exist_ok=True)
    (spec_dir / "APPROVED.lock").write_text("sha256", encoding="utf-8")

    # Golden fixture edit blocked under APPROVED.lock
    res_gold = evaluate_pre_tool(
        {
            "toolCall": {
                "name": "write_file",
                "args": {"Path": str(mod / "tests" / "golden" / "exp.json")},
            }
        },
        repo_root=root,
    )
    assert res_gold["decision"] == "deny"

    # --no-require-verified blocked
    done_cmd = "uv run odoo-harness task done T-001 --no-require-verified"
    res_cli = evaluate_pre_tool(
        {"toolCall": {"name": "run_command", "args": {"CommandLine": done_cmd}}},
        repo_root=root,
    )
    assert res_cli["decision"] == "deny"

    debug_start(
        root,
        "BUG-01",
        module="dbg_mod",
        details=(["AC-01"], "Fails negative discount"),
    )
    # Prod write blocked while OPEN/RED_CONFIRMED; test write allowed
    res_prod = evaluate_pre_tool(
        {
            "toolCall": {
                "name": "edit_file",
                "args": {"Path": str(mod / "models" / "dbg_mod.py")},
            }
        },
        repo_root=root,
    )
    assert res_prod["decision"] == "deny"
    res_test = evaluate_pre_tool(
        {
            "toolCall": {
                "name": "edit_file",
                "args": {"Path": str(mod / "tests" / "test_dbg_mod.py")},
            }
        },
        repo_root=root,
    )
    assert res_test["decision"] == "allow"

    # Passing repro must fail
    pass_cmd = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
    try:
        debug_repro(root, "BUG-01", cmd=pass_cmd)
        raise AssertionError("Expected passing repro to fail")
    except ValueError:
        pass

    fail_cmd = f'"{sys.executable}" -c "import sys; print(\'ERR\'); sys.exit(1)"'
    red = debug_repro(root, "BUG-01", cmd=fail_cmd)
    assert red["status"] == "RED_CONFIRMED"
    prop = debug_propose(
        root,
        "BUG-01",
        root_cause="Missing negative check",
        fix_plan="Add check per AC-01",
    )
    assert prop["status"] == "READY_TO_FIX"

    res_unlocked = evaluate_pre_tool(
        {
            "toolCall": {
                "name": "edit_file",
                "args": {"Path": str(mod / "models" / "dbg_mod.py")},
            }
        },
        repo_root=root,
    )
    assert res_unlocked["decision"] == "allow"

    # Resolve with GREEN command (simulate test fixed)
    sess_file = root / ".harness" / "debug" / "BUG-01.json"
    sess = json.loads(sess_file.read_text(encoding="utf-8"))
    sess["repro_cmd"] = pass_cmd
    sess_file.write_text(json.dumps(sess), encoding="utf-8")
    done = debug_verify(root, "BUG-01")
    assert done["status"] == "RESOLVED"


def test_fail_fast_proof_state_circuit_breaker_and_stop_gate(tmp_path: Path) -> None:
    """Verify fail-fast, Proof State, Circuit Breaker, and Stop gate."""
    root, mod = _setup_workspace(tmp_path, "proof_mod")
    stub = mod / "domain" / "broken.py"
    stub.write_text("def broken():\n    pass\n", encoding="utf-8")

    results = run_static_gates(
        [mod],
        repo_root=get_repo_root(),
        fail_fast=True,
        only_gates={"ruff-check", "anti-gaming", "pylint-odoo"},
    )
    assert results[-1].name == "anti-gaming"
    assert not results[-1].passed
    assert "pylint-odoo" not in [r.name for r in results]

    for attempt in (1, 2, 3):
        circ = record_goal_outcome(
            root,
            scope_key="proof_mod",
            passed=False,
            goal_key="anti-gaming",
        )
        proof = build_proof_state(results, scope_key="proof_mod", circuit=circ)
        assert proof["remaining_goals"] == 1
        assert len(json.dumps(proof)) < 1000
        if attempt < 3:
            assert proof["status"] == "FAIL"
        else:
            assert proof["status"] == "CIRCUIT_OPEN"

    # Unresolved debug blocks stop when circuit is closed
    (root / ".harness" / "circuit_state.json").unlink()
    debug_start(
        root,
        "BUG-99",
        module="proof_mod",
        details=(["AC-01"], "Open bug"),
    )
    blk = evaluate_stop_gate({}, repo_root=root)
    assert blk["decision"] == "block"


def test_slp_freeze_manifest_and_cli_parsing() -> None:
    """Verify .paseo-slp/ is frozen, installable, and new CLI commands parse."""
    real_root = get_repo_root()
    assert is_frozen_harness_path(".paseo-slp/workspace-protocol.md")
    assert is_frozen_harness_path(".paseo-slp/slp-routing.json")
    manifest = expand_install_manifest(real_root)
    assert ".paseo-slp/workspace-protocol.md" in manifest
    assert ".paseo-slp/slp-routing.json" in manifest

    parser = build_parser()
    assert parser.parse_args(["impact", "--mermaid"]).mermaid is True
    ns_v = parser.parse_args(
        ["verify", "demo", "--scoped", "--fail-fast", "--format", "goal", "--ac", "AC"]
    )
    assert ns_v.scoped is True
    assert ns_v.output_format == "goal"
    ns_split = parser.parse_args(["task", "split", "demo", "--dry-run"])
    assert ns_split.task_action == "split"
    assert parser.parse_args(["debug", "status", "--active"]).active is True
    ns_acc = parser.parse_args(
        ["check-acceptance", "--golden", "a.json", "b.json", "--json"]
    )
    assert ns_acc.golden == ["a.json", "b.json"]
    assert callable(cli_main)


def test_pre_tool_and_stop_gate_hardened_blocks(tmp_path: Path) -> None:
    """Verify rm -rf, Remove-Item, git push, shell freeze mutation & stop lock."""
    import hashlib

    root = tmp_path / "repo"
    (root / "harness").mkdir(parents=True)
    target = root / "harness" / "cli.py"
    target.write_text("x = 1\n", encoding="utf-8")

    for cmd in (
        "rm -rf build/",
        "rm -fr /tmp/x",
        "Remove-Item -Recurse -Force 02_modules",
        "git push origin main",
        "git push --force",
        "sed -i 's/a/b/' harness/cli.py",
        "rm .paseo-slp/slp-routing.json",
        "Set-Content .agents/hooks.json foo",
    ):
        res = evaluate_pre_tool(
            {"toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}},
            repo_root=root,
        )
        assert res["decision"] == "deny", f"Expected deny for {cmd!r}, got {res}"

    subprocess.run(["git", "init"], cwd=str(root), check=False, capture_output=True)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (root / "HARNESS_LOCK.sha256").write_text(
        f"{digest}  harness/cli.py\n", encoding="utf-8"
    )
    target.write_text("x = 2\n", encoding="utf-8")
    blk = evaluate_stop_gate({}, repo_root=root)
    assert blk["decision"] == "block"
    assert "HARNESS_LOCK.sha256" in blk["reason"]


def test_runtime_acceptance_golden_and_feature_map_cli(tmp_path: Path) -> None:
    """Verify golden JSON pinpoint diff and xml_id feature_map schema checks."""
    from harness.checks.runtime_acceptance import (
        compare_golden_json_files,
        validate_feature_map,
    )

    exp = tmp_path / "expected.json"
    act = tmp_path / "actual.json"
    exp.write_text('{"totals": {"alpha": 110.0, "beta": 270.0}}', encoding="utf-8")
    act.write_text('{"totals": {"alpha": 110.0, "beta": 270.0}}', encoding="utf-8")
    assert compare_golden_json_files(exp, act) == []
    assert cli_main(["check-acceptance", "--golden", str(exp), str(act)]) == 0

    act.write_text('{"totals": {"alpha": 111.0, "beta": 270.0}}', encoding="utf-8")
    diffs = compare_golden_json_files(exp, act)
    assert len(diffs) == 1 and "$.totals.alpha" in diffs[0]
    assert cli_main(["check-acceptance", "--golden", str(exp), str(act)]) == 1

    fmap = tmp_path / "feature_map.json"
    fmap.write_text(
        json.dumps(
            {
                "module": "s2_smoke_demo",
                "routes": [
                    {
                        "action_xml_id": "s2_smoke_demo.action_s2_smoke_item",
                        "expected_selector": ".o_list_view",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    assert validate_feature_map(fmap) == []
    assert cli_main(["check-acceptance", "--feature-map", str(fmap)]) == 0

    bad_fmap = {"module": "bad", "routes": [{"action_xml_id": "invalid"}]}
    fmap.write_text(json.dumps(bad_fmap), encoding="utf-8")
    assert validate_feature_map(fmap)
    assert cli_main(["check-acceptance", "--feature-map", str(fmap)]) == 1
