"""Tests for Stage 3 T-027 multi-project fleet runner, retry, preview, and sync apply."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

SCRIPTS = Path(__file__).resolve().parents[1] / "harness/plugins/paseo-slp/scripts"
sys.path.insert(0, str(SCRIPTS))

import fleet
import fleet_cli
import fleet_sync

from harness.hooks.pre_tool_guard import legacy_guard
from harness.installer import PROVENANCE_REL
from harness.projects import (
    ProjectEntry,
    list_projects,
    register_project,
    sync_projects,
    unregister_project,
)


def _init_repo(path: Path, *, version: str = "19.0", remote: bool = False) -> str:
    path.mkdir(parents=True, exist_ok=True)
    rel_dir = path / "01_base/community/odoo"
    rel_dir.mkdir(parents=True, exist_ok=True)
    (rel_dir / "release.py").write_text(f"serie = '{version}'\n", encoding="utf-8")
    (path / "README.md").write_text(f"# {path.name}\n", encoding="utf-8")
    subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=path, check=True)
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)
    if remote:
        bare = path.parent / f"{path.name}.git"
        subprocess.run(["git", "init", "--bare", "-b", "main", str(bare)], check=True, capture_output=True)
        subprocess.run(["git", "remote", "add", "origin", str(bare)], cwd=path, check=True)
        subprocess.run(["git", "push", "-u", "origin", "main"], cwd=path, check=True, capture_output=True)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=path, text=True).strip()


def _write_central(root: Path, *, outer_loop_enabled: bool = True) -> Path:
    (root / "harness").mkdir(parents=True, exist_ok=True)
    cfg = {"outer_loop": {"enabled": outer_loop_enabled, "max_parallel_agents": 2}}
    (root / "harness/config.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
    (root / "AGENTS.md").write_text("<!-- HARNESS:BEGIN -->\nCore\n<!-- HARNESS:END -->\n", encoding="utf-8")
    (root / "scripts").mkdir(parents=True, exist_ok=True)
    (root / "scripts/harness-install-files.txt").write_text("AGENTS.md\n", encoding="utf-8")
    return root / ".harness/projects.yaml"


def test_fleet_ac01_deterministic_order(tmp_path: Path) -> None:
    central = tmp_path / "central"
    reg = _write_central(central)
    repo_b = tmp_path / "repo_b"
    repo_a = tmp_path / "repo_a"
    _init_repo(repo_b, version="19.0")
    _init_repo(repo_a, version="18.0")
    register_project(ProjectEntry("beta", str(repo_b), "19.0"), registry_path=reg)
    register_project(ProjectEntry("alpha", str(repo_a), "18.0"), registry_path=reg)

    first = fleet.plan_fleet(central, reg, fleet.FleetRequest("premerge", projects=("beta", "alpha")))
    second = fleet.plan_fleet(central, reg, fleet.FleetRequest("premerge", projects=("alpha", "beta")))
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first["status"] == "READY"
    assert [row["name"] for row in first["projects"]] == ["alpha", "beta"]


def test_fleet_ac02_preflight_rejects_bad_registrations(tmp_path: Path) -> None:
    central = tmp_path / "central"
    reg = _write_central(central)
    good = tmp_path / "good"
    _init_repo(good, version="19.0")
    dirty = tmp_path / "dirty"
    _init_repo(dirty, version="19.0")
    (dirty / "untracked.txt").write_text("dirty\n", encoding="utf-8")
    wrong_ver = tmp_path / "wrong_ver"
    _init_repo(wrong_ver, version="17.0")
    non_git = tmp_path / "non_git"
    non_git.mkdir()

    register_project(ProjectEntry("a_good", str(good), "19.0"), registry_path=reg)
    register_project(ProjectEntry("b_dup", str(good), "19.0"), registry_path=reg)
    register_project(ProjectEntry("c_missing", str(tmp_path / "missing"), "19.0"), registry_path=reg)
    register_project(ProjectEntry("d_dirty", str(dirty), "19.0"), registry_path=reg)
    register_project(ProjectEntry("e_series", str(wrong_ver), "19.0"), registry_path=reg)
    register_project(ProjectEntry("f_nongit", str(non_git), "auto"), registry_path=reg)

    plan = fleet.plan_fleet(central, reg, fleet.FleetRequest("premerge"))
    assert plan["status"] == "BLOCKED"
    reasons = {item["name"]: item["reason"] for item in plan["errors"]}
    assert reasons["b_dup"] == "duplicate_repo"
    assert reasons["c_missing"] == "missing_path"
    assert reasons["d_dirty"] == "dirty_worktree"
    assert reasons["e_series"] == "wrong_series"
    assert reasons["f_nongit"] == "not_git_repo"

    with pytest.raises(ValueError, match="preflight failed"):
        fleet.run_fleet(fleet.FleetTarget(central, reg), fleet.FleetRequest("premerge"), "blocked-run")
    assert not (central / ".harness/runs/s3-fleet/blocked-run").exists()


def test_fleet_ac02_rejects_symlink_registration(tmp_path: Path) -> None:
    central = tmp_path / "central"
    reg = _write_central(central)
    real = tmp_path / "real"
    _init_repo(real, version="19.0")
    link = tmp_path / "link_repo"
    try:
        link.symlink_to(real, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlink privilege unavailable: {exc}")
    # Write raw registry entry bypassing register_project().resolve()
    reg.parent.mkdir(parents=True, exist_ok=True)
    reg.write_text(
        yaml.safe_dump({"schema_version": 1, "projects": {"sym": {"path": str(link), "version": "19.0", "edition": "auto"}}}),
        encoding="utf-8",
    )
    plan = fleet.plan_fleet(central, reg, fleet.FleetRequest("premerge"))
    assert plan["status"] == "BLOCKED"
    assert plan["errors"][0]["reason"] == "symlink_path"


def test_fleet_ac02_rejects_traversal_project_name(tmp_path: Path) -> None:
    central = tmp_path / "central"
    reg = _write_central(central)
    real = tmp_path / "real"
    _init_repo(real, version="19.0")
    reg.parent.mkdir(parents=True, exist_ok=True)
    reg.write_text(
        yaml.safe_dump({"schema_version": 1, "projects": {"../escape": {"path": str(real), "version": "19.0", "edition": "auto"}}}),
        encoding="utf-8",
    )
    plan = fleet.plan_fleet(central, reg, fleet.FleetRequest("premerge"))
    assert plan["status"] == "BLOCKED"
    assert plan["errors"][0]["reason"] == "invalid_project_name"


def test_fleet_ac03_ac04_isolated_worktrees_and_bounded_report(tmp_path: Path) -> None:
    central = tmp_path / "central"
    reg = _write_central(central)
    alpha = tmp_path / "alpha"
    beta = tmp_path / "beta"
    sha_a = _init_repo(alpha, version="19.0")
    sha_b = _init_repo(beta, version="19.0")
    register_project(ProjectEntry("alpha", str(alpha), "19.0"), registry_path=reg)
    register_project(ProjectEntry("beta", str(beta), "19.0"), registry_path=reg)

    seen_wt: dict[str, Path] = {}

    def fake_exec(worktree: Path, row: dict, cmd: list[str]) -> tuple[int, str]:
        seen_wt[row["name"]] = worktree
        assert cmd[:4] == ["uv", "run", "odoo-harness", "verify"]
        (worktree / "scratch.tmp").write_text("isolated\n", encoding="utf-8")
        ev = worktree / ".harness/evidence/latest-demo_mod.md"
        ev.parent.mkdir(parents=True, exist_ok=True)
        ev.write_text("ok\n", encoding="utf-8")
        return 0, "X" * 5000

    report = fleet.run_fleet(
        fleet.FleetTarget(central, reg),
        fleet.FleetRequest("verify", module="demo_mod"),
        "isolated-run",
        executor=fake_exec,
    )
    assert report["status"] == "PASS"
    assert seen_wt["alpha"] != seen_wt["beta"]
    assert not (alpha / "scratch.tmp").exists()
    assert not (beta / "scratch.tmp").exists()
    assert not seen_wt["alpha"].exists()
    assert report["results"]["alpha"]["revision"] == sha_a
    assert report["results"]["beta"]["revision"] == sha_b
    assert report["results"]["alpha"]["evidence_path"] == ".harness/evidence/latest-demo_mod.md"
    assert len(report["results"]["alpha"]["output_summary"]) < 4050
    assert report["results"]["alpha"]["output_summary"].endswith("[truncated]")


def test_fleet_windows_longpaths_is_process_only_for_worktree_checkout(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    worktree = tmp_path / "worktree"

    windows_command = fleet._git_invocation(
        repo,
        ["worktree", "add", "--detach", str(worktree), "a" * 40],
        windows=True,
    )
    assert windows_command[:6] == [
        "git", "-C", str(repo), "-c", "core.longpaths=true", "worktree"
    ]
    assert windows_command[6:] == ["add", "--detach", str(worktree), "a" * 40]
    non_windows_command = fleet._git_invocation(
        repo,
        ["worktree", "add", "--detach", str(worktree), "a" * 40],
        windows=False,
    )
    assert non_windows_command == [
        "git", "-C", str(repo), "worktree", "add", "--detach", str(worktree), "a" * 40
    ]
    assert fleet._git_invocation(
        repo, ["worktree", "prune"], windows=True
    ) == ["git", "-C", str(repo), "worktree", "prune"]


def test_fleet_rejects_worktree_target_outside_declared_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = tmp_path / "repo"
    revision = _init_repo(repo)
    root = tmp_path / "worktrees"
    root.mkdir()
    row = {
        "name": "../outside",
        "toplevel": str(repo),
        "revision": revision,
        "command": ["check"],
    }
    calls: list[list[str]] = []

    def record_git(
        cwd: Path, args: list[str], timeout: int = 60
    ) -> tuple[int, str, str]:
        calls.append(args)
        return 1, "", "unexpected git call"

    monkeypatch.setattr(fleet, "_git_cmd", record_git)
    result = fleet._execute_project_worktree(
        row, root, None, lambda *_: (0, "unexpected executor call")
    )
    assert result["status"] == "FAIL"
    assert result["reason"] == "worktree_path_escape"
    assert calls == []
    assert not (tmp_path / "outside").exists()


def test_fleet_ac07_partial_failure_and_selective_retry(tmp_path: Path) -> None:
    central = tmp_path / "central"
    reg = _write_central(central)
    for name in ("p1", "p2", "p3"):
        repo = tmp_path / name
        _init_repo(repo, version="19.0")
        register_project(ProjectEntry(name, str(repo), "19.0"), registry_path=reg)

    calls: list[str] = []

    def first_exec(_wt: Path, row: dict, _cmd: list[str]) -> tuple[int, str]:
        calls.append(row["name"])
        if row["name"] == "p2":
            return 1, "boom"
        return 0, "ok"

    report = fleet.run_fleet(
        fleet.FleetTarget(central, reg),
        fleet.FleetRequest("premerge", fail_fast=True),
        "partial-run",
        executor=first_exec,
    )
    assert report["status"] == "FAIL"
    assert calls == ["p1", "p2"]
    assert report["results"]["p1"]["status"] == "PASS"
    assert report["results"]["p2"]["status"] == "FAIL"
    assert report["results"]["p3"]["status"] == "NOT_RUN"

    with pytest.raises(ValueError, match="already-passing"):
        fleet.retry_fleet(
            fleet.FleetTarget(central, reg), "partial-run", projects=("p1",), executor=first_exec,
        )

    retry_calls: list[str] = []

    def retry_exec(_wt: Path, row: dict, _cmd: list[str]) -> tuple[int, str]:
        retry_calls.append(row["name"])
        return 0, "fixed"

    retried = fleet.retry_fleet(fleet.FleetTarget(central, reg), "partial-run", executor=retry_exec)
    assert retry_calls == ["p2", "p3"]
    assert retried["status"] == "PASS"
    assert retried["results"]["p1"]["output_summary"] == "ok"
    assert retried["results"]["p2"]["output_summary"] == "fixed"


def test_fleet_ac07_worktree_add_timeout_cleans_orphan_and_continues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    central = tmp_path / "central"
    reg = _write_central(central)
    for name in ("p1", "p2"):
        repo = tmp_path / name
        _init_repo(repo, version="19.0")
        register_project(ProjectEntry(name, str(repo), "19.0"), registry_path=reg)

    original_git_cmd = fleet._git_cmd
    def timeout_first_add(
        cwd: Path, args: list[str], timeout: int = 60
    ) -> tuple[int, str, str]:
        if args[:2] == ["worktree", "add"] and cwd == tmp_path / "p1":
            orphan = Path(args[3])
            orphan.mkdir(parents=True)
            raise subprocess.TimeoutExpired(["git", *args], timeout)
        return original_git_cmd(cwd, args, timeout=timeout)

    monkeypatch.setattr(fleet, "_git_cmd", timeout_first_add)
    report = fleet.run_fleet(
        fleet.FleetTarget(central, reg), fleet.FleetRequest("premerge"), "timeout-run",
        executor=lambda _wt, _row, _cmd: (0, "ok"),
    )
    assert report["status"] == "FAIL"
    assert report["results"]["p1"]["status"] == "FAIL"
    assert report["results"]["p1"]["reason"] == "TimeoutExpired"
    assert report["results"]["p2"]["status"] == "PASS"
    assert report["status"] != "RUNNING"
    assert not (central / ".harness/runs/s3-fleet/timeout-run/worktrees/p1").exists()
    report_path = central / ".harness/runs/s3-fleet/timeout-run/report.json"
    persisted = json.loads(report_path.read_text(encoding="utf-8"))
    assert persisted["status"] == "FAIL"


def test_fleet_ac07_nonzero_add_and_remove_failure_are_structured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = tmp_path / "repo"
    revision = _init_repo(repo)
    root = tmp_path / "worktrees"
    root.mkdir()
    target = root / "consumer"
    row = {
        "name": "consumer",
        "toplevel": str(repo),
        "revision": revision,
        "command": ["check"],
    }
    original_git_cmd = fleet._git_cmd

    def add_fails(
        cwd: Path, args: list[str], timeout: int = 60
    ) -> tuple[int, str, str]:
        if args[:2] == ["worktree", "add"]:
            target.mkdir()
            return 1, "", "simulated add failure"
        return original_git_cmd(cwd, args, timeout=timeout)

    monkeypatch.setattr(fleet, "_git_cmd", add_fails)
    failed_add = fleet._execute_project_worktree(row, root, None, lambda *_: (0, "ok"))
    assert failed_add["status"] == "FAIL"
    assert failed_add["reason"] == "worktree_creation_failed"
    assert not target.exists()

    monkeypatch.setattr(fleet, "_git_cmd", original_git_cmd)
    result = fleet._execute_project_worktree(
        row,
        root,
        None,
        lambda *_: (0, "ok"),
    )
    assert result["status"] == "PASS"

    def remove_fails(
        cwd: Path, args: list[str], timeout: int = 60
    ) -> tuple[int, str, str]:
        if args[:3] == ["worktree", "remove", "--force"]:
            return 1, "", "simulated remove failure"
        return original_git_cmd(cwd, args, timeout=timeout)

    monkeypatch.setattr(fleet, "_git_cmd", remove_fails)
    result = fleet._execute_project_worktree(row, root, None, lambda *_: (0, "ok"))
    assert result["status"] == "FAIL"
    assert result["reason"] == "worktree_cleanup_failed"
    assert "simulated remove failure" in result["output_summary"]
    assert target.exists()
    assert fleet._worktree_registered(repo, target)
    monkeypatch.setattr(fleet, "_git_cmd", original_git_cmd)
    assert fleet._cleanup_worktree(repo, root, target) == []
    assert not target.exists()
    assert not fleet._worktree_registered(repo, target)


def test_fleet_ac07_locked_worktree_is_preserved_and_reports_failure(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    revision = _init_repo(repo)
    root = tmp_path / "worktrees"
    root.mkdir()
    target = root / "consumer"
    row = {
        "name": "consumer",
        "toplevel": str(repo),
        "revision": revision,
        "command": ["check"],
    }

    def lock_worktree(worktree: Path, _row: dict, _cmd: list[str]) -> tuple[int, str]:
        subprocess.run(
            ["git", "-C", str(repo), "worktree", "lock", str(worktree)],
            check=True,
            capture_output=True,
        )
        return 0, "checks passed"

    try:
        result = fleet._execute_project_worktree(row, root, None, lock_worktree)
        assert result["status"] == "FAIL"
        assert result["exit_code"] != 0
        assert result["reason"] == "worktree_cleanup_failed"
        assert "locked" in result["output_summary"]
        assert target.is_dir()
        assert fleet._worktree_registered(repo, target)
    finally:
        subprocess.run(
            ["git", "-C", str(repo), "worktree", "unlock", str(target)],
            check=True,
            capture_output=True,
        )
        assert fleet._cleanup_worktree(repo, root, target) == []
    assert not target.exists()
    assert not fleet._worktree_registered(repo, target)


def test_fleet_cli_catches_subprocess_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    def fail_dispatch(_args: object) -> dict:
        raise subprocess.SubprocessError("git timeout")

    monkeypatch.setattr(fleet_cli, "_dispatch", fail_dispatch)
    assert fleet_cli.main(["plan"]) == 2
    assert json.loads(capsys.readouterr().out) == {
        "message": "git timeout",
        "status": "BLOCKED",
    }


def test_fleet_ac05_ac06_b3_preview_and_human_apply_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    central = tmp_path / "central"
    reg = _write_central(central)
    repo = tmp_path / "svc"
    _init_repo(repo, version="19.0", remote=True)
    # Mark repo as in-sync with central commit (simulate installed provenance)
    prov = repo / PROVENANCE_REL
    prov.parent.mkdir(parents=True, exist_ok=True)
    prov.write_text(json.dumps({"source_commit": "unknown"}), encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "ahead commit"], cwd=repo, check=True, capture_output=True)
    register_project(ProjectEntry("svc", str(repo), "19.0"), registry_path=reg)

    receipt_path = tmp_path / "preview.json"
    no_pr = lambda _t, _b: {"available": True, "prs": []}
    sync_target = fleet_sync.SyncTarget(central, reg)
    preview = fleet_sync.preview_fleet_sync(
        sync_target,
        options=fleet_sync.SyncApplyOptions(pr_inspector=no_pr),
        write_receipt=receipt_path,
    )
    assert preview["mode"] == "preview"
    assert preview["has_conflicts"] is False
    assert preview["actions"][0]["action"] == "push_branch"
    assert receipt_path.is_file()
    # Preview did not push the ahead commit to origin
    ahead = subprocess.check_output(
        ["git", "-C", str(repo), "rev-list", "--count", "@{u}..HEAD"], text=True,
    ).strip()
    assert ahead == "1"

    # Legacy PreToolUse blocks agent from slp-fleet sync --apply
    denied = legacy_guard.evaluate_legacy_pre_tool(
        {"toolCall": {"name": "run_command", "args": {"CommandLine": "uv run odoo-harness slp-fleet sync --apply --preview-receipt p.json --by phancaoquy"}}},
        central,
    )
    assert denied["decision"] == "deny"

    # Agent env blocked
    monkeypatch.setenv("ODOO_HARNESS_AGENT", "1")
    with pytest.raises(ValueError, match="agent principals"):
        fleet_sync.apply_fleet_sync(
            sync_target,
            receipt_path,
            "phancaoquy",
            options=fleet_sync.SyncApplyOptions(pr_inspector=no_pr),
        )
    monkeypatch.delenv("ODOO_HARNESS_AGENT")

    # Stale receipt blocked
    stale = tmp_path / "stale.json"
    stale.write_text(json.dumps({"mode": "preview", "plan_sha256": "0" * 64}), encoding="utf-8")
    with pytest.raises(ValueError, match="stale preview"):
        fleet_sync.apply_fleet_sync(
            sync_target,
            stale,
            "phancaoquy",
            options=fleet_sync.SyncApplyOptions(pr_inspector=no_pr),
        )

    executed: list[str] = []
    applied = fleet_sync.apply_fleet_sync(
        sync_target,
        receipt_path,
        "phancaoquy",
        options=fleet_sync.SyncApplyOptions(
            pr_inspector=no_pr,
            apply_executor=lambda item: (executed.append(item["action"]), {"name": item["name"], "ok": True})[1],
        ),
    )
    assert applied["status"] == "PASS"
    assert executed == ["push_branch"]
    assert (central / applied["receipt_path"]).is_file()


def test_fleet_ac08_disabled_outer_loop_and_projects_unchanged(tmp_path: Path) -> None:
    central = tmp_path / "central"
    reg = _write_central(central, outer_loop_enabled=False)
    repo = tmp_path / "consumer"
    _init_repo(repo, version="19.0")
    register_project(ProjectEntry("consumer", str(repo), "19.0"), registry_path=reg)

    with pytest.raises(ValueError, match="outer_loop is disabled"):
        fleet.run_fleet(fleet.FleetTarget(central, reg), fleet.FleetRequest("premerge"), "disabled-run")
    # Existing harness.projects registry API remains unchanged
    assert len(list_projects(central, registry_path=reg)) == 1
    assert sync_projects(central, registry_path=reg)[0].ok is True
    assert unregister_project("consumer", registry_path=reg) is True

    # CLI preview works read-only
    assert fleet_cli.main(["preview", "--repo-root", str(central), "--registry", str(reg)]) == 0


def test_default_executor_projects_skills_before_premerge_and_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    wt = tmp_path / "wt"
    (wt / "harness" / "core" / "skills").mkdir(parents=True)
    calls: list[list[str]] = []

    def fake_ok(cmd, **_kwargs):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout=f"ok:{cmd[-1]}", stderr="")

    monkeypatch.setattr(fleet.subprocess, "run", fake_ok)
    rc, out = fleet._default_executor(
        wt, {}, ["uv", "run", "odoo-harness", "premerge"]
    )
    assert rc == 0 and "ok:premerge" in out
    assert calls == [
        ["uv", "run", "odoo-harness", "sync-skills"],
        ["uv", "run", "odoo-harness", "premerge"],
    ]

    calls.clear()

    def fake_sync_fail(cmd, **_kwargs):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="sync boom")

    monkeypatch.setattr(fleet.subprocess, "run", fake_sync_fail)
    rc, out = fleet._default_executor(
        wt, {}, ["uv", "run", "odoo-harness", "premerge"]
    )
    assert rc == 1 and "sync boom" in out
    assert calls == [["uv", "run", "odoo-harness", "sync-skills"]]

    calls.clear()
    wt_no_skills = tmp_path / "wt_no_skills"
    wt_no_skills.mkdir()
    monkeypatch.setattr(fleet.subprocess, "run", fake_ok)
    rc, _out = fleet._default_executor(
        wt_no_skills, {}, ["uv", "run", "odoo-harness", "premerge"]
    )
    assert rc == 0
    assert calls == [["uv", "run", "odoo-harness", "premerge"]]
