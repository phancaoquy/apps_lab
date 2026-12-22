"""Consumer-owned state seeding and Python selection in Harness installs."""

from __future__ import annotations

import json
from pathlib import Path

from harness.checks.state_check import check_project_state
from harness.installer import InstallOptions, expand_install_manifest, install_or_update

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_source(root: Path) -> None:
    (root / "scripts").mkdir(parents=True)
    (root / "AGENTS.md").write_text("# Source\n", encoding="utf-8")
    (root / "scripts" / "harness-install-files.txt").write_text(
        "AGENTS.md\n", encoding="utf-8"
    )


def test_install_seeds_minimal_valid_state_and_update_preserves_it(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    target = tmp_path / "consumer"
    _make_source(source)

    report = install_or_update(source, target)
    state_dir = target / "docs" / "06_project"
    assert report.ok
    assert json.loads((state_dir / "features.json").read_text(encoding="utf-8")) == {
        "schema_version": 1,
        "features": [],
    }
    assert json.loads((state_dir / "tasks.json").read_text(encoding="utf-8")) == {
        "schema_version": 1,
        "tasks": [],
    }
    assert (state_dir / "timeline.jsonl").read_bytes() == b""
    assert check_project_state(target) == []

    custom_state = {
        "features.json": b'{ "schema_version": 1, "features": [] }\n',
        "tasks.json": b'{ "schema_version": 1, "tasks": [] }\n',
        "timeline.jsonl": b"consumer timeline\n",
    }
    for name, contents in custom_state.items():
        (state_dir / name).write_bytes(contents)

    update_report = install_or_update(
        source, target, opts=InstallOptions(mode="force", is_update=True)
    )
    actual_state = {name: (state_dir / name).read_bytes() for name in custom_state}
    assert actual_state == custom_state
    assert not set(custom_state).intersection(
        update_report.added + update_report.updated + update_report.unchanged
    )


def test_dry_run_does_not_seed_consumer_state(tmp_path: Path) -> None:
    source = tmp_path / "source"
    target = tmp_path / "consumer"
    _make_source(source)

    report = install_or_update(source, target, opts=InstallOptions(dry_run=True))

    assert report.ok
    assert not target.exists()


def test_real_install_manifest_includes_python_version_payload(tmp_path: Path) -> None:
    manifest = expand_install_manifest(REPO_ROOT)

    assert ".python-version" in manifest
    assert (REPO_ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.12"

    target = tmp_path / "consumer"
    install_or_update(REPO_ROOT, target)
    assert (target / ".python-version").read_text(encoding="utf-8").strip() == "3.12"
    assert "docker/Dockerfile" in manifest
    assert "docker/odoo.test.conf" in manifest
    assert (target / "docker" / "Dockerfile").is_file()
    assert (target / "docker" / "odoo.test.conf").is_file()


def test_doctor_enterprise_dir_empty_vs_populated(
    tmp_path: Path, monkeypatch
) -> None:
    import io
    import json
    from harness.cli import main as cli_main

    target = tmp_path / "consumer"
    install_or_update(REPO_ROOT, target)
    assert (target / "01_base" / "enterprise").is_dir()
    monkeypatch.chdir(target)
    monkeypatch.setenv("ODOO_HARNESS_ROOT", str(target))

    def _run_doctor() -> dict[str, dict[str, str]]:
        buf = io.StringIO()
        import contextlib

        with contextlib.redirect_stdout(buf):
            cli_main(["doctor", "--json"])
        payload = json.loads(buf.getvalue())
        return {c["name"]: c for c in payload["checks"]}

    checks_empty = _run_doctor()
    assert checks_empty["01_base/enterprise"]["status"] == "INFO"

    addon = target / "01_base" / "enterprise" / "web_enterprise"
    addon.mkdir(parents=True)
    (addon / "__manifest__.py").write_text("{'name': 'Web Ent'}\n", encoding="utf-8")
    checks_full = _run_doctor()
    assert checks_full["01_base/enterprise"]["status"] == "OK"
