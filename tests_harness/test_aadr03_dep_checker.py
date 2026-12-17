"""Tests for AADR-03 Core Boundary, Dep DAG, Layering, Footprint & DEP-001..009."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from harness.core.decisions_store import DecisionInput, append_decision
from harness.core.plugin_loader import load_enabled_plugins
from harness.core.validate_contract import load_schema_registry, validate_artifact
from harness.hooks.pre_tool_guard import evaluate_pre_tool

REPO_ROOT = Path(__file__).resolve().parents[1]
DEP_PKG_DIR = REPO_ROOT / "harness" / "plugins" / "odoo-stack" / "dep_pkg"


def _load_dep(name: str) -> Any:
    pkg_name = "_aadr03_dep_pkg"
    if pkg_name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            pkg_name,
            DEP_PKG_DIR / "__init__.py",
            submodule_search_locations=[str(DEP_PKG_DIR)],
        )
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[pkg_name] = mod
        spec.loader.exec_module(mod)
    if name == "__init__":
        return sys.modules[pkg_name]
    full = f"{pkg_name}.{name}"
    if full not in sys.modules:
        spec = importlib.util.spec_from_file_location(full, DEP_PKG_DIR / f"{name}.py")
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full] = mod
        spec.loader.exec_module(mod)
    return sys.modules[full]


def _sha256_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _seed_dep_repo(root: Path, unit: str, *, tier: str = "custom", depends: list[str] | None = None, allowed_depends: list[str] | None = None, module_role: str = "feature", models_py: str | None = None, ext_deps: dict[str, list[str]] | None = None) -> Path:
    (root / "01_base" / "community" / "odoo").mkdir(parents=True, exist_ok=True)
    (root / "01_base" / "community" / "odoo" / "release.py").write_text("version_info = (19, 0, 0, 'final', 0, '')\n", encoding="utf-8", newline="\n")
    (root / "01_base" / "community" / "addons" / "base").mkdir(parents=True, exist_ok=True)
    (root / "01_base" / "community" / "addons" / "base" / "__manifest__.py").write_text("{'name': 'Base', 'depends': []}\n", encoding="utf-8", newline="\n")
    (root / "01_base" / "community" / "addons" / "sale" / "models").mkdir(parents=True, exist_ok=True)
    (root / "01_base" / "community" / "addons" / "sale" / "__manifest__.py").write_text("{'name': 'Sale', 'depends': ['base']}\n", encoding="utf-8", newline="\n")
    (root / "01_base" / "community" / "addons" / "sale" / "models" / "sale_order.py").write_text("class SaleOrder:\n    _name = 'sale.order'\n", encoding="utf-8", newline="\n")
    (root / "docs" / "00_raw_inputs").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "00_raw_inputs" / "brief.md").write_text("# Brief\n", encoding="utf-8", newline="\n")

    (root / "harness" / "plugins" / "odoo-stack").mkdir(parents=True, exist_ok=True)
    (root / "harness" / "plugins" / "odoo-stack" / "approved_dependencies.json").write_text(
        json.dumps({"schema_version": 1, "approved_by": "phancaoquy", "python_packages": [{"name": "openpyxl", "specifier": "==3.1.5", "decision_id": "DEC-2026-001"}], "bin_packages": [{"name": "wkhtmltopdf", "decision_id": "DEC-2026-002"}]}, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    addon = root / "02_modules" / tier / unit
    (addon / "models").mkdir(parents=True, exist_ok=True)
    deps = depends if depends is not None else ["sale"]
    manifest = {
        "name": unit,
        "version": "19.0.1.0.0",
        "license": "LGPL-3",
        "depends": deps,
        "external_dependencies": ext_deps or {"python": [], "bin": []},
        "data": [],
    }
    (addon / "__manifest__.py").write_text(repr(manifest) + "\n", encoding="utf-8", newline="\n")
    (addon / "__init__.py").write_text("from . import models\n", encoding="utf-8", newline="\n")
    (addon / "models" / "__init__.py").write_text("from . import main\n", encoding="utf-8", newline="\n")
    (addon / "models" / "main.py").write_text(
        models_py
        or (
            "from odoo import fields, models\n"
            "class SaleOrder(models.Model):\n"
            "    _inherit = 'sale.order'\n"
            "    x_note = fields.Char()\n"
        ),
        encoding="utf-8",
        newline="\n",
    )

    sdir = root / "docs" / "02_specs" / unit
    sdir.mkdir(parents=True, exist_ok=True)
    ac = {
        "schema_version": 1,
        "task_id": "T-101",
        "target_unit": unit,
        "lifecycle_mode": "new",
        "work_kind": "workflow",
        "verification_tier": "standard",
        "stack_extensions": {
            "odoo_stack": {
                "ui_tier": "none",
                "module_role": module_role,
                "allowed_depends": allowed_depends if allowed_depends is not None else list(deps),
            }
        },
        "acs": [],
    }
    (sdir / "ac_contract.json").write_text(json.dumps(ac, indent=2) + "\n", encoding="utf-8", newline="\n")
    (sdir / "approval_lock.json").write_text(
        json.dumps({"schema_version": 1, "target_unit": unit, "task_id": "T-101", "approved_by": "phancaoquy", "ac_contract_sha256": _sha256_file(sdir / "ac_contract.json"), "qa_pre_tdd_sha256": None, "artifact_hashes": {}}, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    _load_dep("base_integrity").init_base(root)
    return addon


def test_plugin_manifest_registers_aadr03_hooks_and_schemas() -> None:
    """T-004a registers approved_dependencies schema, AADR-03/OuterFence/EndOfTask hooks, and check-deps CLI."""
    plugins = load_enabled_plugins(REPO_ROOT)
    reg = load_schema_registry(REPO_ROOT, plugins)
    assert "approved_dependencies" in reg and "dep_manifest" in reg
    odoo_p = next(p for p in plugins if p.plugin_id == "odoo-stack")
    events = {h["event"] for h in odoo_p.manifest.get("hook_handlers", [])}
    assert {"AADR-03", "OuterFence", "EndOfTask"} <= events
    cmds = {c["subcommand"] for c in odoo_p.manifest.get("cli_commands", [])}
    assert {"check-deps", "init-base"} <= cmds


def test_ac01_ac02_ac07_ac08_clean_base_integrity_determinism_and_parse_err(tmp_path: Path) -> None:
    """AADR-03:AC-01/02/07/08: Valid dep_manifest passes schema + idempotency; 01_base edit -> DEP-001; syntax error -> exit 2."""
    runner = _load_dep("runner")
    reg = load_schema_registry(REPO_ROOT)
    root = tmp_path / "repo"
    addon = _seed_dep_repo(root, "sale_custom_x")

    r1 = runner.check_deps(root, "sale_custom_x", task_id="T-101", end_of_task=True, write_artifact=True)
    r2 = runner.check_deps(root, "sale_custom_x", task_id="T-101", end_of_task=True)
    assert r1["exit_code"] == 0 and r1["status"] == "PASS"
    assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)
    emitted = json.loads((root / ".harness" / "runs" / "T-101" / "dep_manifest.json").read_text(encoding="utf-8"))
    assert validate_artifact(reg["dep_manifest"], emitted) == []

    # AC-02: Tamper/add untracked file in 01_base/community -> DEP-001 FAIL
    (root / "01_base" / "community" / "tamper.txt").write_text("bad\n", encoding="utf-8", newline="\n")
    r_tamper = runner.check_deps(root, "sale_custom_x", task_id="T-101")
    assert r_tamper["exit_code"] == 1
    assert any(v["rule_id"] == "DEP-001" for v in r_tamper["violations"])
    assert r_tamper["stack_extensions"]["odoo_stack"]["core_modified_files"]
    (root / "01_base" / "community" / "tamper.txt").unlink()

    # AC-08: Malformed __manifest__.py -> exit 2 without writing dep_manifest.json
    (addon / "__manifest__.py").write_text("{'name': 'broken'\n", encoding="utf-8", newline="\n")
    r_bad = runner.check_deps(root, "sale_custom_x", task_id="T-bad")
    assert r_bad["exit_code"] == 2
    assert not (root / ".harness" / "runs" / "T-bad" / "dep_manifest.json").exists()


def test_end_of_task_manifest_uses_shared_run_dir_from_linked_worktree(tmp_path: Path) -> None:
    """EndOfTask writes dependency evidence where Full Tier reads it for linked worktrees."""
    runner = _load_dep("runner")
    root = tmp_path / "repo"
    root.mkdir()
    (root / "seed.txt").write_text("seed\n", encoding="utf-8")

    def git(cwd: Path, *args: str) -> None:
        proc = subprocess.run(["git", *args], cwd=cwd, check=False, capture_output=True, text=True, timeout=20)
        assert proc.returncode == 0, proc.stderr

    hooks = tmp_path / "empty-hooks"
    hooks.mkdir()
    git(root, "init", "-b", "main")
    git(root, "config", "user.email", "test@example.com")
    git(root, "config", "user.name", "Test")
    git(root, "config", "core.hooksPath", str(hooks))
    git(root, "add", "-A")
    git(root, "commit", "-m", "seed dependency test repo")
    worktree = root / ".worktrees" / "T-linked"
    worktree.parent.mkdir(parents=True)
    git(root, "worktree", "add", "-b", "fsm/T-linked", str(worktree))

    result = {"task_id": "T-linked", "status": "PASS", "exit_code": 0}
    artifact = runner._write_dep_manifest(worktree, "T-linked", result)
    artifact = root / ".harness" / "runs" / "T-linked" / "dep_manifest.json"
    assert artifact.is_file()
    assert json.loads(artifact.read_text(encoding="utf-8")) == {"task_id": "T-linked", "status": "PASS"}
    assert not (worktree / ".harness" / "runs" / "T-linked" / "dep_manifest.json").exists()


def test_ac03_ac04_ac05_ac06_cycles_apps_custom_ext_deps_and_pretool(tmp_path: Path) -> None:
    """AADR-03:AC-03/04/05/06: Cycles (DEP-002), apps->custom (DEP-003), unapproved ext deps (DEP-004), pre_tool_guard deny."""
    runner = _load_dep("runner")
    root = tmp_path / "repo"
    addon_a = _seed_dep_repo(root, "mod_a", tier="apps", depends=["mod_b"], allowed_depends=["mod_b"], module_role="core", models_py="from odoo import models\nclass A(models.Model):\n    _name = 'x.a'\n")
    _seed_dep_repo(root, "mod_b", tier="custom", depends=["mod_a"], allowed_depends=["mod_a"], module_role="core", models_py="from odoo import fields, models\nclass B(models.Model):\n    _inherit = 'x.a'\n    f = fields.Char()\n")

    r_cyc = runner.check_deps(root, "mod_a")
    assert r_cyc["exit_code"] == 1
    assert any(v["rule_id"] == "DEP-002" for v in r_cyc["violations"]) and r_cyc["circular_dependencies"]
    assert any(v["rule_id"] == "DEP-003" for v in r_cyc["violations"])

    # AC-05: Unapproved python/bin external_dependencies -> DEP-004
    _write_manifest_deps = addon_a / "__manifest__.py"
    _write_manifest_deps.write_text("{'name': 'mod_a', 'depends': ['base'], 'external_dependencies': {'python': ['unapproved_pkg'], 'bin': ['unapproved_bin']}}\n", encoding="utf-8", newline="\n")
    r_ext = runner.check_deps(root, "mod_a")
    assert r_ext["exit_code"] == 1
    assert any(v["rule_id"] == "DEP-004" for v in r_ext["violations"])
    assert set(r_ext["stack_extensions"]["odoo_stack"]["unapproved_packages_detected"]) == {"unapproved_pkg", "unapproved_bin"}

    # AC-06: pre_tool_guard denies agent write to approved_dependencies.json
    deny = evaluate_pre_tool(
        {"toolCall": {"name": "write_file", "args": {"Path": "harness/plugins/odoo-stack/approved_dependencies.json", "Content": "{}"}}},
        repo_root=REPO_ROOT,
        enforce_cedar=True,
    )
    assert deny["decision"] == "deny"


def test_ac09_ac10_ac11_ac12_layering_coupling_redundant_and_subset_lock(tmp_path: Path) -> None:
    """AADR-03:AC-09/10/11/12: Layering DEP-006, env[] DEP-007, End-of-Task DEP-008 + waiver, subset DEP-009."""
    runner = _load_dep("runner")
    root = tmp_path / "repo"
    _seed_dep_repo(root, "feat_core_dep", tier="custom", depends=["base"], allowed_depends=["base"], module_role="feature", models_py="from odoo import fields, models\nclass F0(models.Model):\n    _name = 'x.f0'\n    n = fields.Char()\n")
    _seed_dep_repo(root, "feat_two", tier="custom", depends=["feat_core_dep"], allowed_depends=["feat_core_dep"], module_role="feature", models_py="from odoo import fields, models\nclass F2(models.Model):\n    _inherit = 'x.f0'\n    x = fields.Char()\n    def f(self):\n        return self.env['x.missing']\n")

    res = runner.check_deps(root, "feat_two", end_of_task=True)
    rules = {v["rule_id"] for v in res["violations"]}
    assert "DEP-006" in rules and res["layer_violations"]
    assert "DEP-007" in rules and res["hidden_coupling_violations"]

    # AC-11 & AC-12: Redundant depends in EndOfTask fails DEP-008 until DEC waiver matches scope_target == D; subset depends <= allowed_depends passes DEP-009
    root2 = tmp_path / "repo2"
    addon2 = _seed_dep_repo(
        root2, "feat_clean", tier="custom",
        depends=["sale", "base"], allowed_depends=["sale", "base", "mail"], module_role="feature",
        models_py="from odoo import fields, models\nclass S(models.Model):\n    _name = 'x.only'\n    n = fields.Char()\n",
    )
    r_red = runner.check_deps(root2, "feat_clean", end_of_task=True)
    rules2 = {v["rule_id"] for v in r_red["violations"]}
    assert "DEP-008" in rules2 and "DEP-009" not in rules2

    # Fix 'base' shortcut & test empty footprint of 'sale' + waiver target matching
    (addon2 / "__manifest__.py").write_text("{'name': 'feat_clean', 'depends': ['sale']}\n", encoding="utf-8", newline="\n")
    assert any(v["rule_id"] == "DEP-008" for v in runner.check_deps(root2, "feat_clean", end_of_task=True)["violations"])

    # Mismatched scope_target waiver still fails DEP-008
    append_decision(root2, "feat_clean", DecisionInput(waiver_kind="side-effect-dep", reason="Other addon", approved_by="alice", scope_target="mail"))
    assert any(v["rule_id"] == "DEP-008" for v in runner.check_deps(root2, "feat_clean", end_of_task=True)["violations"])

    # Matching scope_target == 'sale' clears DEP-008 cleanly
    append_decision(root2, "feat_clean", DecisionInput(waiver_kind="side-effect-dep", reason="Side-effect dep", approved_by="alice", scope_target="sale"))
    r_waived = runner.check_deps(root2, "feat_clean", end_of_task=True)
    assert r_waived["exit_code"] == 0, r_waived["violations"]

    # Adding unauthorized addon outside allowed_depends -> DEP-009
    (addon2 / "__manifest__.py").write_text("{'name': 'feat_clean', 'depends': ['sale', 'stock']}\n", encoding="utf-8", newline="\n")
    r_drift = runner.check_deps(root2, "feat_clean")
    assert any(v["rule_id"] == "DEP-009" for v in r_drift["violations"])
