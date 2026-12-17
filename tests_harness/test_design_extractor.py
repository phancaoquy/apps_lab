"""Tests for AADR-02 Two-Layer Design Extractor & HITL-2 OpenDesign Sign-off."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path
from typing import Any

from harness.cli import main as cli_main
from harness.core.fsm.store import StateStore
from harness.core.plugin_loader import load_enabled_plugins
from harness.core.validate_contract import load_schema_registry, validate_artifact

REPO_ROOT = Path(__file__).resolve().parents[1]
DESIGN_EXTRACTOR_PATH = (
    REPO_ROOT / "harness" / "plugins" / "odoo-stack" / "scripts" / "design_extractor.py"
)


def _load_de() -> Any:
    spec = importlib.util.spec_from_file_location("_test_design_extractor", str(DESIGN_EXTRACTOR_PATH))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _configure_ssh_signing(root: Path, tmp_path: Path, principal: str, monkeypatch: Any) -> None:
    key_path = tmp_path / "design_key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key_path)], check=True)
    public_key = key_path.with_suffix(".pub").read_text(encoding="utf-8").split()
    allowed = root / ".github" / "allowed_signers"
    allowed.parent.mkdir(parents=True, exist_ok=True)
    allowed.write_text(f"{principal} {public_key[0]} {public_key[1]}\n", encoding="utf-8")
    monkeypatch.setenv("ODOO_HARNESS_SSH_KEY", str(key_path))


def _seed_base(root: Path, *, community_color: str = "#71639e", enterprise_color: str = "#714B67") -> None:
    web_src = root / "01_base" / "community" / "addons" / "web" / "static" / "src"
    (web_src / "scss").mkdir(parents=True, exist_ok=True)
    (web_src / "views" / "form" / "form_group").mkdir(parents=True, exist_ok=True)
    (root / "01_base" / "community" / "odoo").mkdir(parents=True, exist_ok=True)
    (root / "01_base" / "community" / "odoo" / "release.py").write_text(
        "version_info = (19, 0, 0, 'final', 0, '')\n",
        encoding="utf-8",
        newline="\n",
    )
    (web_src / "scss" / "pre_variables.scss").write_text(
        "$o-spacer: 16px !default;\n$o-statusbar-height: 33px !default;\n",
        encoding="utf-8",
        newline="\n",
    )
    (web_src / "scss" / "primary_variables.scss").write_text(
        f"$o-community-color: {community_color} !default;\n"
        f"$o-enterprise-color: {enterprise_color} !default;\n"
        "$o-brand-primary: $o-community-color !default;\n"
        "$o-brand-odoo: $o-brand-primary !default;\n"
        "$o-success: #28a745 !default;\n"
        "$o-gray-200: #e9ecef !default;\n"
        "$o-form-sheet-min-width: 990px !default;\n",
        encoding="utf-8",
        newline="\n",
    )
    (web_src / "scss" / "secondary_variables.scss").write_text(
        "$o-border-radius: 4px !default;\n$o-font-size-base: 14px !default;\n",
        encoding="utf-8",
        newline="\n",
    )
    (web_src / "views" / "form" / "form_group" / "form_group.js").write_text(
        "export class FormGroup { static defaultProps = { maxCols: 2 }; }\n",
        encoding="utf-8",
        newline="\n",
    )


def _seed_unit(root: Path, unit: str, ui_tier: str) -> None:
    sdir = root / "docs" / "02_specs" / unit
    sdir.mkdir(parents=True, exist_ok=True)
    ac = {
        "schema_version": 1,
        "task_id": "T-201",
        "target_unit": unit,
        "lifecycle_mode": "new",
        "work_kind": "workflow",
        "verification_tier": "standard",
        "stack_extensions": {"odoo_stack": {"ui_tier": ui_tier, "allowed_depends": ["base", "web"]}},
        "acs": [],
    }
    (sdir / "ac_contract.json").write_text(json.dumps(ac, indent=2) + "\n", encoding="utf-8", newline="\n")


def test_design_plugin_registration_and_prototype_retired() -> None:
    """T-002 registers schema + hooks + CLI + approve target and retires scripts/prototypes/extract_design.py."""
    assert not (REPO_ROOT / "scripts" / "prototypes" / "extract_design.py").exists()
    plugins = load_enabled_plugins(REPO_ROOT)
    reg = load_schema_registry(REPO_ROOT, plugins)
    assert "design_contract" in reg
    odoo_p = next(p for p in plugins if p.plugin_id == "odoo-stack")
    events = {h["event"] for h in odoo_p.manifest.get("hook_handlers", [])}
    assert {"AADR-02", "DesignValidate"} <= events
    assert any(c["subcommand"] == "extract-design" for c in odoo_p.manifest.get("cli_commands", []))
    assert any(t["target"] == "design" for t in odoo_p.manifest.get("approve_targets", []))


def test_ac01_ac02_ac03_base_cache_aliases_and_edition(tmp_path: Path) -> None:
    """AADR-02:AC-01/02/03: Byte-identical double run, alias resolution (CE vs EE), and maxCols == 2."""
    de = _load_de()
    root = tmp_path / "repo"
    _seed_base(root)
    b1 = de.extract_base_design(root, edition="community")
    b2 = de.extract_base_design(root, edition="community")
    assert json.dumps(b1, sort_keys=True) == json.dumps(b2, sort_keys=True)
    assert b1["source_sha256"].startswith("sha256:")
    assert b1["layout_defaults"]["form_outer_group_max_cols"] == 2
    assert b1["scss_tokens"]["$o-brand-primary"]["resolved"] == "#71639e"

    bee = de.extract_base_design(root, edition="enterprise")
    assert bee["scss_tokens"]["$o-brand-primary"]["resolved"] == "#714B67"


def test_ac04_xml_only_and_none_skip_aadr02(tmp_path: Path) -> None:
    """AADR-02:AC-04: ui_tier xml_only/none return SKIP without writing files and reject --opendesign."""
    de = _load_de()
    root = tmp_path / "repo"
    _seed_base(root)
    _seed_unit(root, "mod_xml", "xml_only")
    res = de.run_aadr02({"repo_root": str(root), "target_unit": "mod_xml"})
    assert res["status"] == "SKIP" and res["exit_code"] == 0 and res["design_contract_sha256"] is None
    assert not (root / "docs" / "02_specs" / "mod_xml" / "design_contract.json").exists()

    od_file = tmp_path / "od.json"
    od_file.write_text('{"brand": {"primary": "#112233"}}\n', encoding="utf-8", newline="\n")
    rc = de.cli_extract_design(["--repo-root", str(root), "--unit", "mod_xml", "--opendesign", str(od_file)])
    assert rc == 1


def test_ac05_ac06_preserves_drifts_and_hitl2_sign_and_validate(tmp_path: Path, monkeypatch: Any) -> None:
    """AADR-02:AC-05/06: Preserve matching contract, refuse dirty OpenDesign drift (exit 10), HITL-2 sign & validate."""
    de = _load_de()
    reg = load_schema_registry(REPO_ROOT)
    root = tmp_path / "repo"
    _seed_base(root)
    _seed_unit(root, "mod_owl", "owl_scss")
    _configure_ssh_signing(root, tmp_path, "phancaoquy", monkeypatch)

    # Initial generation for owl_scss
    res = de.run_aadr02({"repo_root": str(root), "target_unit": "mod_owl"})
    assert res["status"] == "PASS" and res["exit_code"] == 0
    dc_path = root / "docs" / "02_specs" / "mod_owl" / "design_contract.json"
    dc = json.loads(dc_path.read_text(encoding="utf-8"))
    assert "ui_tier" not in dc
    assert validate_artifact(reg["design_contract"], dc) == []
    assert de.run_design_validate({"repo_root": str(root), "target_unit": "mod_owl"})["exit_code"] == 0

    # Matching base_source_sha256 preserves file untouched
    dc_path.write_bytes(dc_path.read_bytes())
    mtime_before = dc_path.read_text(encoding="utf-8")
    assert de.cli_extract_design(["--repo-root", str(root), "--unit", "mod_owl"]) == 0
    assert dc_path.read_text(encoding="utf-8") == mtime_before

    # Apply --opendesign -> PAUSED_HITL (exit 10) before approve design
    od_file = tmp_path / "od.json"
    od_file.write_text('{"brand": {"custom": "#abcdef"}}\n', encoding="utf-8", newline="\n")
    assert de.cli_extract_design(["--repo-root", str(root), "--unit", "mod_owl", "--opendesign", str(od_file)]) == 0
    val_pre = de.run_design_validate({"repo_root": str(root), "target_unit": "mod_owl"})
    assert val_pre["exit_code"] == 10

    # Approve design via worktree resolved from SQLITE_SCOPE_LOCKS (HITL-2)
    store = StateStore(root / ".harness" / "fsm_state.sqlite3")
    wt = tmp_path / "wt_201"
    (wt / "docs" / "02_specs" / "mod_owl").mkdir(parents=True)
    wt_dc = wt / "docs" / "02_specs" / "mod_owl" / "design_contract.json"
    wt_dc.write_text(dc_path.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    store.create_task(task_id="T-201", target_unit="mod_owl", state="AADR02_DESIGN_GATE", worktree_path=str(wt))
    store.acquire_unit_lock("T-201", "mod_owl")

    assert de.cli_approve_design(["mod_owl", "--repo-root", str(root), "--tid", "T-201", "--by", "phancaoquy"]) == 0
    sig_path = wt / "docs" / "02_specs" / "mod_owl" / "design_contract.json.sig"
    assert sig_path.is_file()
    (wt / ".github").mkdir(parents=True, exist_ok=True)
    (wt / ".github" / "allowed_signers").write_bytes((root / ".github" / "allowed_signers").read_bytes())
    assert not (root / "docs" / "06_project" / "approvals.jsonl").exists()
    assert de.run_design_validate({"repo_root": str(wt), "target_unit": "mod_owl"})["exit_code"] == 0

    # Base drift while opendesign_sha256 != null -> refuse silent overwrite (exit 10)
    _seed_base(root, community_color="#654321")
    rc_drift = de.cli_extract_design(["--repo-root", str(root), "--unit", "mod_owl", "--tid", "T-201"])
    assert rc_drift == 10

    # --force regenerates with approved_by=null and unlinks stale .sig -> PAUSED_HITL (exit 10)
    assert de.cli_extract_design(["--repo-root", str(root), "--unit", "mod_owl", "--tid", "T-201", "--opendesign", str(od_file), "--force"]) == 0
    assert not sig_path.exists()
    assert de.run_design_validate({"repo_root": str(wt), "target_unit": "mod_owl"})["exit_code"] == 10

    # Tampered .sig -> exit 1 (design_contract_invalid)
    sig_path.write_text("tampered\n", encoding="utf-8", newline="\n")
    assert de.run_design_validate({"repo_root": str(wt), "target_unit": "mod_owl"})["exit_code"] == 1


def test_real_repo_extract_design_dry_run_and_validate_contract_stage() -> None:
    """Live CLI smoke: extract-design --dry-run on 01_base/community and validate-contract --stage AADR-02."""
    assert cli_main(["validate-contract", "--config"]) == 0
    proc = subprocess.run(
        ["uv", "run", "odoo-harness", "extract-design", "--base-only", "--dry-run"],
        cwd=str(REPO_ROOT),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
    parsed = json.loads(proc.stdout)
    assert parsed["odoo_version"] == "19.0" and parsed["layout_defaults"]["form_outer_group_max_cols"] == 2
