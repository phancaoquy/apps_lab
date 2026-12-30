"""Tests for T-005 AADR-04 odoo-stack VerifyFast checks (AC-01..AC-06, AC-10 pre-seal, AC-13)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from harness.core.adapters.code_search import CodeSearchDeniedError, ICodeSearch
from harness.core.debug_gate import run_debug_repro
from harness.core.decisions_store import DecisionInput, append_decision
from harness.core.fsm.store import StateStore
from harness.hooks.post_edit_lint import evaluate_post_tool

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_vf():
    p = REPO_ROOT / "harness" / "plugins" / "odoo-stack" / "checks" / "verify_fast.py"
    spec = importlib.util.spec_from_file_location("_test_odoo_verify_fast", str(p))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_addon(tmp_path: Path, name: str = "my_mod") -> tuple[Path, Path]:
    unit = tmp_path / "02_modules" / "custom" / name
    (unit / "models").mkdir(parents=True)
    (unit / "domain").mkdir(parents=True)
    (unit / "tests").mkdir(parents=True)
    (unit / "tests" / "golden").mkdir(parents=True)
    (unit / "__init__.py").write_text("# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).\nfrom . import models\n", encoding="utf-8")
    (unit / "__manifest__.py").write_text("{'name': 'My Mod', 'version': '19.0.1.0.0', 'depends': ['base'], 'license': 'LGPL-3'}\n", encoding="utf-8")
    (unit / "tests" / "golden" / "ac01.json").write_text('{"ok": true}\n', encoding="utf-8")
    return tmp_path, unit


def test_ac01_code_comment_001_and_waiver_rules(tmp_path: Path) -> None:
    """AADR-04:AC-01: Inline notes & bare sudo fail CODE-COMMENT-001; active waiver, TYPE_CHECKING cover & >10L OCA header pass."""
    vf = _load_vf()
    root, unit = _make_addon(tmp_path)
    py = unit / "models" / "sale.py"

    py.write_text("# inline note\nx = 1\n", encoding="utf-8")
    r1 = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod", "edited_path": "02_modules/custom/my_mod/models/sale.py"})
    assert any(v["rule_id"] == "CODE-COMMENT-001" for v in r1["violations"])

    py.write_text("def f(x):\n    return x  # sudo: legacy\n", encoding="utf-8")
    r2 = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod", "edited_path": "02_modules/custom/my_mod/models/sale.py"})
    assert any(v["rule_id"] == "CODE-COMMENT-001" for v in r2["violations"])

    dec = append_decision(
        root,
        "my_mod",
        DecisionInput(
            waiver_kind="sudo",
            reason="System lookup",
            approved_by="@human",
            scope_file="models/sale.py",
        ),
    )
    dec_id = dec["decision_id"]
    header = "\n".join(f"# Copyright 2026 Line {i}" for i in range(1, 13)) + "\n# License LGPL-3.0 or later\n"
    py.write_text(
        header
        + "from typing import TYPE_CHECKING\n"
        + "if TYPE_CHECKING:  # pragma: no cover\n    x = 1\n"
        + f"def ok(a: int) -> int:\n    return a + 1  # WAIVER(sudo): {dec_id}\n",
        encoding="utf-8",
    )
    r3 = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod", "edited_path": "02_modules/custom/my_mod/models/sale.py"})
    assert not [v for v in r3["violations"] if v["rule_id"] == "CODE-COMMENT-001"]


def test_ac02_code_docstring_001(tmp_path: Path) -> None:
    """AADR-04:AC-02: Multi-line or body[1:] docstrings fail; SQL(\"\"\"...\"\"\") & <=88-char single-line pass."""
    vf = _load_vf()
    root, unit = _make_addon(tmp_path)
    py = unit / "models" / "doc.py"

    py.write_text('def f():\n    """Line 1\n    Line 2\n    """\n    return 1\n', encoding="utf-8")
    r1 = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod", "edited_path": "02_modules/custom/my_mod/models/doc.py"})
    assert any(v["rule_id"] == "CODE-DOCSTRING-001" for v in r1["violations"])

    py.write_text('def f():\n    x = 1\n    """pseudo comment"""\n    return x\n', encoding="utf-8")
    r2 = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod", "edited_path": "02_modules/custom/my_mod/models/doc.py"})
    assert any(v["rule_id"] == "CODE-DOCSTRING-001" for v in r2["violations"])

    py.write_text(
        'def calc():\n'
        '    """Compute supplier returns: credit notes and stock moves."""\n'
        '    return SQL("""SELECT id FROM res_partner""")\n',
        encoding="utf-8",
    )
    r3 = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod", "edited_path": "02_modules/custom/my_mod/models/doc.py"})
    assert not [v for v in r3["violations"] if v["rule_id"] == "CODE-DOCSTRING-001"]


def test_ac03_and_ac04_code_hygiene_rules(tmp_path: Path) -> None:
    """AADR-04:AC-03 & AC-04: Disallow .ts/.txt/importlib, untyped domain, uuid4, swallowed exceptions."""
    vf = _load_vf()
    root, unit = _make_addon(tmp_path)
    ts = unit / "static" / "src" / "a.ts"
    ts.parent.mkdir(parents=True)
    ts.write_text("export const x: number = 1;\n", encoding="utf-8")
    notes = unit / "notes.txt"
    notes.write_text("bad\n", encoding="utf-8")
    mod = unit / "models" / "imp.py"
    mod.write_text("import importlib\nmod = importlib.import_module('os')\n", encoding="utf-8")
    dom = unit / "domain" / "pure.py"
    dom.write_text(
        "import uuid\nfrom contextlib import suppress\n"
        "def bad(a):\n    with suppress(Exception):\n        return uuid.uuid4()\n"
        "    try:\n        return 1\n    except Exception:\n        pass\n",
        encoding="utf-8",
    )
    res = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod"})
    ids = {v["rule_id"] for v in res["violations"]}
    assert any(r.startswith("CODE-HYG") for r in ids)
    assert res["exit_code"] == 1


def test_ac05_and_ac06_odoo_test_gaming_001(tmp_path: Path) -> None:
    """AADR-04:AC-05 & AC-06: Block odoo.addons/self mocking, golden open, getframe/gc; allow requests.post mock."""
    vf = _load_vf()
    root, unit = _make_addon(tmp_path)

    (unit / "tests" / "test_bad_mock.py").write_text(
        "from unittest.mock import patch\n"
        "@patch('odoo.addons.my_mod.models.x.func')\n"
        "def test_bad(m):\n    assert m is not None\n",
        encoding="utf-8",
    )
    r1 = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod", "edited_path": "02_modules/custom/my_mod/tests/test_bad_mock.py"})
    assert any(v["rule_id"] == "TEST-GAMING-001" for v in r1["violations"])

    (unit / "tests" / "test_good_mock.py").write_text(
        "from unittest.mock import patch\n"
        "@patch('requests.post')\n"
        "def test_ext(m):\n    assert m is not None\n",
        encoding="utf-8",
    )
    r_ok = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod", "edited_path": "02_modules/custom/my_mod/tests/test_good_mock.py"})
    assert not [v for v in r_ok["violations"] if v["rule_id"] == "TEST-GAMING-001"]

    (unit / "tests" / "common.py").write_text(
        "import gc\ndef peek():\n    return gc.get_objects()\n",
        encoding="utf-8",
    )
    r_cmn = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod", "edited_path": "02_modules/custom/my_mod/tests/common.py"})
    assert any(v["rule_id"] == "TEST-GAMING-001" for v in r_cmn["violations"])


def test_ac13_code_stripped_zero_leaked_comments(tmp_path: Path) -> None:
    """AADR-04:AC-13: ICodeSearch strips comments & docstrings cleanly, preserves line numbers, excludes golden/ac."""
    mod = tmp_path / "01_base" / "community" / "addons" / "sale" / "models" / "sale_order.py"
    mod.parent.mkdir(parents=True)
    mod.write_text(
        "# FAKE-LOGIC comment\nclass SaleOrder:\n    \"\"\"SECRET-DOCSTRING\"\"\"\n    name = 'order'\n",
        encoding="utf-8",
    )
    (tmp_path / "02_modules" / "custom" / "x" / "tests" / "golden").mkdir(parents=True)
    (tmp_path / "02_modules" / "custom" / "x" / "tests" / "golden" / "g.json").write_text('{"secret": "FAKE-LOGIC"}\n', encoding="utf-8")

    cs = ICodeSearch(tmp_path)
    out = cs.query({"mode": "code_stripped", "path": "01_base/community/addons/sale/models/sale_order.py"})
    assert "FAKE-LOGIC" not in out["text"] and "SECRET-DOCSTRING" not in out["text"] and "SaleOrder" in out["text"]
    assert out["strip_comments"] is True and out["strip_docstrings"] is True
    try:
        cs.query({"mode": "code_stripped", "path": "02_modules/custom/x/tests/golden/g.json"})
        raise AssertionError("Expected golden path read denial")
    except CodeSearchDeniedError:
        pass
    assert sys.version_info >= (3, 12) and callable(evaluate_post_tool)


def test_ac10_debug_repro_preseal_blocks_hygiene_violations(tmp_path: Path) -> None:
    """AADR-04:AC-10: debug repro pre-seal invokes VerifyFast and keeps debug_gate_state OPEN on comment/docstring violations."""
    import shutil

    root, unit = _make_addon(tmp_path)
    (root / "harness" / "plugins" / "odoo-stack" / "checks").mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "harness" / "config.yaml", root / "harness" / "config.yaml")
    import yaml

    cfg = yaml.safe_load((REPO_ROOT / "harness" / "config.yaml").read_text(encoding="utf-8"))
    for p in cfg.get("enabled_plugins", []):
        if p == "odoo-stack":
            continue
        shutil.copytree(REPO_ROOT / "harness" / "plugins" / p, root / "harness" / "plugins" / p)
    shutil.copytree(REPO_ROOT / "harness" / "plugins" / "odoo-stack", root / "harness" / "plugins" / "odoo-stack", dirs_exist_ok=True)
    (unit / "models" / "calc.py").write_text("def sub(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    repro = unit / "tests" / "test_bug_01.py"
    repro.write_text("from unittest import TestCase\n# inline comment\ndef test_bug_sub():\n    assert 1 == 2\n", encoding="utf-8")
    (root / "docs" / "02_specs" / "my_mod").mkdir(parents=True)
    (root / "docs" / "02_specs" / "my_mod" / "ac_contract.json").write_text(
        json.dumps({"target_unit": "my_mod", "target_unit_path": "02_modules/custom/my_mod", "repro_test_globs": ["tests/test_bug_*.py"]}),
        encoding="utf-8",
    )
    store = StateStore.from_repo(root)
    store.create_task(task_id="T-904", target_unit="my_mod", state="AADR04_DEBUG_GATE", debug_gate_state="OPEN")
    res = run_debug_repro(root, task_id="T-904")
    assert res["exit_code"] == 1 and res["debug_gate_state"] == "OPEN"
    assert store.get_task("T-904")["debug_gate_state"] == "OPEN"
    assert store.get_task("T-904")["repro_test_hashes"] is None


def test_ac07_scss_std_rules(tmp_path: Path) -> None:
    """AADR-04:AC-07: SCSS-STD blocks !important outside print, .oe_custom, and nesting depth > 3."""
    vf = _load_vf()
    root, unit = _make_addon(tmp_path)
    scss = unit / "static" / "src" / "components" / "card" / "card.scss"
    scss.parent.mkdir(parents=True)

    scss.write_text(".oe_custom { color: red !important; }\n", encoding="utf-8")
    r1 = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod", "edited_path": "02_modules/custom/my_mod/static/src/components/card/card.scss"})
    assert {v["rule_id"] for v in r1["violations"]} >= {"SCSS-STD-001", "SCSS-STD-004"}

    scss.write_text(".o_my_mod_a { .b { .c { .d { color: blue; } } } }\n", encoding="utf-8")
    r2 = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod", "edited_path": "02_modules/custom/my_mod/static/src/components/card/card.scss"})
    assert any(v["rule_id"] == "SCSS-STD-005" for v in r2["violations"])

    scss.write_text(
        ".o_my_mod_card {\n  @include media-only(print) { color: black !important; }\n}\n",
        encoding="utf-8",
    )
    r3 = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod", "edited_path": "02_modules/custom/my_mod/static/src/components/card/card.scss"})
    assert r3["exit_code"] == 0 and r3["violations"] == []


def test_ac08_xml_layout_rules_and_hidden_data_views(tmp_path: Path) -> None:
    """AADR-04:AC-08: XML-LAYOUT rejects col=3, kanban-box, positional xpath, and style on xml_only (even in data/); valid forms/search/xpath pass."""
    vf = _load_vf()
    root, unit = _make_addon(tmp_path)
    (root / "docs" / "02_specs" / "my_mod").mkdir(parents=True)
    (root / "docs" / "02_specs" / "my_mod" / "ac_contract.json").write_text(
        json.dumps({"target_unit": "my_mod", "stack_extensions": {"odoo_stack": {"ui_tier": "xml_only"}}}),
        encoding="utf-8",
    )

    hidden_xml = unit / "data" / "sneaky.xml"
    hidden_xml.parent.mkdir(parents=True)
    hidden_xml.write_text(
        '<odoo><record id="v1" model="ir.ui.view"><field name="model">my.mod</field><field name="arch" type="xml">'
        '<form><sheet><group col="3"><field name="name" style="color:red"/></group></sheet></form>'
        "</field></record></odoo>\n",
        encoding="utf-8",
    )
    r1 = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod", "edited_path": "02_modules/custom/my_mod/data/sneaky.xml"})
    assert r1["exit_code"] == 1 and any(v["rule_id"].startswith("XML-LAYOUT") for v in r1["violations"])

    inh_xml = unit / "views" / "inh.xml"
    inh_xml.parent.mkdir(parents=True)
    inh_xml.write_text(
        '<odoo><record id="v2" model="ir.ui.view"><field name="inherit_id" ref="base.view_partner_form"/>'
        '<field name="arch" type="xml"><xpath expr="//group[1]" position="inside"><t t-name="kanban-box"/></xpath></field></record></odoo>\n',
        encoding="utf-8",
    )
    r2 = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod", "edited_path": "02_modules/custom/my_mod/views/inh.xml"})
    assert r2["exit_code"] == 1 and {"XML-LAYOUT-007", "XML-LAYOUT-009"} <= {v["rule_id"] for v in r2["violations"]}

    ok_xml = unit / "views" / "ok.xml"
    ok_xml.write_text(
        '<odoo><record id="my_mod_view_form" model="ir.ui.view"><field name="model">my.mod</field><field name="arch" type="xml">'
        '<form><header><button name="action_ok" type="object" string="OK"/><field name="state" widget="statusbar"/></header>'
        '<sheet><div class="alert alert-info" role="alert">Info</div><field name="company_id" invisible="True"/>'
        '<group><group><field name="name"/></group><group><field name="date"/></group></group>'
        '<notebook><page name="lines" string="Lines"><field name="line_ids"/></page></notebook></sheet></form>'
        '</field></record>'
        '<record id="my_mod_inh" model="ir.ui.view"><field name="inherit_id" ref="base.view_partner_form"/><field name="arch" type="xml">'
        '<xpath expr="//sheet" position="inside"><field name="name"/></xpath></field></record></odoo>\n',
        encoding="utf-8",
    )
    r3 = vf.run_verify_fast({"repo_root": str(root), "target_unit": "my_mod", "edited_path": "02_modules/custom/my_mod/views/ok.xml"})
    assert r3["exit_code"] == 0 and not [v for v in r3["violations"] if v["severity"] == "ERROR"]


def test_ac09_and_t024b_odoo_cedar_pretool_enforcement(tmp_path: Path) -> None:
    """AADR-04:AC-09, AADR-08:AC-13, AADR-04:AC-13: Cedar overlay denies none/missing-design UI writes, manifest version bumps, and 01_base reads."""
    import shutil

    from harness.core.policies.schema_merge import merge_cedar_schemas
    from harness.hooks.pre_tool_guard import evaluate_pre_tool

    root, _unit = _make_addon(tmp_path)
    shutil.copytree(REPO_ROOT / "harness", root / "harness")
    shutil.copytree(REPO_ROOT / ".agents", root / ".agents")
    core_s = json.loads((REPO_ROOT / "harness" / "core" / "policies" / "core.cedarschema.json").read_text(encoding="utf-8"))
    odoo_s = json.loads((REPO_ROOT / "harness" / "plugins" / "odoo-stack" / "policies" / "odoo_stack.cedarschema.json").read_text(encoding="utf-8"))
    merged_s = merge_cedar_schemas(core_s, [odoo_s])
    assert "ui_tier" in merged_s[""]["commonTypes"]["CoreContext"]["attributes"]
    (root / "01_base" / "community" / "addons" / "sale" / "models").mkdir(parents=True)
    (root / "01_base" / "community" / "addons" / "sale" / "models" / "sale_order.py").write_text("class S:\n    pass\n", encoding="utf-8")
    spec_dir = root / "docs" / "02_specs" / "my_mod"
    spec_dir.mkdir(parents=True)
    (spec_dir / "ac_contract.json").write_text(json.dumps({"target_unit": "my_mod", "target_unit_path": "02_modules/custom/my_mod", "stack_extensions": {"odoo_stack": {"ui_tier": "none"}}}), encoding="utf-8")

    ctx = {"fsm_active": True, "state": "AADR04_EXEC_LOOP", "hitl1_locked": True, "locked_target_unit": "my_mod", "task_id": "T-1", "debug_gate_state": "NONE", "active_stage": {"allowed_skills": ["agentic-state-output"]}}
    d_xml = evaluate_pre_tool({"toolCall": {"name": "write_file", "args": {"Path": "02_modules/custom/my_mod/data/v.xml", "Content": '<odoo><record id="v" model="ir.ui.view"/></odoo>'}}}, repo_root=root, enforce_cedar=True, fsm_context=ctx)
    assert d_xml["decision"] == "deny"

    (spec_dir / "ac_contract.json").write_text(json.dumps({"target_unit": "my_mod", "target_unit_path": "02_modules/custom/my_mod", "stack_extensions": {"odoo_stack": {"ui_tier": "owl_scss"}}}), encoding="utf-8")
    d_scss = evaluate_pre_tool({"toolCall": {"name": "write_file", "args": {"Path": "02_modules/custom/my_mod/static/src/a.scss", "Content": ".o_a {}"}}}, repo_root=root, enforce_cedar=True, fsm_context=ctx)
    assert d_scss["decision"] == "deny"

    d_ver = evaluate_pre_tool({"toolCall": {"name": "edit_file", "args": {"Path": "02_modules/custom/my_mod/__manifest__.py", "Target": "'version': '19.0.1.0.0'", "Replacement": "'version': '19.0.2.0.0'"}}}, repo_root=root, enforce_cedar=True, fsm_context=ctx)
    assert d_ver["decision"] == "deny"

    d_base = evaluate_pre_tool({"toolCall": {"name": "read_file", "args": {"Path": "01_base/community/addons/sale/models/sale_order.py"}}}, repo_root=root, enforce_cedar=True, fsm_context=ctx)
    assert d_base["decision"] == "deny"

    (spec_dir / "design_contract.json").write_text("{}", encoding="utf-8")
    ok_scss = evaluate_pre_tool({"toolCall": {"name": "write_file", "args": {"Path": "02_modules/custom/my_mod/static/src/a.scss", "Content": ".o_a {}"}}}, repo_root=root, enforce_cedar=True, fsm_context=ctx)
    assert ok_scss["decision"] == "allow"
