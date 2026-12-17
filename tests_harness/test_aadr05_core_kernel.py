"""Tests for T-006 AADR-05 Core Verification Kernel (AC-01, AC-02, AC-04, AC-06, AC-08, AC-11)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from harness.core.plugin_loader import scan_core_imports
from harness.core.validate_contract import load_schema_registry, validate_artifact
from harness.core.verify.full_tier import FullOptions
from harness.core.verify.runner import (
    run_verify_fast,
    run_verify_full,
    validate_aadr05_proved,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _setup_pure_unit(tmp_path: Path, unit: str = "calc_unit") -> tuple[Path, Path, str]:
    root = tmp_path / "repo"
    u = root / "src" / unit
    (u / "domain").mkdir(parents=True)
    (u / "tests" / "golden").mkdir(parents=True)
    (root / "docs" / "02_specs" / unit).mkdir(parents=True)
    (root / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    (u / "__init__.py").write_text("", encoding="utf-8")
    (u / "domain" / "__init__.py").write_text("", encoding="utf-8")
    (u / "domain" / "math_ops.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n\ndef eval_case(payload: dict) -> dict:\n    return {'sum': int(payload['a']) + int(payload['b'])}\n",
        encoding="utf-8",
    )
    (u / "tests" / "test_math.py").write_text(
        "from src.calc_unit.domain.math_ops import add\n\ndef test_add() -> None:\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    (u / "tests" / "golden" / "ac02.json").write_text(
        json.dumps({"cases": [{"case_id": "c1", "input": {"a": 4, "b": 5}, "expected": {"sum": 9}}]}),
        encoding="utf-8",
    )
    contract = {
        "schema_version": 1,
        "target_unit": unit,
        "target_unit_path": f"src/{unit}",
        "ui_probe": {"mode": "backend_only", "entry_target": None},
        "acceptance_criteria": [
            {"ac_id": "AC-01", "type": "unit", "test_node": "tests/test_math.py::test_add"},
            {
                "ac_id": "AC-02",
                "type": "golden_fixture",
                "fixture_path": f"src/{unit}/tests/golden/ac02.json",
                "callable_entrypoint": f"src.{unit}.domain.math_ops:eval_case",
            },
        ],
    }
    (root / "docs" / "02_specs" / unit / "ac_contract.json").write_text(json.dumps(contract, indent=2), encoding="utf-8")
    subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-m", "work"], cwd=root, check=True, capture_output=True)
    w_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True).stdout.strip()
    return root, u, w_sha


def test_ac01_fast_tier_short_circuits_and_is_agent_readonly(tmp_path: Path, monkeypatch) -> None:
    """AADR-05:AC-01: Fast Tier fails fast without Full Tier writes when ODOO_HARNESS_AGENT=1 and emits <=900 char FAIL."""
    root, u, _ = _setup_pure_unit(tmp_path)
    (u / "tests" / "test_math.py").write_text(
        "from src.calc_unit.domain.math_ops import add\n\ndef test_add() -> None:\n    assert add(2, 3) == 999\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ODOO_HARNESS_AGENT", "1")
    res = run_verify_fast(root, "calc_unit", target_unit_path="src/calc_unit", task_id="T-501")
    assert res["status"] == "FAIL" and res["failed_tier"] == "fast" and res["commit_sha"] is None
    assert len(json.dumps(res)) <= 900
    assert not (root / ".harness" / "runs" / "T-501" / "proof_state.json").exists()
    reg = load_schema_registry(REPO_ROOT)
    assert validate_artifact(reg["proof_state"], res) == []
    assert scan_core_imports(REPO_ROOT) == []


def test_ac02_ac04_ac08_full_tier_2x_idempotent_backend_only(tmp_path: Path) -> None:
    """AADR-05:AC-02/AC-04/AC-08: Full Tier proves 2x idempotency, skips UI probe cleanly when backend_only, validates PROVED."""
    root, _u, w_sha = _setup_pure_unit(tmp_path)
    res = run_verify_full(
        root,
        "calc_unit",
        FullOptions(target_unit_path="src/calc_unit", task_id="T-502", commit_sha=w_sha),
    )
    assert res["status"] == "PROVED", res
    assert res["idempotency"] == {"runs_executed": 2, "run_diff_empty": True, "orphaned_dbs": 0}
    assert res["precheck_passed"] is None and res["evidence_dir"] is None and res["media_sha256"] is None
    assert res["quantitative_proof"]["ui_ux_metrics"] is None
    assert res["quantitative_proof"]["golden_fixtures"] == {"datasets_checked": 1, "executed_golden_ac_ids": ["AC-02"], "cell_mismatches": 0}
    assert "tests/test_math.py::test_add" in res["quantitative_proof"]["passed_test_nodes"]
    assert validate_artifact(load_schema_registry(REPO_ROOT)["proof_state"], res) == []
    assert validate_aadr05_proved(root, "calc_unit", res) == []


def test_ac06_ac11_golden_runner_strips_blackbox_and_redacts_expected(tmp_path: Path) -> None:
    """AADR-05:AC-06/AC-11: Stripped golden runner catches mismatch without leaking expected oracle values."""
    root, u, w_sha = _setup_pure_unit(tmp_path)
    (u / "tests" / "golden" / "ac02.json").write_text(
        json.dumps({"cases": [{"case_id": "c1", "input": {"a": 4, "b": 5}, "expected": {"sum": 777777}}]}),
        encoding="utf-8",
    )
    res = run_verify_full(root, "calc_unit", FullOptions(target_unit_path="src/calc_unit", task_id="T-503", commit_sha=w_sha))
    assert res["status"] == "FAIL" and res["failed_tier"] == "full"
    assert res["active_goal"]["rule_id"] == "GOLDEN-MISMATCH"
    assert "777777" not in json.dumps(res)
    assert validate_artifact(load_schema_registry(REPO_ROOT)["proof_state"], res) == []
    assert os.environ.get("ODOO_HARNESS_AGENT") != "1"


def test_property_ac_without_measured_hypothesis_results_cannot_be_proved(tmp_path: Path) -> None:
    root, _unit, w_sha = _setup_pure_unit(tmp_path)
    contract_path = root / "docs" / "02_specs" / "calc_unit" / "ac_contract.json"
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    contract["acceptance_criteria"].append(
        {"ac_id": "AC-03", "type": "property_invariant", "test_node": "tests/test_math.py::test_add"}
    )
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    result = run_verify_full(
        root,
        "calc_unit",
        FullOptions(target_unit_path="src/calc_unit", task_id="T-PROP"),
    )

    assert result["status"] == "FAIL"
    assert result["active_goal"]["rule_id"] == "PROPERTY-EVIDENCE-MISSING"


def test_property_evidence_is_attributed_to_each_locked_node(tmp_path: Path) -> None:
    root, unit, _ = _setup_pure_unit(tmp_path)
    spec = root / "docs" / "02_specs" / "calc_unit" / "ac_contract.json"
    contract = json.loads(spec.read_text(encoding="utf-8"))
    contract["acceptance_criteria"].append({
        "ac_id": "AC-03", "type": "property_invariant", "test_node": "tests/test_math.py::test_identity",
    })
    spec.write_text(json.dumps(contract), encoding="utf-8")
    tests = unit / "tests" / "test_math.py"
    with tests.open("a", encoding="utf-8") as stream:
        stream.write(
            "\nfrom hypothesis import given, strategies as st\n"
            "\n@given(st.integers())\ndef test_identity(value):\n"
            "    assert add(value, 0) == value\n"
        )
    opts = FullOptions(target_unit_path="src/calc_unit", task_id="T-PROP")
    result = run_verify_full(root, "calc_unit", opts)
    assert result["status"] == "PROVED", result
    assert result["quantitative_proof"]["property_invariants"]["executed_property_ac_ids"] == ["AC-03"]
    assert result["quantitative_proof"]["property_invariants"]["examples_tested"] >= 10

    contract["acceptance_criteria"].append({
        "ac_id": "AC-04", "type": "property_invariant", "test_node": "tests/test_math.py::test_add",
    })
    spec.write_text(json.dumps(contract), encoding="utf-8")
    assert run_verify_full(root, "calc_unit", opts)["active_goal"]["rule_id"] == "PROPERTY-EVIDENCE-MISSING"
