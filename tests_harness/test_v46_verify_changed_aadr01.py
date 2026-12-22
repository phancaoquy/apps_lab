"""Regressions for v46 AADR-01 BA delegation and PRE_COMMIT read-only verify."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness import cli
from harness.checks.odoo19_structural import Violation


def _make_addon(tmp_path: Path, name: str = "demo_mod") -> Path:
    addon = tmp_path / "02_modules" / "custom" / name
    addon.mkdir(parents=True)
    spec_dir = tmp_path / "docs" / "02_specs" / name
    spec_dir.mkdir(parents=True)
    (spec_dir / f"{name}.md").write_text("# Demo\n", encoding="utf-8")
    return addon


def _patch_verify_env(
    monkeypatch: pytest.MonkeyPatch,
    root: Path,
    addon: Path,
    *,
    aadr01_result: tuple[list[dict[str, object]], int] | None,
    legacy_viols: list[Violation] | None = None,
) -> dict[str, object]:
    captured: dict[str, object] = {"legacy_called": False, "read_only": None}
    monkeypatch.setattr(cli, "get_repo_root", lambda: root)
    monkeypatch.setattr(cli, "load_harness_config", lambda _r: {})
    monkeypatch.setattr(cli, "_discover_changed_addons", lambda _r: [addon])
    monkeypatch.setattr(cli, "get_specs_dir", lambda r: r / "docs" / "02_specs")
    monkeypatch.setattr(
        "harness.checks.state_check.check_project_state", lambda _r: []
    )
    monkeypatch.setattr(
        "harness.checks.spec_check.check_spec_for_addon", lambda *_a, **_kw: []
    )

    def fake_legacy(*_args: object, **_kwargs: object) -> list[Violation]:
        captured["legacy_called"] = True
        return legacy_viols or []

    def fake_verify(*_args: object, **kwargs: object) -> int:
        captured["read_only"] = kwargs.get("read_only")
        return 0

    monkeypatch.setattr("harness.checks.ba_diagram_gate.check_ba_gate", fake_legacy)
    monkeypatch.setattr(
        cli, "_collect_aadr01_plugin_violations", lambda *_a, **_kw: aadr01_result
    )
    monkeypatch.setattr(cli, "_verify_single_module", fake_verify)
    return captured


def _vc_args(**overrides: object) -> SimpleNamespace:
    defaults: dict[str, object] = {
        "with_runtime": False,
        "dry_run": False,
        "fail_fast": False,
        "scoped": False,
        "read_only": False,
        "output_format": "json",
        "json_output": True,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def test_verify_changed_delegates_to_aadr01_and_falls_back_to_legacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    addon = _make_addon(tmp_path)
    monkeypatch.delenv("PRE_COMMIT", raising=False)
    monkeypatch.delenv("ODOO_HARNESS_AGENT", raising=False)

    cap_ok = _patch_verify_env(monkeypatch, tmp_path, addon, aadr01_result=([], 0))
    assert cli._cmd_verify_changed(_vc_args()) == 0
    assert cap_ok["legacy_called"] is False
    assert cap_ok["read_only"] is False
    assert json.loads(capsys.readouterr().out)["passed"] is True

    viol = {
        "path": "docs/02_specs/demo_mod/approval_lock.json.sig",
        "line": 1,
        "rule_id": "BA-LOCK-002",
        "message": "Signature missing.",
    }
    cap_bad = _patch_verify_env(
        monkeypatch, tmp_path, addon, aadr01_result=([viol], 1)
    )
    assert cli._cmd_verify_changed(_vc_args()) == 1
    assert cap_bad["legacy_called"] is False
    payload = json.loads(capsys.readouterr().out)
    assert any("BA-LOCK-002" in item for item in payload["failures"])

    cap_rc = _patch_verify_env(monkeypatch, tmp_path, addon, aadr01_result=([], 2))
    assert cli._cmd_verify_changed(_vc_args()) == 1
    assert cap_rc["legacy_called"] is False
    rc_payload = json.loads(capsys.readouterr().out)
    assert any("exit 2" in item for item in rc_payload["failures"])

    legacy_err = Violation(
        rule_id="BA-LOCK-001",
        severity="ERROR",
        path="docs/02_specs/demo_mod/APPROVED.lock",
        line=1,
        message="Missing legacy lock.",
    )
    cap_leg = _patch_verify_env(
        monkeypatch, tmp_path, addon, aadr01_result=None, legacy_viols=[legacy_err]
    )
    assert cli._cmd_verify_changed(_vc_args()) == 1
    assert cap_leg["legacy_called"] is True
    leg_payload = json.loads(capsys.readouterr().out)
    assert any("BA-LOCK-001" in item for item in leg_payload["failures"])


@pytest.mark.parametrize(
    ("env_key", "env_val", "cli_flag"),
    [
        ("PRE_COMMIT", "1", False),
        ("ODOO_HARNESS_AGENT", "1", False),
        (None, None, True),
    ],
)
def test_verify_changed_enforces_read_only_mode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    env_key: str | None,
    env_val: str | None,
    cli_flag: bool,
) -> None:
    addon = _make_addon(tmp_path)
    monkeypatch.delenv("PRE_COMMIT", raising=False)
    monkeypatch.delenv("ODOO_HARNESS_AGENT", raising=False)
    if env_key and env_val is not None:
        monkeypatch.setenv(env_key, env_val)

    cap = _patch_verify_env(monkeypatch, tmp_path, addon, aadr01_result=([], 0))
    assert cli._cmd_verify_changed(_vc_args(read_only=cli_flag)) == 0
    assert cap["read_only"] is True


def test_scaffold_delegates_to_aadr01_and_parser_has_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "get_repo_root", lambda: tmp_path)
    monkeypatch.setattr(
        "harness.standards.get_effective_odoo_version", lambda _r: "19.0"
    )
    monkeypatch.setattr(
        "harness.checks.ba_diagram_gate.check_ba_gate",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("unexpected legacy")),
    )
    args = SimpleNamespace(name="demo_mod", tier="custom", kind=None, dry_run=True)

    monkeypatch.setattr(
        cli, "_collect_aadr01_plugin_violations", lambda *_a, **_kw: ([], 0)
    )
    assert cli._cmd_scaffold(args) == 0
    assert "[DRY-RUN]" in capsys.readouterr().out

    viol = {
        "path": "docs/02_specs/demo_mod/approval_lock.json.sig",
        "line": 1,
        "rule_id": "BA-LOCK-002",
        "message": "Invalid signature.",
    }
    monkeypatch.setattr(
        cli, "_collect_aadr01_plugin_violations", lambda *_a, **_kw: ([viol], 1)
    )
    assert cli._cmd_scaffold(args) == 1
    assert "BA-LOCK-002" in capsys.readouterr().err

    parsed = cli.build_parser().parse_args(["verify-changed", "--read-only"])
    assert parsed.read_only is True
