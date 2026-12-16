"""T-020a TDD suite: SQLite StateStore (harness/core/fsm/store.py) and per-unit decisions_store.py."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path

import pytest

from harness.cli import main as cli_main
from harness.core import decisions_store as ds
from harness.core import plugin_loader as pl
from harness.core.fsm import store as fsm_store

REPO_ROOT = Path(__file__).resolve().parents[1]


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True, encoding="utf-8")
    return proc.stdout.strip()


def _init_git_repo_with_worktree(tmp_path: Path) -> tuple[Path, Path]:
    main_repo = tmp_path / "repo"
    main_repo.mkdir()
    _git(main_repo, "init", "-b", "main")
    _git(main_repo, "config", "user.email", "test@example.com")
    _git(main_repo, "config", "user.name", "Test User")
    (main_repo / "README.md").write_text("hi\n", encoding="utf-8")
    _git(main_repo, "add", "README.md")
    _git(main_repo, "commit", "-m", "init")
    wt_dir = tmp_path / "wt_t1"
    _git(main_repo, "worktree", "add", "-b", "feat/t1", str(wt_dir))
    return main_repo, wt_dir


def test_resolve_harness_dir_uses_git_common_dir_across_worktrees(tmp_path: Path) -> None:
    """AADR-07: main repo and linked worktree share one <git-common-dir>/.harness SQLite DB."""
    main_repo, wt_dir = _init_git_repo_with_worktree(tmp_path)
    main_h = fsm_store.resolve_harness_dir(main_repo)
    wt_h = fsm_store.resolve_harness_dir(wt_dir)
    assert main_h == wt_h == (main_repo / ".harness").resolve()
    assert fsm_store.resolve_harness_dir(tmp_path / "non_git") == (tmp_path / "non_git" / ".harness").resolve()


def test_state_store_ddl_wal_receipt_seq_locks_and_transitions(tmp_path: Path) -> None:
    """AADR-07: StateStore initializes WAL, 4 tables, monotonic receipt_seq, unit locks, and transitions."""
    st = fsm_store.StateStore.from_repo(tmp_path)
    assert st.db_path == (tmp_path / ".harness" / "fsm_state.sqlite3").resolve()
    with sqlite3.connect(st.db_path) as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"tasks", "scope_locks", "transitions", "sequences"} <= tables
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)")}
        assert {"task_id", "target_unit", "target_env", "deployed_baseline", "repro_test_hashes", "repro_test_nodes", "decisions_sha256", "pre_merge_main_sha", "approved_worktree_sha", "merged_main_sha", "release_commit_sha"} <= cols
    assert [st.next_receipt_seq() for _ in range(3)] == [1, 2, 3]

    st.create_task(task_id="T-1", feature_id="F-1", target_unit="x_mod", worktree_path=str(tmp_path))
    st.acquire_unit_lock("T-1", "x_mod")
    st.acquire_unit_lock("T-1", "x_mod")
    with pytest.raises(fsm_store.ScopeLockConflictError):
        st.acquire_unit_lock("T-2", "x_mod")

    st.record_transition("T-1", fsm_store.Transition("INIT", "AADR01_WAIT_APPROVAL", 0, {"guard": "ok"}))
    rows = st.list_transitions("T-1")
    assert len(rows) == 1 and rows[0]["from_state"] == "INIT" and json.loads(str(rows[0]["guard_snapshot_json"])) == {"guard": "ok"}

    st.update_task("T-1", state="AADR08_MERGE_RELEASE", pre_merge_main_sha="abc1234")
    crashed = st.find_crashed_merge_task()
    assert crashed is not None and crashed["task_id"] == "T-1"
    st.release_unit_lock("T-1", "x_mod")
    st.acquire_unit_lock("T-2", "x_mod")


def test_decisions_store_validation_append_deprecate_and_worktree_fallback(tmp_path: Path) -> None:
    """AADR-07:AC-08: Per-unit decisions.jsonl validates schema/paths and syncs tasks.decisions_sha256."""
    main_repo, wt_dir = _init_git_repo_with_worktree(tmp_path)
    st = fsm_store.StateStore.from_repo(main_repo)
    st.create_task(task_id="T-10", target_unit="x_mod", worktree_path=str(wt_dir))
    st.acquire_unit_lock("T-10", "x_mod")

    rec1 = ds.append_decision(
        main_repo,
        "x_mod",
        ds.DecisionInput(waiver_kind="sudo", reason="Journal helper", approved_by="phancaoquy", scope_file="models/x_mod.py"),
    )
    assert rec1["decision_id"].endswith("-001") and rec1["status"] == "active"
    wt_file = wt_dir / "docs" / "02_specs" / "x_mod" / "decisions.jsonl"
    assert wt_file.is_file() and not (main_repo / "docs" / "02_specs" / "x_mod" / "decisions.jsonl").exists()
    task_row = st.get_task("T-10")
    assert task_row is not None and task_row["decisions_sha256"] == ds.sha256_file(wt_file)

    rec2 = ds.append_decision(
        main_repo,
        "x_mod",
        ds.DecisionInput(waiver_kind="side-effect-dep", reason="Enterprise asset", approved_by="phancaoquy", scope_target="web_enterprise"),
        task_id="T-10",
    )
    assert rec2["decision_id"].endswith("-002") and len(ds.read_decisions(main_repo, "x_mod")) == 2
    ds.deprecate_decision(main_repo, "x_mod", ds.DeprecationSpec(str(rec1["decision_id"]), "phancaoquy"))
    active = ds.read_decisions(main_repo, "x_mod")
    assert [r["decision_id"] for r in active] == [rec2["decision_id"]]
    assert len(ds.read_decisions(main_repo, "x_mod", include_deprecated=True)) == 3

    for bad_kw in (
        {"waiver_kind": "BadCaps", "reason": "r", "approved_by": "u"},
        {"waiver_kind": "sudo", "reason": "r", "approved_by": "u", "scope_file": "../escape.py"},
        {"waiver_kind": "sudo", "reason": "r", "approved_by": "u", "scope_file": "/abs/x.py"},
    ):
        with pytest.raises(ValueError):
            ds.append_decision(main_repo, "x_mod", ds.DecisionInput(**bad_kw))  # type: ignore[arg-type]


def test_decisions_cli_read_append_deprecate_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """AADR-07:AC-08: `odoo-harness decisions read|append|deprecate` emits JSON and enforces paths."""
    (tmp_path / "harness").mkdir()
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert cli_main(["decisions", "append", "x_mod", "--waiver-kind", "sudo", "--file", "models/x.py", "--reason", "Ok", "--by", "alice", "--json"]) == 0
    created = json.loads(capsys.readouterr().out)
    assert created["target_unit"] == "x_mod" and created["scope_file"] == "models/x.py"
    assert cli_main(["decisions", "read", "x_mod", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert len(listed) == 1 and listed[0]["decision_id"] == created["decision_id"]
    assert cli_main(["decisions", "deprecate", "x_mod", "--id", created["decision_id"], "--by", "alice", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "deprecated"
    assert cli_main(["decisions", "read", "x_mod", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_core_fsm_and_decisions_stay_plug002_clean() -> None:
    """PLUG-002: harness/core stays 100% free of odoo and harness.plugins imports."""
    assert pl.scan_core_imports(REPO_ROOT) == []
