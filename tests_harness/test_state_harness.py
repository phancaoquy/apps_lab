"""Deterministic tests for Project State & Memory Harness (features, tasks, timeline, ADRs)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from harness.checks.state_check import check_project_state
from harness.runner import get_repo_root
from harness.scaffold import scaffold_module
from harness.state import (
    add_task,
    append_timeline,
    complete_task,
    create_adr,
    load_features,
    load_tasks,
    next_unblocked_tasks,
    record_verification_result,
    register_feature,
    save_features,
    save_tasks,
    start_task,
    timeline_path,
)


def _init_project_root(tmp_path: Path) -> Path:
    (tmp_path / "02_modules" / "apps").mkdir(parents=True)
    (tmp_path / "02_modules" / "custom").mkdir(parents=True)
    (tmp_path / "specs").mkdir(parents=True)
    (tmp_path / "docs" / "adr").mkdir(parents=True)
    save_features(tmp_path, {"schema_version": 1, "features": []})
    save_tasks(tmp_path, {"schema_version": 1, "tasks": []})
    append_timeline(tmp_path, event="milestone", summary="Seed baseline", commit="abc1234")
    return tmp_path


def _rule_ids(root: Path) -> set[str]:
    return {v.rule_id for v in check_project_state(root)}


def test_live_workspace_project_state_is_clean() -> None:
    violations = check_project_state(get_repo_root())
    assert violations == [], f"Live project state violations: {[v.format_line() for v in violations]}"


def test_rejects_unregistered_addon_and_spec(tmp_path: Path) -> None:
    root = _init_project_root(tmp_path)
    scaffold_module("sample_addon", tier="custom", repo_root=root, register_state=False)
    assert "STATE-FEAT-002" in _rule_ids(root)

    register_feature(root, module="sample_addon", tier="custom", summary="Sample", status="in_progress")
    assert "STATE-FEAT-002" not in _rule_ids(root)

    (root / "specs" / "sample_addon.md").write_text(
        "# Sample\n\n## Problem Statement\np\n\n## Module Scope\ns\n\n"
        "## Security & Multi-Company\nsec\n\n## Acceptance Criteria\n- [ ] **AC-01**: ok\n",
        encoding="utf-8",
        newline="\n",
    )
    assert "STATE-FEAT-005" in _rule_ids(root)

    (root / "specs" / "unregistered_spec.md").write_text("# Unreg\n", encoding="utf-8", newline="\n")
    assert "STATE-FEAT-003" in _rule_ids(root)


def test_rejects_forged_feature_verification_status(tmp_path: Path) -> None:
    root = _init_project_root(tmp_path)
    scaffold_module("forged_mod", tier="custom", repo_root=root, register_state=False)
    save_features(
        root,
        {
            "schema_version": 1,
            "features": [
                {
                    "module": "forged_mod",
                    "tier": "custom",
                    "summary": "Forged",
                    "spec": None,
                    "status": "stage1_passed",
                    "ac_ids": [],
                    "stage1_passed": False,
                    "stage2_passed": False,
                    "last_verified_utc": None,
                    "last_verified_commit": None,
                    "evidence_path": None,
                }
            ],
        },
    )
    assert "STATE-FEAT-004" in _rule_ids(root)

    data = load_features(root)
    data["features"][0]["stage1_passed"] = True
    data["features"][0]["last_verified_utc"] = "2026-12-07T10:00:00+00:00"
    data["features"][0]["status"] = "stage2_passed"
    save_features(root, data)
    assert "STATE-FEAT-004" in _rule_ids(root)


def test_task_blockers_cycles_and_verify_gate(tmp_path: Path) -> None:
    root = _init_project_root(tmp_path)
    scaffold_module("order_flow", tier="apps", repo_root=root, register_state=False)
    register_feature(root, module="order_flow", tier="apps", summary="Order flow", status="in_progress")

    t1 = add_task(root, title="Create model", module="order_flow")
    t2 = add_task(root, title="Add view", module="order_flow", blocked_by=[t1["id"]])

    in_prog, ready = next_unblocked_tasks(root)
    assert in_prog == []
    assert [t["id"] for t in ready] == [t1["id"]]

    # Cannot start t2 while t1 is not done
    with pytest.raises(ValueError, match="blocked by unfinished"):
        start_task(root, t2["id"])

    start_task(root, t1["id"])
    # Cannot complete t1 before Stage 1 verification passes
    with pytest.raises(ValueError, match="has not passed Stage 1 verify"):
        complete_task(root, t1["id"])

    record_verification_result(root, module="order_flow", tier="apps", stage1_passed=True)
    complete_task(root, t1["id"])
    start_task(root, t2["id"])
    complete_task(root, t2["id"])
    assert check_project_state(root) == []

    # Inject cyclic dependency and unfinished blocker -> STATE-TASK-002 + STATE-TASK-003
    t_data = load_tasks(root)
    t_data["tasks"][0]["blocked_by"] = [t2["id"]]
    t_data["tasks"][1]["status"] = "todo"
    save_tasks(root, t_data)
    assert "STATE-TASK-002" in _rule_ids(root)
    assert "STATE-TASK-003" in _rule_ids(root)

    # Unregistered module reference -> STATE-TASK-004
    t_data["tasks"][0]["blocked_by"] = []
    t_data["tasks"][0]["module"] = "ghost_module"
    save_tasks(root, t_data)
    assert "STATE-TASK-004" in _rule_ids(root)


def test_accepts_suffixed_task_ids_and_rejects_malformed(tmp_path: Path) -> None:
    root = _init_project_root(tmp_path)
    save_tasks(
        root,
        {
            "schema_version": 1,
            "tasks": [
                {"id": "T-020a", "title": "Split A", "status": "done", "blocked_by": []},
                {
                    "id": "T-020b",
                    "title": "Split B",
                    "status": "todo",
                    "blocked_by": ["T-020a"],
                },
            ],
        },
    )
    assert check_project_state(root) == []

    bad = load_tasks(root)
    bad["tasks"].append({"id": "T-bad", "title": "Invalid", "status": "todo"})
    save_tasks(root, bad)
    assert "STATE-TASK-001" in _rule_ids(root)


def test_rejects_bad_timeline_entries(tmp_path: Path) -> None:
    root = _init_project_root(tmp_path)
    tl = timeline_path(root)
    tl.write_text(
        '{"timestamp_utc":"2026-12-07T12:00:00+00:00","event":"milestone","summary":"ok"}\n'
        '{"timestamp_utc":"2026-12-07T11:00:00+00:00","event":"bad_ev","summary":""}\n',
        encoding="utf-8",
        newline="\n",
    )
    assert "STATE-TIME-001" in _rule_ids(root)


def test_adr_creation_and_validation(tmp_path: Path) -> None:
    root = _init_project_root(tmp_path)
    adr_path = create_adr(root, title="Use PostgreSQL Read Replica", status="Accepted")
    assert adr_path.name == "ADR-0001-use-postgresql-read-replica.md"
    assert check_project_state(root) == []

    bad_adr = root / "docs" / "adr" / "ADR-bad.md"
    bad_adr.write_text("# Broken\n", encoding="utf-8", newline="\n")
    assert "STATE-ADR-001" in _rule_ids(root)


def test_session_start_hook_contract() -> None:
    root = get_repo_root()
    hooks_cfg = json.loads((root / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    cmd = hooks_cfg["odoo-session-state"]["SessionStart"][0]["command"]

    proc = subprocess.run(
        ["cmd", "/c", cmd] if os.name == "nt" else ["sh", "-c", cmd],
        cwd=str(root / ".agents"),
        input=json.dumps({"hookEventName": "SessionStart", "cwd": str(root)}),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert proc.returncode == 0, f"SessionStart hook failed: {proc.stderr}"
    payload = json.loads(proc.stdout)
    msg = payload["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "Project State | Features:" in msg
    assert "State Check: PASS" in msg
