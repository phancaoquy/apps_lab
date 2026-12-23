"""AADR-01 verification tests: isolated ba-pipeline plugin, ac_contract, DAG, BA-LOCK-002."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from harness.checks.memory_lock import approve_artifact
from harness.cli import main as cli_main
from harness.core.plugin_loader import load_enabled_plugins, scan_core_imports
from harness.hooks.pre_tool_guard import evaluate_pre_tool

REPO_ROOT = Path(__file__).resolve().parents[1]


def _configure_ssh_signing(root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, principal: str) -> None:
    key_path = tmp_path / "approval_key"
    key_path.unlink(missing_ok=True)
    key_path.with_suffix(".pub").unlink(missing_ok=True)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key_path)], check=True)
    public_key = key_path.with_suffix(".pub").read_text(encoding="utf-8").split()
    allowed = root / ".github" / "allowed_signers"
    allowed.parent.mkdir(parents=True, exist_ok=True)
    allowed.write_text(f"{principal} {public_key[0]} {public_key[1]}\n", encoding="utf-8")
    monkeypatch.setenv("ODOO_HARNESS_SSH_KEY", str(key_path))


def _load_ba_mod(rel_script: str, name: str) -> Any:
    path = REPO_ROOT / "harness" / "plugins" / "ba-pipeline" / "scripts" / rel_script
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _setup_generic_repo(
    tmp_path: Path,
    *,
    unit: str = "billing_core",
    work_kind: str = "workflow",
    lifecycle_mode: str = "new",
    with_qa_hook: bool = False,
    extra_plugins: list[str] | None = None,
) -> tuple[Path, Path]:
    (tmp_path / "harness" / "core" / "schemas").mkdir(parents=True, exist_ok=True)
    for schema_file in (REPO_ROOT / "harness" / "core" / "schemas").glob("*.json"):
        (tmp_path / "harness" / "core" / "schemas" / schema_file.name).write_text(
            schema_file.read_text(encoding="utf-8"),
            encoding="utf-8",
            newline="\n",
        )
    cfg = yaml.safe_load((REPO_ROOT / "harness" / "config.yaml").read_text(encoding="utf-8"))
    cfg["enabled_plugins"] = ["ba-pipeline", *(extra_plugins or [])]
    (tmp_path / "harness" / "config.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8", newline="\n")
    (tmp_path / "pyproject.toml").write_text("[project]\nname='generic-unit'\n", encoding="utf-8", newline="\n")

    # Symlink or copy plugins manifest/scripts needed in tmp_path
    import shutil

    shutil.copytree(
        REPO_ROOT / "harness" / "plugins" / "ba-pipeline",
        tmp_path / "harness" / "plugins" / "ba-pipeline",
    )
    if with_qa_hook:
        shutil.copytree(
            REPO_ROOT / "harness" / "plugins" / "dev-pipeline",
            tmp_path / "harness" / "plugins" / "dev-pipeline",
        )
        cfg["enabled_plugins"] = ["ba-pipeline", "dev-pipeline"]
        (tmp_path / "harness" / "config.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8", newline="\n")

    (tmp_path / "docs" / "00_raw_inputs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "docs" / "00_raw_inputs" / "input.md").write_text("# Finalized To-Be\n", encoding="utf-8")
    (tmp_path / "docs" / "01_requirements").mkdir(parents=True, exist_ok=True)
    (tmp_path / "docs" / "01_requirements" / f"{unit}.md").write_text(
        "# Requirement\nAll questions closed.\n", encoding="utf-8"
    )
    spec_dir = tmp_path / "docs" / "02_specs" / unit
    spec_dir.mkdir(parents=True, exist_ok=True)
    (spec_dir / f"{unit}.md").write_text(
        f"# {unit}\n\n## Acceptance Criteria\n"
        "- [ ] AC-01: As a billing user, when computing total, then output matches golden fixture.\n"
        "- [ ] AC-02: As an unprivileged user, unauthorized access is denied.\n",
        encoding="utf-8",
    )
    if work_kind == "workflow":
        for d in ("flow.mmd", "state.mmd", "erd.mmd"):
            shutil.copy2(REPO_ROOT / "docs" / "02_specs" / "templates" / d, spec_dir / d)

    unit_dir = tmp_path / "src" / unit
    (unit_dir / "domain").mkdir(parents=True, exist_ok=True)
    (unit_dir / "domain" / "calc.py").write_text("def calc(x):\n    return x\n", encoding="utf-8")
    (unit_dir / "tests" / "golden").mkdir(parents=True, exist_ok=True)
    (unit_dir / "tests" / "golden" / "ac01_expected.json").write_text('{"ok": true}\n', encoding="utf-8")
    (unit_dir / "tests" / "test_calc.py").write_text("def test_ac02():\n    assert True\n", encoding="utf-8")

    contract = {
        "schema_version": 1,
        "task_id": "T-101",
        "feature_id": "FEAT-01",
        "target_unit": unit,
        "work_kind": work_kind,
        "lifecycle_mode": lifecycle_mode,
        "raw_inputs": ["docs/00_raw_inputs/input.md"] if lifecycle_mode == "new" else [],
        "ui_probe": {"mode": "backend_only", "entry_target": None},
        "write_scope": {
            "target_unit_path": f"src/{unit}",
            "allowed_paths": [f"src/{unit}/**"],
        },
        "acceptance_criteria": [
            {
                "ac_id": "AC-01",
                "type": "golden_fixture",
                "depends_on": [],
                "test_node": None,
                "callable_entrypoint": f"src/{unit}/domain/calc.py:calc",
                "fixture_path": f"src/{unit}/tests/golden/ac01_expected.json",
                "stack_entrypoint": None,
                "max_retries": 3,
            },
            {
                "ac_id": "AC-02",
                "type": "unit",
                "depends_on": ["AC-01"],
                "test_node": "tests/test_calc.py::test_ac02",
                "callable_entrypoint": None,
                "fixture_path": None,
                "stack_entrypoint": None,
                "max_retries": 2,
            },
        ],
        "stack_extensions": {},
    }
    if work_kind == "workflow":
        contract["diagrams"] = {
            "flow": f"docs/02_specs/{unit}/flow.mmd",
            "state": f"docs/02_specs/{unit}/state.mmd",
            "erd": f"docs/02_specs/{unit}/erd.mmd",
        }
    (spec_dir / "ac_contract.json").write_text(json.dumps(contract, indent=2), encoding="utf-8")
    return tmp_path, spec_dir


def test_ac01_ac02_ac03_ac08_ba_gate_scope_dag_tinker_and_determinism(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """AC-01/02/03/08: BA scope, Kahn DAG cycle detection, tinker .mmd skip, deterministic JSON."""
    root, spec_dir = _setup_generic_repo(tmp_path / "ok")
    monkeypatch.chdir(root)
    assert cli_main(["check-ba", "billing_core", "--no-lock", "--json"]) == 0
    out1 = capsys.readouterr().out
    assert cli_main(["check-ba", "billing_core", "--no-lock", "--json"]) == 0
    out2 = capsys.readouterr().out
    assert out1 == out2

    # AC-01 negative: allowed_paths escapes target_unit_path or targets tests/golden/
    c_path = spec_dir / "ac_contract.json"
    bad_scope = json.loads(c_path.read_text(encoding="utf-8"))
    bad_scope["write_scope"]["allowed_paths"] = ["src/billing_core/tests/golden/**"]
    c_path.write_text(json.dumps(bad_scope), encoding="utf-8")
    assert cli_main(["check-ba", "billing_core", "--no-lock", "--json"]) == 1
    assert "BA-SCOPE-001" in capsys.readouterr().out

    # AC-02 negative: DAG cycle AC-01 -> AC-02 -> AC-01
    bad_dag = json.loads(c_path.read_text(encoding="utf-8"))
    bad_dag["write_scope"]["allowed_paths"] = ["src/billing_core/**"]
    bad_dag["acceptance_criteria"][0]["depends_on"] = ["AC-02"]
    c_path.write_text(json.dumps(bad_dag), encoding="utf-8")
    assert cli_main(["check-ba", "billing_core", "--no-lock", "--json"]) == 1
    assert "BA-AC-DAG-001" in capsys.readouterr().out

    # AC-03: tinker in update mode skips .mmd requirements cleanly
    tinker_root, _ = _setup_generic_repo(tmp_path / "tinker", unit="hotfix_x", work_kind="tinker", lifecycle_mode="update")
    monkeypatch.chdir(tinker_root)
    assert cli_main(["check-ba", "hotfix_x", "--no-lock", "--json"]) == 0
    capsys.readouterr()


def test_ac05_ac06_ac07_ac09_approval_lock_tamper_pretool_and_standalone_non_odoo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-05/06/07/09: standalone non-Odoo approve spec, golden tamper BA-LOCK-002, pre_tool_guard."""
    root, spec_dir = _setup_generic_repo(tmp_path / "standalone", with_qa_hook=False)
    monkeypatch.chdir(root)
    _configure_ssh_signing(root, tmp_path, monkeypatch, "alice")

    # Missing lock with require_lock -> exit 10
    ba_gate = _load_ba_mod("ba_gate.py", "ba_gate_test")
    res_paused = ba_gate.run_aadr01({"repo_root": str(root), "unit": "billing_core", "require_lock": True})
    assert res_paused["exit_code"] == 10

    # Approve spec standalone -> qa_pre_tdd_sha256: null, zero approvals.jsonl write, zero AADR-02 hashes
    rec = approve_artifact(root, "spec", "billing_core", approved_by="alice", kind="workflow")
    lock_file = spec_dir / "approval_lock.json"
    sig_file = spec_dir / "approval_lock.json.sig"
    assert lock_file.is_file() and sig_file.is_file()
    lock_data = json.loads(lock_file.read_text(encoding="utf-8"))
    assert lock_data["qa_pre_tdd_sha256"] is None
    assert lock_data["task_id"] == "T-101"
    assert "src/billing_core/tests/golden/ac01_expected.json" in lock_data["artifact_hashes"]
    assert not any("design_contract" in k for k in lock_data["artifact_hashes"])
    assert not (root / "docs" / "06_project" / "approvals.jsonl").exists()
    assert rec["artifact_id"] == "billing_core"

    # A human-readable envelope cannot stand in for the authorized SSH signature.
    sig_file.write_text(
        f"odoo-harness-spec\nprincipal:alice\npayload:{lock_data['ac_contract_sha256']}\n",
        encoding="utf-8",
    )
    verify_lock = _load_ba_mod("approval_lock.py", "approval_lock_strict_sig_test")
    code, errors = verify_lock.verify_approval_lock(
        "billing_core", root, require_lock=True
    )
    assert code == 1 and any("signature" in error["message"].lower() for error in errors)
    _configure_ssh_signing(root, tmp_path, monkeypatch, "alice")
    verify_lock._sign_lock_file(lock_file, sig_file, "alice")
    assert verify_lock._verify_sig_file(lock_file, sig_file, root, "alice")

    # Passes check-ba cleanly with zero Odoo imports
    assert cli_main(["check-ba", "billing_core", "--json"]) == 0
    # Ensure no odoo modules imported during standalone ba-pipeline execution
    assert not any(m.startswith("odoo") or "odoo_stack" in m for m in sys.modules)

    # AC-06: 1-byte tamper in tests/golden/ac01_expected.json triggers BA-LOCK-002 exit 1
    golden = root / "src" / "billing_core" / "tests" / "golden" / "ac01_expected.json"
    golden.write_text('{"ok": false}\n', encoding="utf-8")
    assert cli_main(["check-ba", "billing_core", "--json"]) == 1

    # Locked artifacts deleted from disk remain visible as integrity failures.
    golden.unlink()
    code, errors = verify_lock.verify_approval_lock("billing_core", root, require_lock=True)
    assert code == 1
    assert any("deleted or missing from disk" in error["message"] for error in errors)

    # AC-07: Worker shell attempt at approve spec denied
    deny_res = evaluate_pre_tool(
        {"toolCall": {"name": "run_command", "args": {"CommandLine": "uv run odoo-harness approve spec billing_core"}}},
        repo_root=REPO_ROOT,
        enforce_cedar=True,
    )
    assert deny_res["decision"] == "deny"


def test_approval_lock_qa_review_validates_custom_run_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _ = _setup_generic_repo(tmp_path / "qa", with_qa_hook=True)
    mod = _load_ba_mod("approval_lock.py", "approval_lock_custom_run_test")
    custom_run = tmp_path / "external-run"
    custom_run.mkdir()
    ac_path = root / "docs" / "02_specs" / "billing_core" / "ac_contract.json"
    ac_sha = mod._sha256_file(ac_path)

    # A superficially passing external record must fail the real QA schema gate.
    qa_path = custom_run / "qa_review.pre_tdd.r1.json"
    qa_path.write_text(
        json.dumps(
            {"status": "PASS", "blocking_count": 0, "ac_contract_sha256": ac_sha}
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(mod, "_sign_lock_file", lambda *_args: None)
    with pytest.raises(ValueError, match="Invalid pre-TDD review"):
        mod.write_approval_lock(
            "billing_core", root, approved_by="alice", run_dir=custom_run
        )
    assert not (root / "docs" / "02_specs" / "billing_core" / "approval_lock.json").exists()

    # A full valid record in that same external run directory passes validation.
    qa_ok = {
        "schema_version": 1,
        "task_id": "T-101",
        "phase": "pre_tdd",
        "qa_round": 1,
        "isolation_mode": "cold_subagent",
        "blocking_count": 0,
        "qa_edge_cases_checked": True,
        "status": "PASS",
        "findings": [],
        "edge_cases_added": [],
        "ac_contract_sha256": ac_sha,
        "spec_bundle_sha256": "sha256:" + "0" * 64,
        "commit_sha": None,
        "proof_state_sha256": None,
    }
    qa_path.write_text(json.dumps(qa_ok), encoding="utf-8")
    monkeypatch.setattr(mod, "_sign_lock_file", lambda *_args: None)
    payload = mod.write_approval_lock(
        "billing_core", root, approved_by="alice", run_dir=custom_run
    )
    assert payload["qa_pre_tdd_sha256"] == mod._sha256_file(qa_path)


def test_write_approval_lock_direct_call_rejects_agent_without_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, spec_dir = _setup_generic_repo(tmp_path / "agent-lock")
    mod = _load_ba_mod("approval_lock.py", "approval_lock_agent_denial_test")
    monkeypatch.setenv("ODOO_HARNESS_AGENT", "1")
    with pytest.raises(
        ValueError, match=r"write_approval_lock.*ODOO_HARNESS_AGENT=1"
    ):
        mod.write_approval_lock("billing_core", root, approved_by="alice")
    assert not (spec_dir / "approval_lock.json").exists()
    assert not (spec_dir / "approval_lock.json.sig").exists()


def test_ba_pipeline_plugin_isolation_and_config_schema_parity() -> None:
    """PLUG-002 & config/schema parity: ba-pipeline isolated, zero stack imports, enum parity."""
    plugins = {p.plugin_id: p for p in load_enabled_plugins(REPO_ROOT)}
    assert "ba-pipeline" in plugins
    assert plugins["ba-pipeline"].manifest["kind"] == "ba"
    assert plugins["ba-pipeline"].manifest["depends_on"] == []
    assert scan_core_imports(REPO_ROOT) == []

    schema = json.loads((REPO_ROOT / "harness" / "core" / "schemas" / "ac_contract.v1.json").read_text(encoding="utf-8"))
    cfg = yaml.safe_load((REPO_ROOT / "harness" / "config.yaml").read_text(encoding="utf-8"))
    cfg_kinds = set(
        (cfg.get("plugins", {}).get("ba_pipeline", {}).get("required_diagrams_by_kind") or {}).keys()
    )
    schema_kinds = set(schema["properties"]["work_kind"]["enum"])
    assert cfg_kinds == schema_kinds
