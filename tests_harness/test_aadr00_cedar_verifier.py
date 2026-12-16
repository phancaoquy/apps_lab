"""Phase 0 AADR-00 S2a verification tests for Core Cedar policies & P-CEDAR."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

from harness.core.plugin_loader import load_enabled_plugins, scan_core_imports
from harness.core.policies.schema_merge import (
    SchemaMergeConflictError,
    merge_cedar_schemas,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_RESULT_SCHEMA = json.loads(
    (REPO_ROOT / "harness" / "plugins" / "verifiers" / "schemas" / "plugin_result.v1.json").read_text(
        encoding="utf-8"
    )
)


def test_cedar_schema_merge_additive_and_conflict_rejection() -> None:
    core = json.loads(
        (REPO_ROOT / "harness" / "core" / "policies" / "core.cedarschema.json").read_text(encoding="utf-8")
    )
    valid_overlay = {
        "": {
            "commonTypes": {
                "CoreContext": {
                    "type": "Record",
                    "attributes": {"ui_tier": {"type": "String"}},
                }
            },
            "entityTypes": {
                "Resource": {
                    "shape": {
                        "type": "Record",
                        "attributes": {"is_ui_asset": {"type": "Boolean"}},
                    }
                }
            },
        }
    }
    merged = merge_cedar_schemas(core, [valid_overlay])
    assert merged[""]["commonTypes"]["CoreContext"]["attributes"]["ui_tier"] == {"type": "String"}
    assert merged[""]["entityTypes"]["Resource"]["shape"]["attributes"]["is_ui_asset"] == {"type": "Boolean"}

    conflicting_overlay = {
        "": {
            "entityTypes": {
                "Resource": {
                    "shape": {
                        "type": "Record",
                        "attributes": {"unit": {"type": "Boolean"}},
                    }
                }
            }
        }
    }
    with pytest.raises(SchemaMergeConflictError):
        merge_cedar_schemas(core, [conflicting_overlay])


def test_p_cedar_arch_proves_access_matrix_and_dominance(tmp_path: Path) -> None:
    from harness.plugins.verifiers.cedar_policy import run as cedar_run

    out_json = tmp_path / "cedar_arch.result.json"
    log_dir = tmp_path / "logs"
    rc = cedar_run.main(
        [
            "--mode",
            "arch",
            "--task-id",
            "T-012-ARCH",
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
    assert (log_dir / "cedar_policy.log").is_file()


@pytest.mark.parametrize(
    "sabotage_kind",
    ["trust_anchor", "raw_read", "load_skill", "run_command", "overlay"],
)
def test_p_cedar_sabotage_regression_fails_exit_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], sabotage_kind: str
) -> None:
    from harness.plugins.verifiers.cedar_policy import run as cedar_run

    out_json = tmp_path / f"sab_{sabotage_kind}.result.json"
    log_dir = tmp_path / f"logs_{sabotage_kind}"
    rc = cedar_run.main(
        [
            "--mode",
            "sabotage",
            "--sabotage-kind",
            sabotage_kind,
            "--task-id",
            f"T-012-SAB-{sabotage_kind}",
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


def test_p_cedar_missing_binary_fails_closed_exit_2_and_plug002_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from harness.plugins.verifiers.cedar_policy import run as cedar_run

    monkeypatch.setenv("CEDAR_CLI_BIN", str(tmp_path / "missing-cedar.exe"))
    monkeypatch.setenv("PATH", "")
    out_json = tmp_path / "missing_bin.json"
    rc = cedar_run.main(
        [
            "--mode",
            "arch",
            "--task-id",
            "T-012-MISSING-BIN",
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
    assert scan_core_imports(REPO_ROOT) == []
    assert [p.plugin_id for p in load_enabled_plugins(REPO_ROOT)] == ["verifiers"]

    # Direct subprocess check ensures module executes standalone without import side-effects
    proc = subprocess.run(
        [sys.executable, "-c", "import harness.core.policies.schema_merge as m; print(m.__name__)"],
        cwd=str(REPO_ROOT),
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert proc.returncode == 0
