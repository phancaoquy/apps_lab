"""Tests for slp-graph plugin sync, npm setup, and installer integration."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from harness.checks.text_policy import is_allowed_prose_creation_path
from harness.cli_pkg.parsers import build_parser
from harness.core.slp_plugin_sync import (
    NPM_STAMP_FILENAME,
    SlpSyncOptions,
    resolve_gemini_plugin_dir,
    sync_slp_graph,
)
from harness.installer import (
    InstallOptions,
    expand_install_manifest,
    install_or_update,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_fake_repo_plugin(repo_root: Path, *, with_dist: bool = True) -> Path:
    plugin_dir = repo_root / "plugins" / "slp-graph"
    (plugin_dir / "server").mkdir(parents=True, exist_ok=True)
    (plugin_dir / "plugin.json").write_text(
        json.dumps({"name": "slp-graph", "version": "1.0.0"}),
        encoding="utf-8",
    )
    (plugin_dir / "package.json").write_text(
        json.dumps({"name": "slp-graph-plugin", "version": "1.0.0"}),
        encoding="utf-8",
    )
    (plugin_dir / "package-lock.json").write_text(
        json.dumps({"name": "slp-graph-plugin", "lockfileVersion": 3}),
        encoding="utf-8",
    )
    (plugin_dir / "server" / "index.mjs").write_text(
        "export const ok = true;\n",
        encoding="utf-8",
    )
    if with_dist:
        dist = plugin_dir / "ui" / "dist"
        dist.mkdir(parents=True, exist_ok=True)
        (dist / "desk.html").write_text("<!doctype html>\n", encoding="utf-8")
    return plugin_dir


def test_resolve_gemini_plugin_dir_precedence_and_no_double_nesting(
    tmp_path: Path,
) -> None:
    """Resolve explicit > env > home without doubling trailing slp-graph."""
    home = tmp_path / "home"
    env_dir = tmp_path / "env_plugins"
    explicit_dir = tmp_path / "explicit" / "slp-graph"

    assert resolve_gemini_plugin_dir(None, home=home, env={}) == (
        home / ".gemini" / "config" / "plugins" / "slp-graph"
    ).resolve()
    assert resolve_gemini_plugin_dir(
        None, home=home, env={"GEMINI_PLUGINS_DIR": str(env_dir)}
    ) == (env_dir / "slp-graph").resolve()
    assert resolve_gemini_plugin_dir(
        explicit_dir, home=home, env={"GEMINI_PLUGINS_DIR": str(env_dir)}
    ) == explicit_dir.resolve()


def test_forward_sync_excludes_removes_stale_and_is_idempotent(tmp_path: Path) -> None:
    """Exclude caches/db/node_modules, prune stale files, preserve node_modules."""
    repo = tmp_path / "repo"
    plugin = _make_fake_repo_plugin(repo)
    (plugin / "node_modules" / "pkg").mkdir(parents=True)
    (plugin / "node_modules" / "pkg" / "index.js").write_text("x\n", encoding="utf-8")
    (plugin / "slp-graph.db").write_bytes(b"sqlite")
    (plugin / "server" / "__pycache__").mkdir(parents=True)
    (plugin / "server" / "__pycache__" / "a.pyc").write_bytes(b"pyc")

    gemini_root = tmp_path / "gemini_plugins"
    dst = gemini_root / "slp-graph"
    (dst / "node_modules" / "keep").mkdir(parents=True)
    (dst / "node_modules" / "keep" / "ok.js").write_text("keep\n", encoding="utf-8")
    (dst / "stale" / "old.mjs").parent.mkdir(parents=True)
    (dst / "stale" / "old.mjs").write_text("old\n", encoding="utf-8")

    rep1 = sync_slp_graph(
        repo,
        target_dir=gemini_root,
        opts=SlpSyncOptions(skip_npm=True),
    )
    assert rep1.ok is True
    assert rep1.npm_action == "skipped_flag"
    assert "plugin.json" in rep1.added
    assert "stale/old.mjs" in rep1.removed
    assert not (dst / "stale").exists()
    assert not (dst / "slp-graph.db").exists()
    assert not (dst / "node_modules" / "pkg").exists()
    assert (dst / "node_modules" / "keep" / "ok.js").is_file()

    rep2 = sync_slp_graph(
        repo,
        target_dir=gemini_root,
        opts=SlpSyncOptions(skip_npm=True),
    )
    assert rep2.ok is True
    assert rep2.added == []
    assert rep2.updated == []
    assert rep2.removed == []
    assert len(rep2.unchanged) == len(rep1.added)


def test_reverse_sync_and_dry_run_never_mutate_or_run_npm(
    tmp_path: Path, monkeypatch
) -> None:
    """Reverse sync copies Gemini -> repo; dry-run makes no writes or npm calls."""
    gemini_root = tmp_path / "gemini"
    src = gemini_root / "slp-graph"
    src.mkdir(parents=True)
    (src / "plugin.json").write_text('{"name":"slp-graph"}\n', encoding="utf-8")
    (src / "README.md").write_text("# SLP\n", encoding="utf-8")

    repo = tmp_path / "repo"
    called: list[list[str]] = []
    monkeypatch.setattr(
        "harness.core.slp_plugin_sync.subprocess.run",
        lambda cmd, **_kw: called.append(list(cmd)),
    )

    dry = sync_slp_graph(
        repo, target_dir=gemini_root, opts=SlpSyncOptions(reverse=True, dry_run=True)
    )
    assert dry.ok is True
    assert dry.npm_action == "skipped_reverse"
    assert not (repo / "plugins" / "slp-graph").exists()
    assert called == []

    real = sync_slp_graph(
        repo,
        target_dir=gemini_root,
        opts=SlpSyncOptions(reverse=True),
    )
    assert real.ok is True
    assert real.npm_action == "skipped_reverse"
    assert (repo / "plugins" / "slp-graph" / "README.md").is_file()
    assert called == []


def test_npm_ci_stamp_lockfile_change_and_ui_build(tmp_path: Path, monkeypatch) -> None:
    """Run npm ci on missing node_modules or lock drift, build UI if missing."""
    repo = tmp_path / "repo"
    plugin = _make_fake_repo_plugin(repo, with_dist=False)
    gemini_root = tmp_path / "gemini"
    dst = gemini_root / "slp-graph"
    commands: list[list[str]] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(list(cmd))
        cwd = Path(str(kwargs["cwd"]))
        if cmd[1:] == ["ci"]:
            (cwd / "node_modules").mkdir(parents=True, exist_ok=True)
        elif cmd[1:] == ["run", "build:ui"]:
            out = cwd / "ui" / "dist"
            out.mkdir(parents=True, exist_ok=True)
            (out / "desk.html").write_text("<!doctype html>\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr("harness.core.slp_plugin_sync.shutil.which", lambda _n: "npm")
    monkeypatch.setattr("harness.core.slp_plugin_sync.subprocess.run", _fake_run)

    rep1 = sync_slp_graph(repo, target_dir=gemini_root)
    assert rep1.ok is True
    assert rep1.npm_action == "npm_ci"
    assert rep1.ui_built is True
    assert (dst / NPM_STAMP_FILENAME).is_file()
    assert commands == [["npm", "ci"], ["npm", "run", "build:ui"]]

    commands.clear()
    # Keep dst/ui/dist/desk.html present by adding it to repo too for second sync.
    (plugin / "ui" / "dist").mkdir(parents=True, exist_ok=True)
    (plugin / "ui" / "dist" / "desk.html").write_text(
        "<!doctype html>\n",
        encoding="utf-8",
    )
    rep2 = sync_slp_graph(repo, target_dir=gemini_root)
    assert rep2.ok is True
    assert rep2.npm_action == "up_to_date"
    assert rep2.ui_built is False
    assert commands == []

    # Mutate package-lock.json -> triggers npm ci again.
    (plugin / "package-lock.json").write_text(
        json.dumps({"name": "slp-graph-plugin", "lockfileVersion": 3, "v": 2}),
        encoding="utf-8",
    )
    rep3 = sync_slp_graph(repo, target_dir=gemini_root)
    assert rep3.ok is True
    assert rep3.npm_action == "npm_ci"
    assert commands == [["npm", "ci"]]


def test_missing_npm_fails_closed(tmp_path: Path, monkeypatch) -> None:
    """Missing npm on PATH returns ok=False with NPM_NOT_FOUND."""
    repo = tmp_path / "repo"
    _make_fake_repo_plugin(repo)
    gemini_root = tmp_path / "gemini"
    monkeypatch.setattr("harness.core.slp_plugin_sync.shutil.which", lambda _n: None)

    rep = sync_slp_graph(repo, target_dir=gemini_root)
    assert rep.ok is False
    assert rep.npm_action == "error"
    assert rep.error is not None and "NPM_NOT_FOUND" in rep.error


def test_installer_syncs_slp_graph_and_manifest_includes_bundle(tmp_path: Path) -> None:
    """install_or_update syncs slp-graph on opt-in; manifest skips node_modules."""
    manifest = expand_install_manifest(REPO_ROOT)
    assert "plugins/slp-graph/plugin.json" in manifest
    assert "plugins/slp-graph/ui/dist/desk.html" in manifest
    assert "scripts/sync_slp_graph.py" in manifest
    assert not any("node_modules" in entry for entry in manifest)

    consumer = tmp_path / "consumer"
    fake_gemini = tmp_path / "fake_gemini"
    report = install_or_update(
        REPO_ROOT,
        consumer,
        opts=InstallOptions(
            mode="merge",
            sync_slp_graph=True,
            gemini_plugins_dir=str(fake_gemini),
            skip_slp_npm=True,
        ),
    )
    assert report.ok is True
    assert report.slp_graph_sync is not None
    assert report.slp_graph_sync["ok"] is True
    assert (fake_gemini / "slp-graph" / "plugin.json").is_file()
    assert (fake_gemini / "slp-graph" / "ui" / "dist" / "desk.html").is_file()


def test_cli_flags_wrapper_scripts_and_text_policy() -> None:
    """CLI parser, PS1/SH installers, and text policy allow slp-graph sync."""
    parser = build_parser()
    ns = parser.parse_args(
        [
            "install",
            "demo",
            "--sync-slp-graph",
            "--gemini-plugins-dir",
            "custom_dir",
            "--skip-slp-npm",
        ]
    )
    assert ns.sync_slp_graph is True
    assert ns.gemini_plugins_dir == "custom_dir"
    assert ns.skip_slp_npm is True

    ps1 = (REPO_ROOT / "scripts" / "install-harness.ps1").read_text(encoding="utf-8")
    sh = (REPO_ROOT / "scripts" / "install-harness.sh").read_text(encoding="utf-8")
    assert "--sync-slp-graph" in ps1 and "$SkipSlpSync" in ps1
    assert "--sync-slp-graph" in sh and "--skip-slp-sync" in sh

    assert is_allowed_prose_creation_path("plugins/slp-graph/README.md") is True
    skill_md = "plugins/slp-graph/skills/slp/SKILL.md"
    assert is_allowed_prose_creation_path(skill_md) is True
