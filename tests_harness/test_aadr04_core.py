"""Tests for T-022a Core AADR-04 anti_gaming, loc_budget, static_gate, and post_edit_lint."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from harness.core.checks.anti_gaming import check_unit_anti_gaming
from harness.core.checks.loc_budget import check_worktree_loc_budget
from harness.core.plugin_loader import scan_core_imports
from harness.core.validate_contract import load_schema_registry, validate_artifact
from harness.hooks.post_edit_lint import evaluate_post_tool

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_core_modules_preserve_plug002_isolation() -> None:
    """PLUG-002: harness/core and harness/hooks have zero odoo or harness.plugins.* imports."""
    assert scan_core_imports(REPO_ROOT) == []


def test_ac14_core_test_gaming_001_and_003(tmp_path: Path) -> None:
    """AADR-04:AC-14: Ban tautological assertions, empty bodies, relative repro imports, and golden reads."""
    unit = tmp_path / "pkg"
    (unit / "domain").mkdir(parents=True)
    (unit / "tests").mkdir(parents=True)
    (unit / "tests" / "golden").mkdir(parents=True)
    (unit / "tests" / "golden" / "g1.json").write_text("{}\n", encoding="utf-8", newline="\n")

    # Good code & test passes
    (unit / "domain" / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8", newline="\n")
    (unit / "tests" / "test_ok.py").write_text(
        "from domain.calc import add\n\n"
        "def test_add_real() -> None:\n"
        "    assert add(2, 3) == 5\n",
        encoding="utf-8",
        newline="\n",
    )
    assert check_unit_anti_gaming(unit) == []

    # 1. Production file reading tests/golden -> TEST-GAMING-001
    (unit / "domain" / "cheat.py").write_text("def peek():\n    return open('tests/golden/g1.json').read()\n", encoding="utf-8", newline="\n")
    v1 = check_unit_anti_gaming(unit)
    assert any(v["rule_id"] == "TEST-GAMING-001" for v in v1)
    (unit / "domain" / "cheat.py").unlink()

    # 2. Tautological & empty & assertionless bodies + relative repro import -> TEST-GAMING-003
    (unit / "tests" / "test_bug_01.py").write_text(
        "from . import test_ok\n\n"
        "def test_taut() -> None:\n"
        "    assert 1 == 1\n\n"
        "def test_empty() -> None:\n"
        "    pass\n\n"
        "def test_trivial_fail() -> None:\n"
        "    assert False\n",
        encoding="utf-8",
        newline="\n",
    )
    v3 = check_unit_anti_gaming(unit, repro_globs=("tests/test_bug_*.py",), in_debug_gate=True)
    msgs = "\n".join(v["message"] for v in v3 if v["rule_id"] == "TEST-GAMING-003")
    assert "relative" in msgs.lower() and "tautological" in msgs.lower() and "empty" in msgs.lower() and "trivial fail" in msgs.lower()


def test_ac15_check_loc_update_vs_new_budgets(tmp_path: Path) -> None:
    """AADR-04:AC-15: update > 1000 SLOC fails; new up to 4000 SLOC passes."""
    root = tmp_path / "repo"
    unit = root / "02_modules" / "custom" / "m_loc"
    unit.mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=root, check=True)
    (unit / "__init__.py").write_text("# init\n", encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "base"], cwd=root, check=True, capture_output=True)
    base_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True).stdout.strip()

    # Write 1100 source lines in domain/big.py
    lines = ["def fn(x: int) -> int:", "    y = x + 1"] + [f"    y += {i}" for i in range(1, 1100)] + ["    return y"]
    (unit / "big.py").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    r_upd = check_worktree_loc_budget(root, "02_modules/custom/m_loc", base_sha=base_sha, lifecycle_mode="update")
    assert r_upd["status"] == "FAIL" and r_upd["exit_code"] == 1 and r_upd["added_loc"] > 1000

    r_new = check_worktree_loc_budget(root, "02_modules/custom/m_loc", base_sha=base_sha, lifecycle_mode="new")
    assert r_new["status"] == "PASS" and r_new["exit_code"] == 0 and r_new["added_loc"] <= 4000


def test_ac12_post_edit_lint_emits_schema_valid_static_gate(tmp_path: Path) -> None:
    """AADR-04:AC-12: post_edit_lint emits post_edit static_gate.json validating static_gate.v1.json (nullable dep_manifest_sha256)."""
    import shutil

    reg = load_schema_registry(REPO_ROOT)
    root = tmp_path / "repo"
    src = root / "src" / "pkg"
    src.mkdir(parents=True)
    shutil.copy2(REPO_ROOT / ".ruff.toml", root / ".ruff.toml")
    f = src / "logic.py"
    f.write_text("def ok(x: int) -> int:\n    return x\n", encoding="utf-8", newline="\n")

    res = evaluate_post_tool(
        {
            "task_id": "T-901",
            "target_unit": "pkg",
            "target_unit_path": "src/pkg",
            "toolCall": {"name": "write_file", "args": {"Path": str(f)}},
        },
        repo_root=root,
    )
    assert res == {}
    sg_path = root / ".harness" / "runs" / "T-901" / "static_gate.json"
    assert sg_path.is_file()
    sg = json.loads(sg_path.read_text(encoding="utf-8"))
    assert sg["stage"] == "post_edit" and sg["commit_sha"] is None and sg["dep_manifest_sha256"] is None
    assert validate_artifact(reg["static_gate"], sg) == []
