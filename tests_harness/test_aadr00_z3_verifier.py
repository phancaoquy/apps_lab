"""Phase 0 AADR-00 S3 verification tests for P-Z3 SMT solver and verify-arch CLI."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import jsonschema
import pytest
import yaml

from harness.core.plugin_loader import scan_core_imports

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_RESULT_SCHEMA = json.loads(
    (REPO_ROOT / "harness" / "plugins" / "verifiers" / "schemas" / "plugin_result.v1.json").read_text(
        encoding="utf-8"
    )
)


def test_p_z3_arch_proves_contracts_bridge_and_policies(tmp_path: Path) -> None:
    from harness.plugins.verifiers.z3_smt import run as z3_run

    out_json = tmp_path / "z3_arch.result.json"
    log_dir = tmp_path / "logs"
    rc = z3_run.main(
        [
            "--mode",
            "arch",
            "--task-id",
            "T-013-ARCH",
            "--log-dir",
            str(log_dir),
            "--output",
            str(out_json),
            "--format",
            "goal",
        ]
    )
    assert rc == 0
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    jsonschema.validate(payload, PLUGIN_RESULT_SCHEMA)
    assert payload["status"] == "PROVED"
    assert payload["exit_code"] == 0
    log_text = (log_dir / "z3_smt.log").read_text(encoding="utf-8")
    assert "state_parity: PROVED" in log_text
    assert "bridge_soundness: PROVED" in log_text
    assert "branch_completeness: PROVED" in log_text
    assert "policy_unsat: UNSAT" in log_text


def test_p_z3_ingests_synthetic_plugin_arch_constraints(tmp_path: Path) -> None:
    from harness.plugins.verifiers.z3_smt.contracts_solver import (
        check_plugin_arch_constraints,
    )

    ok_yaml = tmp_path / "ok_constraints.yaml"
    ok_yaml.write_text(
        yaml.safe_dump(
            {
                "dimensions": {
                    "ui_tier": ["none", "xml_only", "owl_scss"],
                    "required_bump": ["none", "patch", "minor", "major"],
                },
                "rules": [
                    {"when": {"ui_tier": "none"}, "outcome": "skip_ui"},
                    {"when": {"ui_tier": "xml_only"}, "outcome": "run_xml"},
                    {"when": {"ui_tier": "owl_scss"}, "outcome": "run_owl"},
                ],
            }
        ),
        encoding="utf-8",
    )
    assert check_plugin_arch_constraints(ok_yaml) == []

    bad_yaml = tmp_path / "bad_constraints.yaml"
    bad_yaml.write_text(
        yaml.safe_dump(
            {
                "dimensions": {
                    "ui_tier": ["none", "xml_only", "owl_scss"],
                    "required_bump": ["none", "patch"],
                },
                "rules": [
                    {"when": {"ui_tier": "none"}, "outcome": "skip_ui"},
                    {"when": {"ui_tier": "xml_only"}, "outcome": "run_xml"},
                ],
            }
        ),
        encoding="utf-8",
    )
    errors = check_plugin_arch_constraints(bad_yaml)
    assert errors and "gap" in errors[0].lower()


@pytest.mark.parametrize(
    "sabotage_kind",
    ["branch_gap", "branch_overlap", "bridge_conflict", "state_mismatch", "policy_conflict", "timeout"],
)
def test_p_z3_sabotage_conflicts_fail_closed_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], sabotage_kind: str
) -> None:
    from harness.plugins.verifiers.z3_smt import run as z3_run

    out_json = tmp_path / f"sab_{sabotage_kind}.result.json"
    log_dir = tmp_path / f"logs_{sabotage_kind}"
    rc = z3_run.main(
        [
            "--mode",
            "sabotage",
            "--sabotage-kind",
            sabotage_kind,
            "--task-id",
            f"T-013-SAB-{sabotage_kind}",
            "--log-dir",
            str(log_dir),
            "--output",
            str(out_json),
            "--format",
            "goal",
        ]
    )
    assert rc == 1
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    jsonschema.validate(payload, PLUGIN_RESULT_SCHEMA)
    assert payload["status"] == "FAIL"
    assert payload["exit_code"] == 1
    assert payload["active_goal"] and len(payload["active_goal"]) <= 900
    captured = json.loads(capsys.readouterr().out)
    assert captured["status"] == "FAIL"


def test_verify_arch_cli_and_missing_z3_exit_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from harness.cli import main as cli_main
    from harness.plugins.verifiers.z3_smt import run as z3_run

    assert cli_main(["verify-arch", "--verifier", "z3_smt", "--format", "goal"]) == 0
    assert cli_main(["verify-arch", "--verifier", "all", "--format", "goal"]) == 0
    assert scan_core_imports(REPO_ROOT) == []

    monkeypatch.setitem(sys.modules, "z3", None)
    out_json = tmp_path / "missing_z3.json"
    rc = z3_run.main(
        [
            "--mode",
            "arch",
            "--task-id",
            "T-013-NO-Z3",
            "--log-dir",
            str(tmp_path / "logs"),
            "--output",
            str(out_json),
            "--format",
            "goal",
        ]
    )
    assert rc == 2
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    jsonschema.validate(payload, PLUGIN_RESULT_SCHEMA)
    assert payload["status"] == "CONTRACT_ERROR"
