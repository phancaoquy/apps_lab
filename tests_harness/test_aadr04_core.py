"""Tests for T-022a Core AADR-04 anti_gaming, loc_budget, static_gate, and post_edit_lint."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from harness.checks.freeze_lock import collect_frozen_hashes
from harness.core.checks.anti_gaming import check_unit_anti_gaming
from harness.core.checks.loc_budget import check_worktree_loc_budget
from harness.core.debug_gate import get_debug_status, run_debug_repro
from harness.core.fsm.store import StateStore
from harness.core.outer_fence import run_outer_fence, seal_static_gate_post_commit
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


def _init_git_repo(tmp_path: Path) -> tuple[Path, Path, str]:
    root = tmp_path / "repo"
    unit = root / "src" / "pkg"
    (unit / "tests").mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=root, check=True)
    (unit / "__init__.py").write_text("", encoding="utf-8", newline="\n")
    (unit / "mod.py").write_text("def sub(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8", newline="\n")
    (root / "README.md").write_text("# hi\n", encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "base"], cwd=root, check=True, capture_output=True)
    base_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True).stdout.strip()
    return root, unit, base_sha


def test_ac10_outer_fence_revert_and_post_commit_seal(tmp_path: Path) -> None:
    """AADR-04:AC-10: Out-of-scope edits trigger TAMPER_ABORT (exit 30) and clean reset; in-scope passes and seals post_commit."""
    root, unit, base_sha = _init_git_repo(tmp_path)
    (root / "README.md").write_text("tampered\n", encoding="utf-8", newline="\n")
    (root / "stray.txt").write_text("evil\n", encoding="utf-8", newline="\n")

    fail = run_outer_fence(root, "T-902", base_sha, "src/pkg")
    assert fail["status"] == "TAMPER_ABORT" and fail["exit_code"] == 30
    assert (root / "README.md").read_text(encoding="utf-8") == "# hi\n"
    assert not (root / "stray.txt").exists()

    (unit / "mod.py").write_text("def sub(a: int, b: int) -> int:\n    return a - b\n", encoding="utf-8", newline="\n")
    ok = run_outer_fence(root, "T-902", base_sha, "src/pkg")
    assert ok["status"] == "PASS" and ok["exit_code"] == 0

    subprocess.run(["git", "add", "src/pkg/mod.py"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "feat: fix"], cwd=root, check=True, capture_output=True)
    w_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True).stdout.strip()
    with pytest.raises(ValueError, match="harness_lock_valid"):
        seal_static_gate_post_commit(root, "T-902", w_sha, "sha256:" + "0" * 64)

    (root / "harness").mkdir(parents=True, exist_ok=True)
    (root / "harness" / "sample.py").write_text("X = 1\n", encoding="utf-8", newline="\n")
    hashes = collect_frozen_hashes(root)
    (root / "HARNESS_LOCK.sha256").write_text(
        "".join(f"{digest}  {rel}\n" for rel, digest in hashes.items()),
        encoding="utf-8",
        newline="\n",
    )
    sg_path = seal_static_gate_post_commit(root, "T-902", w_sha, "sha256:" + "0" * 64)
    sg = json.loads(sg_path.read_text(encoding="utf-8"))
    assert sg["stage"] == "post_commit" and sg["commit_sha"] == w_sha and sg["outer_fence_valid"] is True and sg["harness_lock_valid"] is True
    assert validate_artifact(load_schema_registry(REPO_ROOT)["static_gate"], sg) == []


def test_ac11_debug_gate_repro_seals_and_blocks_gaming(tmp_path: Path) -> None:
    """AADR-04:AC-11: debug repro validates anti-gaming & RED failure, seals hashes/nodes, and transitions READY_TO_FIX."""
    root, unit, _ = _init_git_repo(tmp_path)
    store = StateStore.from_repo(root)
    store.create_task(task_id="T-903", target_unit="pkg", state="AADR04_DEBUG_GATE", debug_gate_state="OPEN", worktree_path=".")
    (root / "docs" / "02_specs" / "pkg").mkdir(parents=True)
    (root / "docs" / "02_specs" / "pkg" / "ac_contract.json").write_text(
        json.dumps({"target_unit": "pkg", "target_unit_path": "src/pkg", "repro_test_globs": ["tests/test_bug_*.py"]}),
        encoding="utf-8",
        newline="\n",
    )

    repro = unit / "tests" / "test_bug_01.py"
    repro.write_text("def test_bug_pass():\n    assert 1 + 1 == 2\n", encoding="utf-8", newline="\n")
    assert run_debug_repro(root, task_id="T-903")["exit_code"] == 1
    assert store.get_task("T-903")["debug_gate_state"] == "OPEN"

    repro.write_text("from src.pkg.mod import sub\n\ndef test_bug_sub():\n    assert sub(5, 2) == 3\n", encoding="utf-8", newline="\n")
    sealed = run_debug_repro(root, task_id="T-903")
    assert sealed["exit_code"] == 0 and sealed["debug_gate_state"] == "READY_TO_FIX"
    t = store.get_task("T-903")
    assert t is not None and t["debug_gate_state"] == "READY_TO_FIX"
    assert t["repro_test_hashes"] and t["repro_test_nodes"]
    assert get_debug_status(root, task_id="T-903")["debug_gate_state"] == "READY_TO_FIX"
