"""T-011 TDD suite: P-TLA (tla_tlc) live TLC model check, sabotage gates, trace validator, PLUG-002."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from harness.core import plugin_loader as pl
from harness.plugins.verifiers.tla_tlc import run as tla_run
from harness.plugins.verifiers.tla_tlc.trace_validator import validate_trace

REPO_ROOT = Path(__file__).resolve().parents[1]
RESULT_SCHEMA = json.loads(
    (REPO_ROOT / "harness" / "plugins" / "verifiers" / "schemas" / "plugin_result.v1.json").read_text(encoding="utf-8")
)


def _write_trace(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8", newline="\n")


def _valid_trace_rows() -> list[dict[str, object]]:
    snap_pre = {"hitl1_locked": False, "pre_qa_pass": True, "proved": False, "post_qa_pass": True, "hitl4_w": None, "merged_m": None}
    snap_mid = {**snap_pre, "hitl1_locked": True}
    snap_proved = {**snap_mid, "proved": True, "hitl4_w": "w111111"}
    snap_merged = {**snap_proved, "merged_m": "m222222", "second_parent_m": "w111111", "unit_diff_wm_empty": True}
    return [
        {"task_id": "T-1", "from_state": "INIT", "to_state": "AADR01_WAIT_APPROVAL", "exit_code": 0, "guard_snapshot": snap_pre},
        {"task_id": "T-1", "from_state": "AADR01_WAIT_APPROVAL", "to_state": "AADR02_DESIGN_GATE", "exit_code": 0, "guard_snapshot": snap_mid},
        {"task_id": "T-1", "from_state": "AADR02_DESIGN_GATE", "to_state": "AADR03_DEP_GATE", "exit_code": 0, "guard_snapshot": snap_mid},
        {"task_id": "T-1", "from_state": "AADR03_DEP_GATE", "to_state": "AADR04_EXEC_LOOP", "exit_code": 0, "guard_snapshot": snap_mid},
        {"task_id": "T-1", "from_state": "AADR04_EXEC_LOOP", "to_state": "AADR05_KERNEL_PROOF", "exit_code": 0, "guard_snapshot": snap_mid},
        {"task_id": "T-1", "from_state": "AADR05_KERNEL_PROOF", "to_state": "AADR06_WAIT_REVIEW", "exit_code": 0, "guard_snapshot": {**snap_mid, "proved": True}},
        {"task_id": "T-1", "from_state": "AADR06_WAIT_REVIEW", "to_state": "AADR08_MERGE_RELEASE", "exit_code": 0, "guard_snapshot": snap_proved},
        {"task_id": "T-1", "from_state": "AADR08_MERGE_RELEASE", "to_state": "AADR07_DEPLOY", "exit_code": 0, "guard_snapshot": snap_merged},
        {"task_id": "T-1", "from_state": "AADR07_DEPLOY", "to_state": "DONE", "exit_code": 0, "guard_snapshot": snap_merged},
    ]


def test_p_tla_mode_arch_proves_fsm_and_emits_valid_result(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """AADR-00:AC-01/AC-02/AC-03: Live TLC proves all 5 safety invariants & bounded liveness without -deadlock."""
    out_json = tmp_path / "tla.result.json"
    log_dir = tmp_path / "runs"
    rc = tla_run.main(["--mode", "arch", "--task-id", "T-ARCH", "--output", str(out_json), "--log-dir", str(log_dir), "--format", "goal"])
    assert rc == 0
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert not list(Draft202012Validator(RESULT_SCHEMA).iter_errors(payload))
    assert payload["status"] == "PROVED" and payload["exit_code"] == 0 and payload["active_goal"] is None
    log_text = (log_dir / "tla_tlc.log").read_text(encoding="utf-8")
    assert "No error has been found" in log_text
    capsys.readouterr()


def test_p_tla_sabotage_bypass_and_unbounded_fail_exit_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """AADR-00:AC-02/AC-09: Bypass and unbounded retry sabotage mutations fail exit 1 with <=900-char goal."""
    for idx, kind in enumerate(("bypass", "unbounded"), 1):
        out_json = tmp_path / f"sab_{kind}.json"
        rc = tla_run.main(["--mode", "sabotage", "--sabotage-kind", kind, "--task-id", f"T-SAB-{idx}", "--output", str(out_json), "--log-dir", str(tmp_path), "--format", "goal"])
        assert rc == 1, f"Sabotage {kind!r} must fail exit 1"
        payload = json.loads(out_json.read_text(encoding="utf-8"))
        assert not list(Draft202012Validator(RESULT_SCHEMA).iter_errors(payload))
        assert payload["status"] == "FAIL" and payload["exit_code"] == 1
        assert isinstance(payload["active_goal"], str) and 1 <= len(payload["active_goal"]) <= 900
        stdout_goal = json.loads(capsys.readouterr().out)
        assert stdout_goal["active_goal"] == payload["active_goal"]


def test_p_tla_trace_validator_accepts_valid_and_rejects_tampered(tmp_path: Path) -> None:
    """AADR-00:AC-10: Bidirectional trace validator checks both transition graph and guard invariants."""
    good_trace = tmp_path / "good_trace.jsonl"
    _write_trace(good_trace, _valid_trace_rows())
    out_good = tmp_path / "trace_ok.json"
    assert tla_run.main(["--mode", "trace", "--input", str(good_trace), "--task-id", "T-TR1", "--output", str(out_good), "--log-dir", str(tmp_path), "--format", "goal"]) == 0
    assert json.loads(out_good.read_text(encoding="utf-8"))["status"] == "PROVED"
    assert tla_run.main(["--mode", "trace", "--complete", "--input", str(good_trace), "--task-id", "T-TR1", "--output", str(tmp_path / "trace_complete.json"), "--log-dir", str(tmp_path), "--format", "goal"]) == 0

    bad_edge = tmp_path / "bad_edge.jsonl"
    _write_trace(bad_edge, [{"task_id": "T-1", "from_state": "AADR04_EXEC_LOOP", "to_state": "AADR07_DEPLOY", "exit_code": 0, "guard_snapshot": {"hitl1_locked": True}}])
    assert tla_run.main(["--mode", "trace", "--input", str(bad_edge), "--task-id", "T-TR2", "--output", str(tmp_path / "b1.json"), "--log-dir", str(tmp_path), "--format", "goal"]) == 1

    discontinuous = tmp_path / "discontinuous.jsonl"
    rows = _valid_trace_rows()
    rows[3]["from_state"] = "AADR02_DESIGN_GATE"
    _write_trace(discontinuous, rows)
    assert validate_trace(discontinuous, REPO_ROOT, complete=True)

    mixed_tasks = tmp_path / "mixed_tasks.jsonl"
    rows = _valid_trace_rows()
    rows[1]["task_id"] = "T-2"
    _write_trace(mixed_tasks, rows)
    assert any("task_id" in error for error in validate_trace(mixed_tasks, REPO_ROOT, complete=True))

    incomplete = tmp_path / "incomplete.jsonl"
    _write_trace(incomplete, _valid_trace_rows()[:-1])
    assert any("end at DONE" in error for error in validate_trace(incomplete, REPO_ROOT, complete=True))

    bad_guard = tmp_path / "bad_guard.jsonl"
    rows = _valid_trace_rows()
    rows[-2]["guard_snapshot"] = {**dict(rows[-2]["guard_snapshot"]), "hitl1_locked": False}  # type: ignore[arg-type]
    _write_trace(bad_guard, rows)
    assert tla_run.main(["--mode", "trace", "--input", str(bad_guard), "--task-id", "T-TR3", "--output", str(tmp_path / "b2.json"), "--log-dir", str(tmp_path), "--format", "goal"]) == 1


def test_p_tla_missing_jar_fails_closed_exit_2_and_plug002_clean(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FORMAL-003 & PLUG-002: Missing solver jar fails closed exit 2; Core stays zero-plugin/Odoo."""
    monkeypatch.setenv("TLA2TOOLS_JAR", str(tmp_path / "missing_tla2tools.jar"))
    out_json = tmp_path / "missing.json"
    rc = tla_run.main(["--mode", "arch", "--task-id", "T-MISS", "--output", str(out_json), "--log-dir", str(tmp_path), "--format", "goal"])
    assert rc == 2
    assert json.loads(out_json.read_text(encoding="utf-8"))["status"] == "CONTRACT_ERROR"
    assert "verifiers" in [p.plugin_id for p in pl.load_enabled_plugins(REPO_ROOT)]
    assert pl.scan_core_imports(REPO_ROOT) == []
