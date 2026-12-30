"""Tests for desk-ui and final-review plugins (PLUG-001/002, CLI, SQLite, hook)."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path

import pytest

from harness.core.plugin_loader import (
    check_plugin_set,
    load_enabled_plugins,
    load_entrypoint_callable,
    load_plugins,
    scan_core_imports,
)
from harness.core.slp_data_dir import (
    DEFAULT_DATA_REL,
    PLUGIN_DATA_REL,
    SLP_DATA_DIR_ENV,
    SlpDbOpenError,
    open_slp_database,
    preflight_writable_dir,
    resolve_slp_data_dir,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGINS_ROOT = REPO_ROOT / "harness" / "plugins"


def _make_fake_slp_dir(tmp_path: Path) -> Path:
    slp_dir = tmp_path / "slp-graph"
    web_mjs = slp_dir / "server" / "web.mjs"
    web_mjs.parent.mkdir(parents=True, exist_ok=True)
    web_mjs.write_text("// stub server\n", encoding="utf-8")
    return slp_dir


def _seed_temp_repo(tmp_path: Path) -> tuple[Path, str, str, bytes, bytes]:
    repo = tmp_path / "repo"
    unit = "demo_widget"
    tid = "T-DEMO-01"
    spec_dir = repo / "docs" / "02_specs" / unit
    spec_dir.mkdir(parents=True, exist_ok=True)
    contract = {
        "schema_version": 1,
        "task_id": tid,
        "feature_id": "F-DEMO",
        "target_unit": unit,
        "ui_probe": {"mode": "full_flow", "entry_target": "demo.action"},
        "acceptance_criteria": [
            {"ac_id": "AC-01", "type": "unit", "description": "First AC check."},
            {"ac_id": "AC-02", "type": "ui_quantitative", "description": "UI check."},
        ],
    }
    (spec_dir / "ac_contract.json").write_text(json.dumps(contract), encoding="utf-8")

    run_dir = repo / ".harness" / "runs" / tid
    run_dir.mkdir(parents=True, exist_ok=True)
    png_bytes = b"\x89PNG\r\n\x1a\ndemo-png-payload"
    webm_bytes = b"\x1a\x45\xdf\xa3demo-webm-payload"
    (run_dir / "AC-01-shot.png").write_bytes(png_bytes)
    (run_dir / "AC-02-flow.webm").write_bytes(webm_bytes)

    outside = tmp_path / "outside-secret.png"
    outside.write_bytes(b"\x89PNG\r\n\x1a\nsecret")

    # Symlink escape attempt (skip cleanly if OS blocks symlink creation)
    symlink_path = run_dir / "escape-link.png"
    symlink_created = False
    try:
        os.symlink(outside, symlink_path)
        symlink_created = True
    except OSError:
        symlink_created = False

    shots = [
        f".harness/runs/{tid}/AC-01-shot.png",
        "../../outside-secret.png",
        str(outside),
    ]
    if symlink_created:
        shots.append(f".harness/runs/{tid}/escape-link.png")

    proof = {
        "status": "PROVED",
        "task_id": tid,
        "target_unit": unit,
        "commit_sha": "abc123def456",
        "security_changed": True,
        "quantitative_proof": {"ui_ux_metrics": {"screenshots": shots}},
    }
    (run_dir / "proof_state.json").write_text(json.dumps(proof), encoding="utf-8")
    (run_dir / "REVIEW_REPORT.md").write_text("# Report\n", encoding="utf-8")

    ev_dir = repo / ".harness" / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    (ev_dir / f"latest-{unit}.md").write_text(
        "**Overall Status**: PASS\n", encoding="utf-8"
    )
    return repo, unit, tid, png_bytes, webm_bytes


def test_plugin_manifests_and_isolation() -> None:
    pset = load_plugins(PLUGINS_ROOT, ["desk-ui", "final-review"])
    assert pset.violations == []
    by_id = {p.plugin_id: p for p in pset.plugins}
    assert set(by_id) == {"desk-ui", "final-review"}
    assert by_id["final-review"].manifest["depends_on"] == ["desk-ui"]
    assert check_plugin_set(pset.plugins) == []

    # Missing dependency fails PLUG-001
    alone = load_plugins(PLUGINS_ROOT, ["final-review"])
    assert any(
        v.rule_id == "PLUG-001" and "desk-ui" in v.message for v in alone.violations
    )

    enabled_ids = {p.plugin_id for p in load_enabled_plugins(REPO_ROOT)}
    assert {"desk-ui", "final-review"} <= enabled_ids


def test_desk_cli_dry_run_and_missing_plugin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pset = load_plugins(PLUGINS_ROOT, ["desk-ui"])
    main_fn = load_entrypoint_callable(pset.plugins[0], "scripts/desk_cli.py:main")

    slp_dir = _make_fake_slp_dir(tmp_path)
    data_dir = tmp_path / "desk-data"
    rc = main_fn(
        [
            "--modules",
            "final-review",
            "--port",
            "5411",
            "--data-dir",
            str(data_dir),
            "--slp-plugin-dir",
            str(slp_dir),
            "--dry-run",
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "DRY_RUN"
    assert payload["slp_dir"] == str(slp_dir.resolve())
    assert payload["modules"] == "final-review"
    assert payload["url"] == "http://127.0.0.1:5411/"
    assert "--modules" in payload["command"]

    default_rc = main_fn(["--slp-plugin-dir", str(slp_dir), "--dry-run", "--json"])
    assert default_rc == 0
    default_payload = json.loads(capsys.readouterr().out)
    assert default_payload["modules"] == "live-board,slp,final-review"

    missing_rc = main_fn(
        [
            "--slp-plugin-dir",
            str(tmp_path / "does-not-exist"),
            "--dry-run",
            "--json",
        ]
    )
    assert missing_rc == 1
    err_payload = json.loads(capsys.readouterr().out)
    assert err_payload["error"] == "SLP_PLUGIN_NOT_FOUND"


def test_review_ui_sync_idempotent_containment_and_aadr06(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, unit, tid, png_bytes, webm_bytes = _seed_temp_repo(tmp_path)
    data_dir = tmp_path / "slp-data"
    pset = load_plugins(PLUGINS_ROOT, ["desk-ui", "final-review"])
    fr_plugin = next(p for p in pset.plugins if p.plugin_id == "final-review")
    main_fn = load_entrypoint_callable(fr_plugin, "scripts/review_ui.py:main")

    argv = [
        unit,
        "--tid",
        tid,
        "--root",
        str(repo),
        "--data-dir",
        str(data_dir),
        "--port",
        "5399",
        "--sync-only",
        "--json",
    ]
    assert main_fn(argv) == 0
    receipt1 = json.loads(capsys.readouterr().out)
    assert receipt1["status"] == "SYNCED"
    assert receipt1["ac_count"] == 2
    assert receipt1["media_count"] == 2
    assert receipt1["rejected_media_count"] >= 2
    assert "tab=final-review" in receipt1["url"]
    assert "APPROVED --release-approved" in receipt1["approve_cmd"]
    assert "REJECTED --feedback" in receipt1["reject_cmd"]

    db_path = Path(receipt1["db_path"])
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        hashes = {
            r["sha256"]
            for r in conn.execute("SELECT sha256 FROM media_artifacts").fetchall()
        }
        assert hashes == {
            hashlib.sha256(png_bytes).hexdigest(),
            hashlib.sha256(webm_bytes).hexdigest(),
        }
        node = conn.execute(
            "SELECT node_type, payload_json FROM graph_nodes "
            "WHERE canonical_key = 'harness:aadr06' AND active = 1"
        ).fetchone()
        assert node is not None
        assert node["node_type"] == "Artifact"
        node_payload = json.loads(node["payload_json"])
        assert node_payload["unit"] == unit
        assert node_payload["task_id"] == tid
        assert node_payload["security_changed"] is True
        assert node_payload["approve_cmd"] == receipt1["approve_cmd"]
        assert node_payload["reject_cmd"] == receipt1["reject_cmd"]

        obs_count_1 = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
        assert obs_count_1 == 1

        # Simulate human PASS verdict + note
        conn.execute(
            "UPDATE manual_checks SET verdict = 'PASS', notes = 'Human approved' "
            "WHERE assignment_id = ? AND ac_key = 'AC-01'",
            (receipt1["assignment_id"],),
        )
        conn.commit()
    finally:
        conn.close()

    # Re-sync must be idempotent and preserve human verdict/notes
    assert main_fn(argv) == 0
    receipt2 = json.loads(capsys.readouterr().out)
    assert receipt2["assignment_id"] == receipt1["assignment_id"]
    assert receipt2["ac_count"] == 2
    assert receipt2["media_count"] == 2

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        mc = conn.execute(
            "SELECT verdict, notes FROM manual_checks "
            "WHERE assignment_id = ? AND ac_key = 'AC-01'",
            (receipt1["assignment_id"],),
        ).fetchone()
        assert mc["verdict"] == "PASS"
        assert mc["notes"] == "Human approved"
        obs_count_2 = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
        assert obs_count_2 == 1
        node_count = conn.execute(
            "SELECT COUNT(*) FROM graph_nodes WHERE canonical_key = 'harness:aadr06'"
        ).fetchone()[0]
        assert node_count == 1
    finally:
        conn.close()


def test_review_hook_renders_contained_media(tmp_path: Path) -> None:
    repo, unit, tid, _, _ = _seed_temp_repo(tmp_path)
    proof = json.loads(
        (repo / ".harness" / "runs" / tid / "proof_state.json").read_text(
            encoding="utf-8"
        )
    )
    pset = load_plugins(PLUGINS_ROOT, ["desk-ui", "final-review"])
    fr_plugin = next(p for p in pset.plugins if p.plugin_id == "final-review")
    hook_fn = load_entrypoint_callable(
        fr_plugin, "scripts/review_hook.py:render_final_review_section"
    )

    out = hook_fn(
        {
            "repo_root": str(repo),
            "target_unit": unit,
            "task_id": tid,
            "proof_state": proof,
        }
    )
    assert out["media_count"] == 2
    assert out["review_ui_cmd"] == f"uv run odoo-harness review-ui {unit} --tid {tid}"
    assert "AC-01-shot.png" in out["markdown"]
    assert "AC-02-flow.webm" in out["markdown"]
    assert "outside-secret.png" not in out["markdown"]
    assert "escape-link.png" not in out["markdown"]


def test_data_dir_autodiscovery_and_precedence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake_home = tmp_path / "home"
    plugin_data_dir = fake_home / PLUGIN_DATA_REL
    plugin_data_dir.mkdir(parents=True, exist_ok=True)
    (plugin_data_dir / "slp-graph.db").write_bytes(b"")
    env_dir = tmp_path / "env-data"
    cli_dir = tmp_path / "cli-data"

    # AC-01: auto-discovery selects plugin_data when no CLI/env override is given
    auto = resolve_slp_data_dir(None, home=fake_home, env={})
    assert auto.path == plugin_data_dir.resolve()
    assert auto.source == "plugin_data"

    # AC-02: strict precedence cli > env > plugin_data > default
    from_env = resolve_slp_data_dir(
        None, home=fake_home, env={SLP_DATA_DIR_ENV: str(env_dir)}
    )
    assert from_env.path == env_dir.resolve()
    assert from_env.source == "env"

    from_cli = resolve_slp_data_dir(
        str(cli_dir), home=fake_home, env={SLP_DATA_DIR_ENV: str(env_dir)}
    )
    assert from_cli.path == cli_dir.resolve()
    assert from_cli.source == "cli"

    empty_home = tmp_path / "empty-home"
    fallback = resolve_slp_data_dir(None, home=empty_home, env={})
    assert fallback.path == (empty_home / DEFAULT_DATA_REL).resolve()
    assert fallback.source == "default"

    # Verify both desk_cli and review_ui CLIs emit data_dir & data_dir_source
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: fake_home))
    monkeypatch.delenv(SLP_DATA_DIR_ENV, raising=False)

    slp_dir = _make_fake_slp_dir(tmp_path)
    pset = load_plugins(PLUGINS_ROOT, ["desk-ui", "final-review"])
    by_id = {p.plugin_id: p for p in pset.plugins}
    desk_main = load_entrypoint_callable(by_id["desk-ui"], "scripts/desk_cli.py:main")
    review_main = load_entrypoint_callable(
        by_id["final-review"], "scripts/review_ui.py:main"
    )

    assert desk_main(["--slp-plugin-dir", str(slp_dir), "--dry-run", "--json"]) == 0
    desk_out = json.loads(capsys.readouterr().out)
    assert desk_out["data_dir"] == str(plugin_data_dir.resolve())
    assert desk_out["data_dir_source"] == "plugin_data"

    monkeypatch.setenv(SLP_DATA_DIR_ENV, str(env_dir))
    assert desk_main(["--slp-plugin-dir", str(slp_dir), "--dry-run", "--json"]) == 0
    desk_env_out = json.loads(capsys.readouterr().out)
    assert desk_env_out["data_dir"] == str(env_dir.resolve())
    assert desk_env_out["data_dir_source"] == "env"

    monkeypatch.delenv(SLP_DATA_DIR_ENV, raising=False)
    repo, unit, tid, _, _ = _seed_temp_repo(tmp_path)
    assert (
        review_main(
            [
                unit,
                "--tid",
                tid,
                "--root",
                str(repo),
                "--sync-only",
                "--json",
            ]
        )
        == 0
    )
    rev_out = json.loads(capsys.readouterr().out)
    assert rev_out["data_dir"] == str(plugin_data_dir.resolve())
    assert rev_out["data_dir_source"] == "plugin_data"
    assert rev_out["rejected_media_count"] >= 2


def test_review_ui_structured_db_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, unit, tid, _, _ = _seed_temp_repo(tmp_path)
    pset = load_plugins(PLUGINS_ROOT, ["desk-ui", "final-review"])
    fr_plugin = next(p for p in pset.plugins if p.plugin_id == "final-review")
    review_main = load_entrypoint_callable(fr_plugin, "scripts/review_ui.py:main")

    # 1. Non-directory path triggers DATA_DIR_NOT_WRITABLE cleanly (JSON + stderr)
    not_a_dir = tmp_path / "regular-file.txt"
    not_a_dir.write_text("blocker", encoding="utf-8")
    rc = review_main(
        [
            unit,
            "--tid",
            tid,
            "--root",
            str(repo),
            "--data-dir",
            str(not_a_dir),
            "--sync-only",
            "--json",
        ]
    )
    assert rc == 1
    err_json = json.loads(capsys.readouterr().out)
    assert err_json["status"] == "ERROR"
    assert err_json["error"] == "DATA_DIR_NOT_WRITABLE"
    assert err_json["db_path"] == str(not_a_dir.resolve() / "slp-graph.db")
    assert SLP_DATA_DIR_ENV in err_json["hint"]

    # Plain stderr mode (no --json, zero traceback)
    rc_plain = review_main(
        [
            unit,
            "--tid",
            tid,
            "--root",
            str(repo),
            "--data-dir",
            str(not_a_dir),
            "--sync-only",
        ]
    )
    assert rc_plain == 1
    stderr_text = capsys.readouterr().err
    assert "DATA_DIR_NOT_WRITABLE" in stderr_text
    assert "Traceback" not in stderr_text
    assert "--data-dir" in stderr_text

    # 2. PermissionError from os.open on writable dir fails fast (< 1s, no TMP_MAX)
    blocked_dir = tmp_path / "blocked-dir"
    blocked_dir.mkdir()
    import harness.core.slp_data_dir as slp_data_dir_mod

    def _deny_open(*_args: object, **_kwargs: object) -> int:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(slp_data_dir_mod.os, "open", _deny_open)

    t0 = time.monotonic()
    with pytest.raises(SlpDbOpenError) as exc_info:
        preflight_writable_dir(blocked_dir)
    assert time.monotonic() - t0 < 1.0
    assert exc_info.value.code == "DATA_DIR_NOT_WRITABLE"
    assert "-wal/-shm" in exc_info.value.reason

    t1 = time.monotonic()
    rc_perm = review_main(
        [
            unit,
            "--tid",
            tid,
            "--root",
            str(repo),
            "--data-dir",
            str(blocked_dir),
            "--sync-only",
            "--json",
        ]
    )
    assert time.monotonic() - t1 < 1.0
    assert rc_perm == 1
    perm_json = json.loads(capsys.readouterr().out)
    assert perm_json["status"] == "ERROR"
    assert perm_json["error"] == "DATA_DIR_NOT_WRITABLE"
    assert "-wal/-shm" in perm_json["reason"]
    monkeypatch.undo()

    # 3. WAL open sqlite3.OperationalError triggers SQLITE_OPEN_FAILED cleanly
    wal_dir = tmp_path / "wal-fail-dir"
    wal_dir.mkdir()
    wal_db = wal_dir / "slp-graph.db"
    init_conn = sqlite3.connect(str(wal_db))
    init_conn.execute("PRAGMA journal_mode = WAL")
    init_conn.execute("CREATE TABLE IF NOT EXISTS keep_me (id TEXT PRIMARY KEY)")
    init_conn.commit()
    init_conn.close()

    class _FailWalConn:
        row_factory: object = None

        def execute(self, sql: str) -> object:
            if "journal_mode" in sql.lower():
                raise sqlite3.OperationalError("unable to open database file")
            return None

        def executescript(self, _sql: str) -> object:
            raise sqlite3.OperationalError("unable to open database file")

        def close(self) -> None:
            return None

    monkeypatch.setattr(
        slp_data_dir_mod.sqlite3,
        "connect",
        lambda *_a, **_kw: _FailWalConn(),
    )
    rc_wal = review_main(
        [
            unit,
            "--tid",
            tid,
            "--root",
            str(repo),
            "--data-dir",
            str(wal_dir),
            "--sync-only",
            "--json",
        ]
    )
    assert rc_wal == 1
    wal_json = json.loads(capsys.readouterr().out)
    assert wal_json["status"] == "ERROR"
    assert wal_json["error"] == "SQLITE_OPEN_FAILED"
    assert wal_json["db_path"] == str(wal_db.resolve())
    assert SLP_DATA_DIR_ENV in wal_json["hint"]
    monkeypatch.undo()

    # 4. Real read-only existing WAL slp-graph.db triggers SQLITE_OPEN_FAILED cleanly
    ro_db_dir = tmp_path / "ro-db-dir"
    assert (
        review_main(
            [
                unit,
                "--tid",
                tid,
                "--root",
                str(repo),
                "--data-dir",
                str(ro_db_dir),
                "--sync-only",
                "--json",
            ]
        )
        == 0
    )
    capsys.readouterr()
    ro_db_path = ro_db_dir / "slp-graph.db"
    os.chmod(ro_db_path, 0o444)
    try:
        rc_ro = review_main(
            [
                unit,
                "--tid",
                tid,
                "--root",
                str(repo),
                "--data-dir",
                str(ro_db_dir),
                "--sync-only",
                "--json",
            ]
        )
        assert rc_ro == 1
        ro_out = capsys.readouterr()
        assert "Traceback" not in ro_out.err
        ro_json = json.loads(ro_out.out)
        assert ro_json["status"] == "ERROR"
        assert ro_json["error"] == "SQLITE_OPEN_FAILED"
        assert ro_json["db_path"] == str(ro_db_path.resolve())
        assert SLP_DATA_DIR_ENV in ro_json["hint"]
    finally:
        os.chmod(ro_db_path, 0o644)


def test_concurrent_wal_safety_and_core_sync_manifest(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Seed active WAL DB with pre-existing assignment row and keep a reader open
    wal_dir = tmp_path / "active-wal"
    wal_dir.mkdir()
    db_path = wal_dir / "slp-graph.db"
    schema_seed = """
    CREATE TABLE assignments (
      id TEXT PRIMARY KEY,
      workspace_path TEXT NOT NULL DEFAULT '',
      title TEXT NOT NULL,
      objective TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'ACTIVE',
      pattern TEXT NOT NULL DEFAULT 'network',
      brief_revision INTEGER NOT NULL DEFAULT 1,
      constraints_json TEXT NOT NULL DEFAULT '[]',
      acceptance_criteria_json TEXT NOT NULL DEFAULT '[]',
      unknowns_json TEXT NOT NULL DEFAULT '[]',
      owner_role TEXT NOT NULL DEFAULT 'lead',
      owner_conversation_id TEXT,
      handoff_offer_json TEXT,
      handoff_history_json TEXT NOT NULL DEFAULT '[]',
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );
    """
    node_conn = sqlite3.connect(str(db_path))
    node_conn.execute("PRAGMA busy_timeout = 5000")
    node_conn.execute("PRAGMA journal_mode = WAL")
    node_conn.executescript(schema_seed)
    node_conn.execute(
        "INSERT INTO assignments ("
        "id, workspace_path, title, objective, created_at, updated_at"
        ") VALUES ("
        "'asgn_existing', '/other', 'Existing', 'Stay intact', "
        "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'"
        ")"
    )
    node_conn.commit()

    # Check open_slp_database sets busy_timeout=5000 & WAL mode cleanly
    chk_conn, chk_path = open_slp_database(
        wal_dir,
        "CREATE TABLE IF NOT EXISTS _t (id TEXT PRIMARY KEY);",
    )
    try:
        assert chk_path == db_path
        assert chk_conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        assert chk_conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    finally:
        chk_conn.close()

    # Sync clean repo (zero rejected media) while node_conn holds an open WAL handle
    repo = tmp_path / "clean-repo"
    unit = "clean_mod"
    tid = "T-CLEAN-01"
    spec_dir = repo / "docs" / "02_specs" / unit
    spec_dir.mkdir(parents=True, exist_ok=True)
    (spec_dir / "ac_contract.json").write_text(
        json.dumps(
            {
                "task_id": tid,
                "target_unit": unit,
                "ui_probe": {"mode": "full_flow"},
                "acceptance_criteria": [
                    {"ac_id": "AC-01", "description": "Clean WAL sync."}
                ],
            }
        ),
        encoding="utf-8",
    )
    run_dir = repo / ".harness" / "runs" / tid
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "AC-01.png").write_bytes(b"\x89PNG\r\n\x1a\nwal-png")
    (run_dir / "proof_state.json").write_text(
        json.dumps(
            {
                "status": "PROVED",
                "task_id": tid,
                "target_unit": unit,
                "commit_sha": "deadbeef",
                "quantitative_proof": {
                    "ui_ux_metrics": {"screenshots": [f".harness/runs/{tid}/AC-01.png"]}
                },
            }
        ),
        encoding="utf-8",
    )

    try:
        pset = load_plugins(PLUGINS_ROOT, ["desk-ui", "final-review"])
        fr_plugin = next(p for p in pset.plugins if p.plugin_id == "final-review")
        review_main = load_entrypoint_callable(fr_plugin, "scripts/review_ui.py:main")
        rc = review_main(
            [
                unit,
                "--tid",
                tid,
                "--root",
                str(repo),
                "--data-dir",
                str(wal_dir),
                "--sync-only",
                "--json",
            ]
        )
        assert rc == 0
        receipt = json.loads(capsys.readouterr().out)
        assert receipt["status"] == "SYNCED"
        assert receipt["rejected_media_count"] == 0
        assert receipt["media_count"] == 1

        rows = {
            r[0] for r in node_conn.execute("SELECT id FROM assignments").fetchall()
        }
        assert "asgn_existing" in rows
        assert receipt["assignment_id"] in rows
    finally:
        node_conn.close()

    # AC-05: core has zero plugin/odoo imports and helper is covered by install manifest
    assert scan_core_imports(REPO_ROOT) == []
    manifest_text = (REPO_ROOT / "scripts" / "harness-install-files.txt").read_text(
        encoding="utf-8"
    )
    assert "harness/core/**/*.py" in manifest_text


def test_review_ui_posix_paths_and_invalid_port(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, unit, tid, _, _ = _seed_temp_repo(tmp_path)
    data_dir = tmp_path / "posix-slp-data"
    pset = load_plugins(PLUGINS_ROOT, ["desk-ui", "final-review"])
    by_id = {p.plugin_id: p for p in pset.plugins}
    desk_main = load_entrypoint_callable(by_id["desk-ui"], "scripts/desk_cli.py:main")
    review_main = load_entrypoint_callable(
        by_id["final-review"], "scripts/review_ui.py:main"
    )
    slp_dir = _make_fake_slp_dir(tmp_path)

    # Sync writes forward-slash POSIX paths matching slp-graph lookups
    rc = review_main(
        [
            unit,
            "--tid",
            tid,
            "--root",
            str(repo),
            "--data-dir",
            str(data_dir),
            "--sync-only",
            "--json",
        ]
    )
    assert rc == 0
    receipt = json.loads(capsys.readouterr().out)
    conn = sqlite3.connect(receipt["db_path"])
    conn.row_factory = sqlite3.Row
    try:
        asgn = conn.execute(
            "SELECT id, workspace_path FROM assignments WHERE id = ?",
            (receipt["assignment_id"],),
        ).fetchone()
        assert asgn is not None
        assert "\\" not in asgn["workspace_path"]
        assert asgn["workspace_path"] == repo.resolve().as_posix()

        # Matches slp-graph LOWER(workspace_path) = LOWER(?) filter
        matched = conn.execute(
            "SELECT id FROM assignments WHERE LOWER(workspace_path) = LOWER(?)",
            (repo.resolve().as_posix(),),
        ).fetchone()
        assert matched is not None
        assert matched["id"] == receipt["assignment_id"]

        media_rows = conn.execute(
            "SELECT file_path FROM media_artifacts WHERE assignment_id = ?",
            (receipt["assignment_id"],),
        ).fetchall()
        assert len(media_rows) == 2
        for row in media_rows:
            assert "\\" not in row["file_path"]
    finally:
        conn.close()

    # Re-sync against a legacy backslash workspace_path/file_path row stays idempotent
    conn = sqlite3.connect(receipt["db_path"])
    try:
        conn.execute(
            "UPDATE assignments SET workspace_path = ? WHERE id = ?",
            (str(repo.resolve()), receipt["assignment_id"]),
        )
        conn.execute(
            "UPDATE media_artifacts SET file_path = REPLACE(file_path, '/', '\\') "
            "WHERE assignment_id = ?",
            (receipt["assignment_id"],),
        )
        conn.commit()
    finally:
        conn.close()

    assert (
        review_main(
            [
                unit,
                "--tid",
                tid,
                "--root",
                str(repo),
                "--data-dir",
                str(data_dir),
                "--sync-only",
                "--json",
            ]
        )
        == 0
    )
    receipt2 = json.loads(capsys.readouterr().out)
    assert receipt2["assignment_id"] == receipt["assignment_id"]
    assert receipt2["media_count"] == 2

    # Invalid ports fail cleanly in both desk_cli and review_ui
    for bad_port in ("0", "70000"):
        rc_desk = desk_main(
            [
                "--port",
                bad_port,
                "--slp-plugin-dir",
                str(slp_dir),
                "--dry-run",
                "--json",
            ]
        )
        assert rc_desk == 1
        out_desk = capsys.readouterr()
        assert "Traceback" not in out_desk.err
        assert json.loads(out_desk.out)["error"] == "INVALID_PORT"

        rc_rev = review_main(
            [
                unit,
                "--tid",
                tid,
                "--port",
                bad_port,
                "--root",
                str(repo),
                "--data-dir",
                str(data_dir),
                "--sync-only",
                "--json",
            ]
        )
        assert rc_rev == 1
        out_rev = capsys.readouterr()
        assert "Traceback" not in out_rev.err
        assert json.loads(out_rev.out)["error"] == "INVALID_PORT"


def test_review_ui_security_containment_and_cross_repo_isolation(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pset = load_plugins(PLUGINS_ROOT, ["desk-ui", "final-review"])
    fr_plugin = next(p for p in pset.plugins if p.plugin_id == "final-review")
    review_main = load_entrypoint_callable(fr_plugin, "scripts/review_ui.py:main")
    hook_fn = load_entrypoint_callable(
        fr_plugin, "scripts/review_hook.py:render_final_review_section"
    )

    repo_a, unit, tid, _, _ = _seed_temp_repo(tmp_path / "a")
    repo_b, _, _, _, _ = _seed_temp_repo(tmp_path / "b")
    data_dir = tmp_path / "shared-slp-data"

    # F-02: media outside .harness/{runs,evidence} inside repo root must be rejected
    secret_doc = repo_a / "docs" / "00_raw_inputs" / "confidential.png"
    secret_doc.parent.mkdir(parents=True, exist_ok=True)
    secret_doc.write_bytes(b"\x89PNG\r\n\x1a\nconfidential")
    proof_path = repo_a / ".harness" / "runs" / tid / "proof_state.json"
    proof = json.loads(proof_path.read_text(encoding="utf-8"))
    proof["quantitative_proof"]["ui_ux_metrics"]["screenshots"].append(
        "docs/00_raw_inputs/confidential.png"
    )
    proof_path.write_text(json.dumps(proof), encoding="utf-8")

    # F-08: 1-digit and 4-digit AC keys are captured alongside 2-3 digit keys
    run_a = repo_a / ".harness" / "runs" / tid
    (run_a / "AC-1-early.png").write_bytes(b"\x89PNG\r\n\x1a\nac1")
    (run_a / "AC-1000-late.png").write_bytes(b"\x89PNG\r\n\x1a\nac1000")

    # F-01: traversal and injection identifiers fail closed in CLI and hook
    for bad_unit, bad_tid in (
        ("../../../outside", tid),
        (unit, "../../../outside"),
        (unit, str(tmp_path)),
        ("demo$(id)", tid),
        (unit, "T-1; whoami"),
    ):
        rc_bad = review_main(
            [
                bad_unit,
                "--tid",
                bad_tid,
                "--root",
                str(repo_a),
                "--data-dir",
                str(data_dir),
                "--sync-only",
                "--json",
            ]
        )
        assert rc_bad == 1
        assert json.loads(capsys.readouterr().out)["error"] == "INVALID_IDENTIFIER"
        with pytest.raises(ValueError, match="Invalid"):
            hook_fn(
                {
                    "repo_root": str(repo_a),
                    "target_unit": bad_unit,
                    "task_id": bad_tid,
                    "proof_state": proof,
                }
            )

    # F-05: missing web.mjs without --sync-only fails BEFORE creating DB
    no_db_dir = tmp_path / "untouched-db-dir"
    rc_missing = review_main(
        [
            unit,
            "--tid",
            tid,
            "--root",
            str(repo_a),
            "--data-dir",
            str(no_db_dir),
            "--slp-plugin-dir",
            str(tmp_path / "no-such-plugin"),
            "--json",
        ]
    )
    assert rc_missing == 1
    assert json.loads(capsys.readouterr().out)["error"] == "SLP_PLUGIN_NOT_FOUND"
    assert not (no_db_dir / "slp-graph.db").exists()

    # F-03: same unit & tid across two repos get distinct assignment IDs
    assert (
        review_main(
            [
                unit,
                "--tid",
                tid,
                "--root",
                str(repo_a),
                "--data-dir",
                str(data_dir),
                "--sync-only",
                "--json",
            ]
        )
        == 0
    )
    rec_a = json.loads(capsys.readouterr().out)
    assert rec_a["media_count"] == 4

    assert (
        review_main(
            [
                unit,
                "--tid",
                tid,
                "--root",
                str(repo_b),
                "--data-dir",
                str(data_dir),
                "--sync-only",
                "--json",
            ]
        )
        == 0
    )
    rec_b = json.loads(capsys.readouterr().out)
    assert rec_a["assignment_id"] != rec_b["assignment_id"]
    assert rec_b["media_count"] == 2

    hook_out = hook_fn(
        {
            "repo_root": str(repo_a),
            "target_unit": unit,
            "task_id": tid,
            "proof_state": proof,
        }
    )
    assert "confidential.png" not in hook_out["markdown"]
    assert hook_out["media_count"] == 4

    # F-06: in-place screenshot overwrite updates sha256 & byte_size
    new_bytes = b"\x89PNG\r\n\x1a\nupdated-ac1-bytes-longer"
    (run_a / "AC-1-early.png").write_bytes(new_bytes)
    assert (
        review_main(
            [
                unit,
                "--tid",
                tid,
                "--root",
                str(repo_a),
                "--data-dir",
                str(data_dir),
                "--sync-only",
                "--json",
            ]
        )
        == 0
    )
    capsys.readouterr()

    conn = sqlite3.connect(rec_a["db_path"])
    conn.row_factory = sqlite3.Row
    try:
        ac_keys = {
            r["ac_key"]
            for r in conn.execute(
                "SELECT ac_key FROM media_artifacts WHERE assignment_id = ?",
                (rec_a["assignment_id"],),
            ).fetchall()
        }
        assert {"AC-1", "AC-01", "AC-02", "AC-1000"} == ac_keys
        ac1_row = conn.execute(
            "SELECT sha256, byte_size FROM media_artifacts "
            "WHERE assignment_id = ? AND ac_key = 'AC-1'",
            (rec_a["assignment_id"],),
        ).fetchone()
        assert ac1_row["sha256"] == hashlib.sha256(new_bytes).hexdigest()
        assert ac1_row["byte_size"] == len(new_bytes)
        media_b = conn.execute(
            "SELECT file_path FROM media_artifacts WHERE assignment_id = ?",
            (rec_b["assignment_id"],),
        ).fetchall()
        assert len(media_b) == 2
        assert all(repo_b.resolve().as_posix() in r["file_path"] for r in media_b)
        assert not any(
            "confidential.png" in r["file_path"]
            for r in conn.execute("SELECT file_path FROM media_artifacts").fetchall()
        )
    finally:
        conn.close()

    # F-07: empty plugin_data dir must not beat populated default dir
    fake_home = tmp_path / "home-f07"
    (fake_home / PLUGIN_DATA_REL).mkdir(parents=True, exist_ok=True)
    default_db_dir = fake_home / DEFAULT_DATA_REL
    default_db_dir.mkdir(parents=True, exist_ok=True)
    (default_db_dir / "slp-graph.db").write_bytes(b"")
    resolved_f07 = resolve_slp_data_dir(None, home=fake_home, env={})
    assert resolved_f07.source == "default"
    assert resolved_f07.path == default_db_dir.resolve()

    # F-09: corrupt non-SQLite DB returns structured SQLITE_OPEN_FAILED cleanly
    corrupt_dir = tmp_path / "corrupt-db-dir"
    corrupt_dir.mkdir()
    (corrupt_dir / "slp-graph.db").write_bytes(b"not a sqlite database file")
    rc_corrupt = review_main(
        [
            unit,
            "--tid",
            tid,
            "--root",
            str(repo_a),
            "--data-dir",
            str(corrupt_dir),
            "--sync-only",
            "--json",
        ]
    )
    assert rc_corrupt == 1
    out_corrupt = capsys.readouterr()
    assert "Traceback" not in out_corrupt.err
    assert json.loads(out_corrupt.out)["error"] == "SQLITE_OPEN_FAILED"


def test_review_ui_residuals_ac_pattern_slug_media_and_symlink_roots(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from harness.core.plugin_loader import load_module_from_path

    pset = load_plugins(PLUGINS_ROOT, ["desk-ui", "final-review"])
    fr_plugin = next(p for p in pset.plugins if p.plugin_id == "final-review")
    review_mod = load_module_from_path(
        fr_plugin.plugin_dir / "scripts" / "review_ui.py",
        mod_name="_test_review_ui_residuals",
    )
    review_main = review_mod.main
    hook_fn = load_entrypoint_callable(
        fr_plugin, "scripts/review_hook.py:render_final_review_section"
    )

    # 1. AC_PATTERN handles underscore boundaries without false prefix/suffix hits
    assert review_mod._extract_ac_key("AC-01_shot.png") == "AC-01"
    assert review_mod._extract_ac_key("shot_AC-02_after.png") == "AC-02"
    assert review_mod._extract_ac_key("AC-1.png") == "AC-1"
    assert review_mod._extract_ac_key("AC-1000.webm") == "AC-1000"
    assert review_mod._extract_ac_key("MYAC-01.png") is None
    assert review_mod._extract_ac_key("AC-01a.png") is None

    # 2. Same-repo unit/tid differing only by '.' vs '_' get distinct assignment IDs
    repo = tmp_path / "repo"
    data_dir = tmp_path / "slp-data"
    for unit_name, tid_name, payload in (
        ("foo.bar", "T.1", b"\x89PNG\r\n\x1a\nalpha-dot"),
        ("foo_bar", "T_1", b"\x89PNG\r\n\x1a\nbeta-under"),
    ):
        spec_dir = repo / "docs" / "02_specs" / unit_name
        spec_dir.mkdir(parents=True, exist_ok=True)
        (spec_dir / "ac_contract.json").write_text(
            json.dumps({"task_id": tid_name, "target_unit": unit_name}),
            encoding="utf-8",
        )
        run_dir = repo / ".harness" / "runs" / tid_name
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "AC-01_shot.png").write_bytes(payload)
        (run_dir / "proof_state.json").write_text(
            json.dumps({"status": "PROVED", "task_id": tid_name}),
            encoding="utf-8",
        )

    assert (
        review_main(
            [
                "foo.bar",
                "--tid",
                "T.1",
                "--root",
                str(repo),
                "--data-dir",
                str(data_dir),
                "--sync-only",
                "--json",
            ]
        )
        == 0
    )
    rec_dot = json.loads(capsys.readouterr().out)
    assert (
        review_main(
            [
                "foo_bar",
                "--tid",
                "T_1",
                "--root",
                str(repo),
                "--data-dir",
                str(data_dir),
                "--sync-only",
                "--json",
            ]
        )
        == 0
    )
    rec_under = json.loads(capsys.readouterr().out)
    assert rec_dot["assignment_id"] != rec_under["assignment_id"]

    # 3. Two-pass _sync_media preserves B(H1) when A is overwritten H1 -> H2
    run_dot = repo / ".harness" / "runs" / "T.1"
    h1_bytes = b"\x89PNG\r\n\x1a\nalpha-dot"
    h2_bytes = b"\x89PNG\r\n\x1a\nalpha-v2-updated"
    (run_dot / "AC-01_shot.png").write_bytes(h2_bytes)
    (run_dot / "AC-02_reused.png").write_bytes(h1_bytes)
    assert (
        review_main(
            [
                "foo.bar",
                "--tid",
                "T.1",
                "--root",
                str(repo),
                "--data-dir",
                str(data_dir),
                "--sync-only",
                "--json",
            ]
        )
        == 0
    )
    rec_reused = json.loads(capsys.readouterr().out)
    assert rec_reused["media_count"] == 2
    conn = sqlite3.connect(rec_dot["db_path"])
    conn.row_factory = sqlite3.Row
    try:
        rows = {
            r["ac_key"]: r["sha256"]
            for r in conn.execute(
                "SELECT ac_key, sha256 FROM media_artifacts WHERE assignment_id = ?",
                (rec_dot["assignment_id"],),
            ).fetchall()
        }
        assert rows == {
            "AC-01": hashlib.sha256(h2_bytes).hexdigest(),
            "AC-02": hashlib.sha256(h1_bytes).hexdigest(),
        }
    finally:
        conn.close()

    # 4. Deterministic OS-independent symlink guards (no WinError 1314 dependency)
    real_is_symlink = Path.is_symlink
    blocked_file = (run_dot / "AC-01_shot.png").resolve()
    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda self: (
            True
            if self.resolve(strict=False) == blocked_file
            else real_is_symlink(self)
        ),
    )
    hook_file_out = hook_fn(
        {
            "repo_root": str(repo),
            "target_unit": "foo.bar",
            "task_id": "T.1",
            "proof_state": {"status": "PROVED"},
        }
    )
    assert hook_file_out["media_count"] == 1
    assert "AC-01_shot.png" not in hook_file_out["markdown"]
    assert "AC-02_reused.png" in hook_file_out["markdown"]

    runs_root = (repo / ".harness" / "runs").resolve()
    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda self: (
            True if self.resolve(strict=False) == runs_root else real_is_symlink(self)
        ),
    )
    hook_dir_out = hook_fn(
        {
            "repo_root": str(repo),
            "target_unit": "foo.bar",
            "task_id": "T.1",
            "proof_state": {
                "status": "PROVED",
                "quantitative_proof": {
                    "ui_ux_metrics": {
                        "screenshots": [".harness/runs/T.1/AC-02_reused.png"]
                    }
                },
            },
        }
    )
    assert hook_dir_out["media_count"] == 0
    assert (
        review_main(
            [
                "foo.bar",
                "--tid",
                "T.1",
                "--root",
                str(repo),
                "--data-dir",
                str(tmp_path / "sym-slp-data"),
                "--sync-only",
                "--json",
            ]
        )
        == 0
    )
    sym_receipt = json.loads(capsys.readouterr().out)
    assert sym_receipt["media_count"] == 0

    # 5. Symlinked .harness/runs preserves explicit --tid over contract_tid,
    #    and symlinked .harness/evidence degrades cleanly without INVALID_IDENTIFIER
    ev_repo = tmp_path / "ev-sym-repo"
    ev_spec = ev_repo / "docs" / "02_specs" / "mod_ev"
    ev_spec.mkdir(parents=True, exist_ok=True)
    (ev_spec / "ac_contract.json").write_text(
        json.dumps({"task_id": "T-CONTRACT", "target_unit": "mod_ev"}),
        encoding="utf-8",
    )
    ev_runs = (ev_repo / ".harness" / "runs").resolve()
    ev_dir = (ev_repo / ".harness" / "evidence").resolve()
    (ev_runs / "T-REQ").mkdir(parents=True, exist_ok=True)
    (ev_dir / "latest-mod_ev.md").parent.mkdir(parents=True, exist_ok=True)
    (ev_dir / "latest-mod_ev.md").write_text(
        "**Overall Status**: PASS\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda self: (
            True
            if self.resolve(strict=False) in {ev_runs, ev_dir}
            else real_is_symlink(self)
        ),
    )
    assert (
        review_main(
            [
                "mod_ev",
                "--tid",
                "T-REQ",
                "--root",
                str(ev_repo),
                "--data-dir",
                str(tmp_path / "ev-sym-data"),
                "--sync-only",
                "--json",
            ]
        )
        == 0
    )
    ev_receipt = json.loads(capsys.readouterr().out)
    assert ev_receipt["task_id"] == "T-REQ"
    assert ev_receipt["media_count"] == 0
    assert "--tid T-REQ" in ev_receipt["approve_cmd"]
    monkeypatch.setattr(Path, "is_symlink", real_is_symlink)

    # 6. Real Windows NTFS junctions are rejected at root and nested levels
    if os.name == "nt":
        import _winapi

        j_repo = tmp_path / "junc-repo"
        priv_runs = j_repo / "private_runs"
        (priv_runs / "T-1").mkdir(parents=True, exist_ok=True)
        (priv_runs / "T-1" / "AC-03_secret.png").write_bytes(b"\x89PNG\r\n\x1a\nsec")
        (priv_runs / "T-1" / "proof_state.json").write_text(
            json.dumps({"status": "PROVED", "task_id": "T-1"}), encoding="utf-8"
        )
        alt_specs = j_repo / "alt_specs"
        (alt_specs / "mod_j").mkdir(parents=True, exist_ok=True)
        (alt_specs / "mod_j" / "ac_contract.json").write_text(
            json.dumps(
                {
                    "task_id": "T-1",
                    "target_unit": "mod_j",
                    "acceptance_criteria": [
                        {"ac_id": "AC-01", "description": "Should not load via junc."}
                    ],
                }
            ),
            encoding="utf-8",
        )
        (j_repo / ".harness").mkdir(parents=True, exist_ok=True)
        (j_repo / "docs").mkdir(parents=True, exist_ok=True)
        _winapi.CreateJunction(str(priv_runs), str(j_repo / ".harness" / "runs"))
        _winapi.CreateJunction(str(alt_specs), str(j_repo / "docs" / "02_specs"))

        assert (
            review_main(
                [
                    "mod_j",
                    "--tid",
                    "T-REQ",
                    "--root",
                    str(j_repo),
                    "--data-dir",
                    str(tmp_path / "junc-data"),
                    "--sync-only",
                    "--json",
                ]
            )
            == 0
        )
        j_receipt = json.loads(capsys.readouterr().out)
        assert j_receipt["task_id"] == "T-REQ"
        assert j_receipt["ac_count"] == 0
        assert j_receipt["media_count"] == 0
        assert (
            hook_fn(
                {
                    "repo_root": str(j_repo),
                    "target_unit": "mod_j",
                    "task_id": "T-1",
                    "proof_state": {"status": "PROVED"},
                }
            )["media_count"]
            == 0
        )

        # Nested junction inside real .harness/runs/<tid>/ pointing to another task
        nest_repo = tmp_path / "junc-nested-repo"
        t1_dir = nest_repo / ".harness" / "runs" / "T-1"
        t2_dir = nest_repo / ".harness" / "runs" / "T-2"
        t1_dir.mkdir(parents=True, exist_ok=True)
        t2_dir.mkdir(parents=True, exist_ok=True)
        (t1_dir / "AC-01_ok.png").write_bytes(b"\x89PNG\r\n\x1a\nok")
        (t2_dir / "AC-09_other.png").write_bytes(b"\x89PNG\r\n\x1a\nother")
        _winapi.CreateJunction(str(t2_dir), str(t1_dir / "sub_junc"))

        assert (
            review_main(
                [
                    "mod_n",
                    "--tid",
                    "T-1",
                    "--root",
                    str(nest_repo),
                    "--data-dir",
                    str(tmp_path / "junc-nested-data"),
                    "--sync-only",
                    "--json",
                ]
            )
            == 0
        )
        jn_receipt = json.loads(capsys.readouterr().out)
        assert jn_receipt["media_count"] == 1
        hn_out = hook_fn(
            {
                "repo_root": str(nest_repo),
                "target_unit": "mod_n",
                "task_id": "T-1",
                "proof_state": {"status": "PROVED"},
            }
        )
        assert hn_out["media_count"] == 1
        assert "AC-09_other.png" not in hn_out["markdown"]
