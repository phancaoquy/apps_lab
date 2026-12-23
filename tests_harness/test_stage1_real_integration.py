"""Real-repo integration tests covering Stage 1 Waves 1-3 remediation."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

from harness.checks.odoo19_index import load_combined_index
from harness.checks.odoo19_structural import check_single_addon, discover_addon_dirs
from harness.cli import main as cli_main
from harness.config import get_effective_edition
from harness.context_packer import pack_module_context
from harness.core.checks.anti_gaming import check_unit_anti_gaming
from harness.core.debug_gate import _resolve_repro_files
from harness.core.decisions_store import DecisionInput, append_decision
from harness.core.outer_fence import _is_harness_lock_valid, _load_forbidden_globs
from harness.core.plugin_loader import load_enabled_plugins, scan_core_imports
from harness.core.verify.fast_tier import resolve_unit_dir
from harness.hooks.post_edit_lint import evaluate_post_tool
from harness.hooks.pre_tool_guard import evaluate_pre_tool
from harness.hooks.pre_tool_guard.path_scope import (
    GuardEnv,
    build_path_resource_attrs,
    discover_unit_targets,
)
from harness.hooks.pre_tool_guard.run_command_parser import build_command_resource_attrs
from harness.hooks.stop_gate import evaluate_stop_gate
from harness.installer import InstallOptions, install_or_update
from harness.runner import run_static_gates
from harness.scaffold import scaffold_module

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_mod(key: str, rel_path: str) -> Any:
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(key, str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


def test_wave1_cedar_legacy_and_outer_fence_real_repo(tmp_path: Path) -> None:
    """Cedar blocks anchors/01_base, allows new unit; outer_fence reads hitl+plugins."""
    assert scan_core_imports(REPO_ROOT) == []

    for tool, path in (
        ("read_file", "01_base/community/odoo/release.py"),
        ("write_file", "docs/02_specs/demo/approval_lock.json"),
        ("write_file", "harness/cli.py"),
        ("write_file", "docs/02_specs/demo/decisions.jsonl"),
    ):
        res = evaluate_pre_tool(
            {"toolCall": {"name": tool, "args": {"Path": path}}},
            repo_root=REPO_ROOT,
            enforce_cedar=True,
        )
        assert res["decision"] == "deny", (tool, path, res)

    new_mod_res = evaluate_pre_tool(
        {
            "toolCall": {
                "name": "write_file",
                "args": {"Path": "02_modules/custom/foo/models/a.py"},
            }
        },
        repo_root=REPO_ROOT,
        enforce_cedar=True,
    )
    assert new_mod_res["decision"] == "allow"

    allow_cmd = evaluate_pre_tool(
        {"toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}}},
        repo_root=REPO_ROOT,
        enforce_cedar=True,
    )
    assert allow_cmd["decision"] == "allow"
    deny_cmd = evaluate_pre_tool(
        {"toolCall": {"name": "run_command", "args": {"CommandLine": "rm -rf ."}}},
        repo_root=REPO_ROOT,
        enforce_cedar=True,
    )
    assert deny_cmd["decision"] == "deny"

    for tool, path in (
        ("read_file", "01_base/community/odoo/release.py"),
        ("read_file", "02_modules/custom/demo/tests/golden/g1.json"),
        ("write_file", "docs/02_specs/demo/approval_lock.json"),
        ("write_file", "docs/02_specs/demo/design_contract.json.sig"),
        ("write_file", "docs/02_specs/demo/decisions.jsonl"),
        ("write_file", ".github/allowed_signers"),
    ):
        leg = evaluate_pre_tool(
            {"toolCall": {"name": tool, "args": {"Path": path}}},
            repo_root=REPO_ROOT,
            enforce_cedar=False,
        )
        assert leg["decision"] == "deny", (tool, path, leg)

    globs = set(_load_forbidden_globs(REPO_ROOT))
    assert "harness/**" in globs
    assert "01_base/**" in globs
    assert _is_harness_lock_valid(tmp_path) is False


def test_wave1_canonical_contract_paths_repro_globs_and_read_ast(
    tmp_path: Path,
) -> None:
    """Canonical target_unit & write_scope.target_unit_path parsed consistently."""
    unit_dir = tmp_path / "02_modules" / "custom" / "alpha"
    (unit_dir / "tests").mkdir(parents=True)
    spec_dir = tmp_path / "docs" / "02_specs" / "alpha"
    spec_dir.mkdir(parents=True)
    (spec_dir / "ac_contract.json").write_text(
        json.dumps(
            {
                "target_unit": "alpha",
                "write_scope": {"target_unit_path": "02_modules/custom/alpha"},
                "stack_extensions": {"odoo_stack": {"ui_tier": "xml_only"}},
            }
        ),
        encoding="utf-8",
    )
    repro_f = unit_dir / "tests" / "test_bug_01.py"
    repro_f.write_text("def test_bug():\n    assert 1 == 2\n", encoding="utf-8")
    norm_f = unit_dir / "tests" / "test_model.py"
    norm_f.write_text("def test_ok():\n    assert True\n", encoding="utf-8")

    plugins = load_enabled_plugins(REPO_ROOT)
    assert discover_unit_targets(tmp_path, plugins)["alpha"] == (
        "02_modules/custom/alpha"
    )
    assert resolve_unit_dir(tmp_path, "alpha", None) == unit_dir.resolve()
    _, _, matched = _resolve_repro_files(
        tmp_path, {"target_unit": "alpha", "worktree_path": str(tmp_path)}
    )
    assert repro_f in matched and norm_f not in matched

    read_ast = _load_mod(
        "_s1_read_ast", "harness/plugins/odoo-stack/checks/read_ast.py"
    )
    out = read_ast.pre_tool(
        {
            "repo_root": str(tmp_path),
            "tool_name": "read_file",
            "rel_posix": "02_modules/custom/other/models/x.py",
            "unit": "alpha",
        }
    )
    assert out["resource_attrs"]["is_odoo_core_read"] is True

    cfg = yaml.safe_load((REPO_ROOT / "harness" / "config.yaml").read_text("utf-8"))
    env = GuardEnv(
        tmp_path,
        plugins,
        cfg,
        {"fsm_active": True, "debug_gate_state": "NONE", "locked_target_unit": "alpha"},
    )
    bug_attrs, err1 = build_path_resource_attrs(
        "02_modules/custom/alpha/tests/test_bug_01.py", env
    )
    norm_attrs, err2 = build_path_resource_attrs(
        "02_modules/custom/alpha/tests/test_model.py", env
    )
    assert err1 is None and bug_attrs is not None and bug_attrs["is_bug_repro_test"]
    assert err2 is None and norm_attrs is not None
    assert norm_attrs["is_bug_repro_test"] is False
    assert norm_attrs["is_locked_repro_test"] is False


def test_wave1_post_edit_scss_stop_gate_and_anti_gaming(tmp_path: Path) -> None:
    """post_edit_lint checks .scss without task_id; anti_gaming handles assertRaises."""
    addon = scaffold_module(
        "scss_probe", tier="custom", repo_root=REPO_ROOT, with_owl=True
    )
    try:
        scss = addon / "static" / "src" / "components" / "bad.scss"
        scss.write_text(".oe_legacy { color: #ff0000 !important; }\n", encoding="utf-8")
        res = evaluate_post_tool(
            {"toolCall": {"name": "write_file", "args": {"Path": str(scss)}}},
            repo_root=REPO_ROOT,
        )
        assert "overwriteResult" in res
        assert "SCSS-STD-001" in res["overwriteResult"]
        assert "SCSS-STD-002" in res["overwriteResult"]
        assert "SCSS-STD-004" in res["overwriteResult"]
    finally:
        import shutil

        shutil.rmtree(addon, ignore_errors=True)

    # stop_gate must NOT let unrelated open circuit bypass unresolved debug session.
    hdir = tmp_path / ".harness"
    (hdir / "debug").mkdir(parents=True)
    (hdir / "circuit_state.json").write_text(
        json.dumps({"workspace": {"status": "CIRCUIT_OPEN", "scope_key": "workspace"}}),
        encoding="utf-8",
    )
    (hdir / "debug" / "BUG-1.json").write_text(
        json.dumps({"bug_id": "BUG-1", "module": "demo", "status": "OPEN"}),
        encoding="utf-8",
    )
    stop_res = evaluate_stop_gate({}, repo_root=tmp_path)
    assert stop_res.get("decision") == "block"

    # anti_gaming accepts with self.assertRaises(...) and with pytest.raises(...)
    ut = tmp_path / "unit_ag"
    (ut / "tests").mkdir(parents=True)
    (ut / "tests" / "test_exc.py").write_text(
        "import pytest\n\n"
        "def test_unittest_raises(self):\n"
        "    with self.assertRaises(ValueError):\n"
        "        raise ValueError('boom')\n\n"
        "def test_pytest_raises():\n"
        "    with pytest.raises(RuntimeError):\n"
        "        raise RuntimeError('boom')\n",
        encoding="utf-8",
    )
    assert check_unit_anti_gaming(ut) == []


def test_wave2_verify_fast_waivers_and_agent_readonly_verify(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """run_static_gates runs verify-fast; waivers enforced; agent verify read-only."""
    addon = scaffold_module(
        "wave2_demo",
        tier="custom",
        target_root=tmp_path / "02_modules" / "custom",
        repo_root=REPO_ROOT,
    )
    model_f = addon / "models" / "wave2_demo.py"
    base_src = model_f.read_text(encoding="utf-8")
    model_f.write_text(
        base_src + "\n    def boom(self):\n        # sudo: legacy\n        "
        "return self.sudo().search([])\n",
        encoding="utf-8",
    )
    viols = check_single_addon(addon, repo_root=tmp_path)
    assert any(v.rule_id == "ODOO19-SEC-002" for v in viols)

    dec = append_decision(
        tmp_path,
        addon.name,
        DecisionInput(waiver_kind="sudo", reason="Approved", approved_by="reviewer"),
    )
    model_f.write_text(
        base_src
        + f"\n    def ok(self):\n        # WAIVER(sudo): {dec['decision_id']}\n"
        + "        return self.sudo().search([])\n",
        encoding="utf-8",
    )
    viols_ok = check_single_addon(addon, repo_root=tmp_path)
    assert not any(v.rule_id == "ODOO19-SEC-002" for v in viols_ok)

    # verify-fast validates # WAIVER(sudo) against tmp_path decisions.jsonl and
    # runs cleanly inside run_static_gates.
    hyg = _load_mod("_s1_hyg", "harness/plugins/odoo-stack/checks/hygiene.py")
    assert hyg.scan_hygiene_file(tmp_path, addon.name, model_f) == []

    model_f.write_text(base_src, encoding="utf-8")
    vf_res = run_static_gates(
        [addon], repo_root=REPO_ROOT, only_gates={"verify-fast"}
    )
    assert vf_res and vf_res[0].name == "verify-fast"
    assert vf_res[0].passed is True

    (addon / "tests" / "test_bad_hyg.py").write_text(
        "import importlib\n\ndef test_x():\n    assert importlib is not None\n",
        encoding="utf-8",
    )
    vf_fail = run_static_gates(
        [addon], repo_root=REPO_ROOT, only_gates={"verify-fast"}
    )
    assert vf_fail[0].passed is False and "CODE-HYG-002" in vf_fail[0].stdout

    # Worker agent read-only verify refuses --with-runtime and writes zero artifacts.
    monkeypatch.setenv("ODOO_HARNESS_AGENT", "1")
    monkeypatch.chdir(REPO_ROOT)
    assert cli_main(["verify", "anniversary_remind", "--with-runtime"]) == 2
    ev_dir = REPO_ROOT / ".harness" / "evidence"
    before = set(ev_dir.glob("*")) if ev_dir.is_dir() else set()
    feat_p = REPO_ROOT / "docs" / "06_project" / "features.json"
    feat_before = feat_p.read_bytes() if feat_p.is_file() else b""
    _ = cli_main(["verify", "anniversary_remind", "--scoped", "--format", "json"])
    after = set(ev_dir.glob("*")) if ev_dir.is_dir() else set()
    feat_after = feat_p.read_bytes() if feat_p.is_file() else b""
    assert before == after
    assert feat_before == feat_after


def test_wave3_third_party_ignore_edition_i18n_ui_installer_and_context(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """Verify Wave 3 third-party ignore, edition, i18n parser, UI rules, installer."""
    discovered = {p.name for p in discover_addon_dirs([], repo_root=REPO_ROOT)}
    assert "base_account_budget" not in discovered
    assert "base_accounting_kit" not in discovered

    combined = load_combined_index(REPO_ROOT)
    assert combined is not None
    if (REPO_ROOT / "02_modules" / "apps" / "base_accounting_kit").is_dir():
        assert "base_accounting_kit" in combined

    monkeypatch.delenv("ODOO_EDITION", raising=False)
    assert (
        get_effective_edition(
            cfg={
                "odoo": {"edition": "community"},
                "plugins": {"odoo_stack": {"edition": "enterprise"}},
            }
        )
        == "enterprise"
    )

    # Installer copies default enabled plugins & projects .agents/skills/
    dst = tmp_path / "consumer"
    rep = install_or_update(REPO_ROOT, dst, opts=InstallOptions(mode="merge"))
    assert rep.ok is True
    assert (dst / "harness" / "plugins" / "odoo-stack" / "plugin.json").is_file()
    assert (dst / ".agents" / "skills" / "agentic-state-output" / "SKILL.md").is_file()

    # run_command_parser handles allow_unit_arg + mutating_paths (odoo-i18n)
    from harness.core.plugin_loader import Plugin

    i18n_dir = REPO_ROOT / "harness" / "plugins" / "odoo-i18n"
    odoo_dir = REPO_ROOT / "harness" / "plugins" / "odoo-stack"
    i18n_plugin = Plugin(
        plugin_id="odoo-i18n",
        plugin_dir=i18n_dir,
        manifest=json.loads((i18n_dir / "plugin.json").read_text(encoding="utf-8")),
    )
    odoo_plugin = Plugin(
        plugin_id="odoo-stack",
        plugin_dir=odoo_dir,
        manifest=json.loads((odoo_dir / "plugin.json").read_text(encoding="utf-8")),
    )
    env_i18n = GuardEnv(
        tmp_path,
        [odoo_plugin, i18n_plugin],
        {"hitl": {"allow_uv_run_prefix": True, "agent_allowed_commands": []}},
        {"fsm_active": True, "state": "AADR04_EXEC_LOOP", "locked_target_unit": "my_m"},
    )
    (tmp_path / "02_modules" / "custom" / "my_m" / "i18n").mkdir(parents=True)
    (tmp_path / "02_modules" / "custom" / "my_m" / "__manifest__.py").write_text(
        "{'name': 'M', 'depends': ['base']}\n", encoding="utf-8"
    )
    po_rel = "02_modules/custom/my_m/i18n/vi.po"
    (tmp_path / po_rel).write_text('msgid "a"\nmsgstr "b"\n', encoding="utf-8")
    attrs, cmd_err = build_command_resource_attrs("odoo-harness i18n sync my_m", env_i18n)
    assert cmd_err is None and attrs["is_allowed_cli_cmd"] is True
    assert attrs["is_scoped_mutating_cmd"] is True
    assert attrs["in_effective_write_scope"] is True
    assert attrs["paths_all_allowlisted"] is True and attrs["unit"] == "my_m"
    bad_attrs, bad_err = build_command_resource_attrs(
        f"odoo-harness i18n sync my_m {po_rel}", env_i18n
    )
    assert bad_err is not None and bad_attrs["is_allowed_cli_cmd"] is False

    # UI XML rules 001..009 and SCSS rules (--o-mod-*, hex ban, .css)
    ui_xml = _load_mod(
        "_s1_ui_xml", "harness/plugins/odoo-stack/checks/ui_rules_xml.py"
    )
    bad_xml = tmp_path / "bad_view.xml"
    bad_xml.write_text(
        '<odoo><record id="v1" model="ir.ui.view"><field name="model">x.y</field>'
        '<field name="arch" type="xml"><form><field name="a"/>'
        '<header><field name="state" widget="statusbar"/>'
        '<button name="go" type="object"/></header>'
        '<sheet><notebook><page name="p"/></notebook><group col="bad">'
        '<group><field name="a"/></group><field name="b"/></group></sheet></form>'
        '<kanban><templates/></kanban>'
        '<search><group/><field name="a"/></search>'
        '<xpath expr="//field[@string=\'Name\']" position="after"/>'
        "</field></record></odoo>\n",
        encoding="utf-8",
    )
    x_ids = {v["rule_id"] for v in ui_xml.scan_xml_file(tmp_path, "my_m", bad_xml, {})}
    assert {
        "XML-LAYOUT-001",
        "XML-LAYOUT-002",
        "XML-LAYOUT-003",
        "XML-LAYOUT-004",
        "XML-LAYOUT-007",
        "XML-LAYOUT-008",
        "XML-LAYOUT-009",
    } <= x_ids

    ui_scss = _load_mod(
        "_s1_ui_scss", "harness/plugins/odoo-stack/checks/ui_rules_scss.py"
    )
    css_f = tmp_path / "static" / "src" / "app.css"
    css_f.parent.mkdir(parents=True)
    css_f.write_text(
        ".o_my_m_box { --o-my-m-gap: 4px; color: #123456; }\n", encoding="utf-8"
    )
    s_viols = ui_scss.scan_scss_file(tmp_path, "my_m", css_f)
    assert len(s_viols) == 1 and "hex" in s_viols[0]["message"].lower()

    # reconcile_skills never leaks parent repo commit when 01_base/.git absent
    rec_mod = _load_mod(
        "_s1_rec", "harness/plugins/odoo-stack/scripts/reconcile_skills.py"
    )
    rep = rec_mod.reconcile_skills(REPO_ROOT, series="19.0", require_sources=False)
    assert rep["status"] == "PASS"
    rev = rep["source_identities"]["odoo_source_revision"]
    if (REPO_ROOT / "01_base" / "community" / ".git").exists():
        parent_head = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        assert re.fullmatch(r"[0-9a-f]{40}", rev)
        assert rev != parent_head
    else:
        assert rev.startswith("tree:")

    nogit_root = tmp_path / "rec_nogit"
    nogit_rel = nogit_root / "01_base" / "community" / "odoo" / "release.py"
    nogit_rel.parent.mkdir(parents=True)
    nogit_rel.write_text("version_info = (19, 0, 0, 'final', 0, '')\n", encoding="utf-8")
    nogit_sources = rec_mod._load_sources(nogit_root, "19.0", require_all=False)
    assert nogit_sources.identities["odoo_source_revision"].startswith("tree:")

    # context_packer reads canonical docs/02_specs/<unit>/<unit>.md & approval_lock.json
    ctx = pack_module_context("anniversary_remind", REPO_ROOT)
    assert ctx["spec"]["exists"] is True
    assert ctx["spec"]["approved_lock"] is True
    assert ctx["spec"]["path"].endswith("anniversary_remind/anniversary_remind.md")
