"""AADR-09b & AADR-10:AC-05 E2E tests: plugin-filtered install, active schema parity, non-Odoo Branch A."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

from harness.checks.freeze_lock import collect_frozen_hashes
from harness.checks.memory_lock import (
    _m2_arch_inputs,
    canonical_sha256,
    m2_public_trace_record,
)
from harness.cli import build_parser
from harness.cli import main as cli_main
from harness.core.fsm.store import StateStore
from harness.core.plugin_loader import load_enabled_plugins, scan_core_imports
from harness.core.review.decide import ReviewDecisionInput, record_review_decision
from harness.core.skill_governance import audit_ssot_and_projection
from harness.core.validate_contract import load_schema_registry, sha256_file
from harness.installer import InstallOptions, install_or_update
from harness.plugins.verifiers.tla_tlc.trace_validator import validate_trace

REPO_ROOT = Path(__file__).resolve().parents[1]


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return proc.stdout.strip()


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "ci@example.com")
    _git(repo, "config", "user.name", "CI")


def _write_json(path: Path, payload: dict[str, Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    path.write_text(data, encoding="utf-8", newline="\n")
    return "sha256:" + hashlib.sha256(data.encode("utf-8")).hexdigest()


def test_active_plugins_and_schema_ssot() -> None:
    """AADR-09:AC-01/02/12 & AADR-10:AC-01: active plugins, PLUG-001/002 clean, zero skill drift."""
    assert scan_core_imports(REPO_ROOT) == []
    plugins = load_enabled_plugins(REPO_ROOT)
    assert {p.plugin_id for p in plugins} == {"verifiers", "dev-pipeline", "ba-pipeline", "odoo-stack", "deploy-harden", "doc-pipeline", "desk-ui", "final-review"}
    registry = load_schema_registry(REPO_ROOT, plugins)
    assert len(registry) == 18
    assert audit_ssot_and_projection(REPO_ROOT) == []


def test_install_plugins_isolation_non_odoo_then_add_odoo_stack(tmp_path: Path) -> None:
    """AADR-10:AC-05 & AADR-09:AC-07: --plugins filters Odoo code/skills out, then adds cleanly."""
    parser = build_parser()
    ns = parser.parse_args(["install", str(tmp_path), "--plugins", "ba-pipeline,dev-pipeline", "--dry-run"])
    assert ns.plugins == "ba-pipeline,dev-pipeline"

    dst = tmp_path / "generic_app"
    rep1 = install_or_update(
        REPO_ROOT,
        dst,
        opts=InstallOptions(plugins=("ba-pipeline", "dev-pipeline")),
    )
    assert rep1.ok is True
    assert not (dst / "01_base").exists()
    assert not (dst / "02_modules").exists()
    assert not (dst / "harness" / "standards").exists()
    assert not (dst / "harness" / "plugins" / "odoo-stack").exists()
    assert (dst / "harness" / "plugins" / "ba-pipeline" / "plugin.json").is_file()
    assert (dst / "harness" / "plugins" / "dev-pipeline" / "plugin.json").is_file()

    cfg1 = yaml.safe_load((dst / "harness" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg1["enabled_plugins"] == ["ba-pipeline", "dev-pipeline"]
    projected1 = {d.name for d in (dst / ".agents" / "skills").iterdir() if d.is_dir()}
    assert "ba-brd" in projected1 and "tdd" in projected1
    assert not any(name.startswith("odoo-") for name in projected1)

    rep2 = install_or_update(
        REPO_ROOT,
        dst,
        opts=InstallOptions(is_update=True, plugins=("ba-pipeline", "dev-pipeline", "odoo-stack")),
    )
    assert rep2.ok is True
    assert (dst / "harness" / "plugins" / "odoo-stack" / "plugin.json").is_file()
    projected2 = {d.name for d in (dst / ".agents" / "skills").iterdir() if d.is_dir()}
    assert "odoo-auto-develop" in projected2


def test_non_odoo_branch_a_e2e_zero_odoo_imports(tmp_path: Path, monkeypatch: Any) -> None:
    """AADR-09:AC-07: Public CLI drives a signed, tested non-Odoo task to Branch A DONE."""
    repo = tmp_path / "generic_app"
    (repo / "src" / "calc" / "tests").mkdir(parents=True)
    (repo / "docs" / "02_specs" / "calc").mkdir(parents=True)
    shutil.copytree(REPO_ROOT / "harness", repo / "harness")
    trace_model = Path("docs/05_workflows/agentic_arch/03_orchestrator_fsm.mmd")
    (repo / trace_model).parent.mkdir(parents=True)
    shutil.copyfile(REPO_ROOT / trace_model, repo / trace_model)
    (repo / "pyproject.toml").write_text("[project]\nname = 'generic-app'\nversion = '0.1.0'\n", encoding="utf-8")
    cfg_path = repo / "harness" / "config.yaml"
    config = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    config["enabled_plugins"] = ["verifiers", "ba-pipeline", "dev-pipeline"]
    config["fsm"]["worktree_root"] = ".worktrees"
    cfg_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    (repo / ".gitignore").write_text(".agents/skills/\n.worktrees/\n.harness/\n__pycache__/\n.pytest_cache/\n", encoding="utf-8")
    (repo / "AGENTS.md").write_text("# Generic test agent\n", encoding="utf-8")
    (repo / "docs" / "00_raw_inputs").mkdir(parents=True)
    (repo / "docs" / "00_raw_inputs" / "calc.md").write_text("# Calculator requirements\n", encoding="utf-8")
    (repo / "docs" / "02_specs" / "calc" / "calc.md").write_text("# Calculator spec\n", encoding="utf-8")
    (repo / "src" / "calc" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "src" / "calc" / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    (repo / "src" / "calc" / "tests" / "test_calc.py").write_text(
        "from src.calc.calc import add\ndef test_add() -> None:\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    task_id = "T-GEN-1"
    run_dir = repo / ".harness" / "runs" / task_id
    ac_path = repo / "docs" / "02_specs" / "calc" / "ac_contract.json"
    ac_sha = _write_json(
        ac_path,
        {
            "schema_version": 1,
            "task_id": task_id,
            "feature_id": "F-GEN-1",
            "target_unit": "calc",
            "work_kind": "small_feature",
            "lifecycle_mode": "new",
            "raw_inputs": ["docs/00_raw_inputs/calc.md"],
            "ui_probe": {"mode": "backend_only", "entry_target": None},
            "write_scope": {"target_unit_path": "src/calc", "allowed_paths": ["src/calc/**"]},
            "acceptance_criteria": [
                {"ac_id": "AC-01", "type": "unit", "description": "Add two values", "depends_on": [], "test_node": "tests/test_calc.py::test_add", "max_retries": 1}
            ],
            "stack_extensions": {},
        },
    )
    ac_sha = sha256_file(ac_path)

    (repo / ".github").mkdir()
    key_path = repo / ".harness" / "test_spec_key"
    key_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key_path)], check=True, capture_output=True)
    public_key = key_path.with_suffix(".pub").read_text(encoding="utf-8").split()
    (repo / ".github" / "allowed_signers").write_text(
        f'alice namespaces="odoo-harness-spec" {public_key[0]} {public_key[1]}\n'
        f'alice namespaces="odoo-harness-review" {public_key[0]} {public_key[1]}\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("ODOO_HARNESS_SSH_KEY", str(key_path))
    (repo / "HARNESS_LOCK.sha256").write_text(
        "# disposable test seal\n" + "".join(
            f"{digest}  {rel}\n" for rel, digest in collect_frozen_hashes(repo).items()
        ),
        encoding="utf-8",
    )
    _init_repo(repo)
    _git(repo, "config", "core.autocrlf", "false")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "chore: bootstrap generic app")
    monkeypatch.chdir(repo)

    pre_qa = {
        "schema_version": 1, "task_id": task_id, "phase": "pre_tdd", "qa_round": 1,
        "isolation_mode": "test_signed_fixture", "blocking_count": 0, "qa_edge_cases_checked": True,
        "status": "PASS", "findings": [], "edge_cases_added": [], "ac_contract_sha256": ac_sha,
        "spec_bundle_sha256": "sha256:" + "0" * 64, "commit_sha": None, "proof_state_sha256": None,
    }
    _write_json(run_dir / "qa_review.pre_tdd.r1.json", pre_qa)

    assert cli_main(["fsm", "start", task_id, "--unit", "calc", "--json"]) == 10
    assert StateStore.from_repo(repo).get_task(task_id)["state"] == "AADR01_WAIT_APPROVAL"
    wt = (repo / str(StateStore.from_repo(repo).get_task(task_id)["worktree_path"])).resolve()
    ac_sha = sha256_file(wt / "docs" / "02_specs" / "calc" / "ac_contract.json")
    pre_qa["ac_contract_sha256"] = ac_sha
    _write_json(run_dir / "qa_review.pre_tdd.r1.json", pre_qa)
    assert cli_main(["fsm", "resume", task_id, "--json"]) == 10
    assert StateStore.from_repo(repo).get_task(task_id)["state"] == "AADR01_WAIT_APPROVAL"
    assert cli_main(["approve", "spec", "calc", "--by", "alice", "--tid", task_id, "--json"]) == 0
    assert cli_main(["fsm", "resume", task_id, "--json"]) == 10
    assert StateStore.from_repo(repo).get_task(task_id)["state"] == "AADR03_DEP_GATE"
    assert wt.is_dir()
    _git(wt, "add", "docs/02_specs/calc/approval_lock.json", "docs/02_specs/calc/approval_lock.json.sig")
    _git(wt, "commit", "-m", "chore(calc): approve specification baseline")
    assert cli_main(["fsm", "resume", task_id, "--json"]) == 10
    assert StateStore.from_repo(repo).get_task(task_id)["state"] == "AADR04_EXEC_LOOP"
    run_dir = repo / ".harness" / "runs" / task_id

    (wt / "src" / "calc" / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b + 0\n", encoding="utf-8")
    _git(wt, "add", "-A")
    _git(wt, "commit", "-m", "feat(calc): implement AC-01")
    w_sha = _git(wt, "rev-parse", "HEAD")
    assert cli_main(["fsm", "resume", task_id, "--json"]) == 10
    assert StateStore.from_repo(repo).get_task(task_id)["state"] == "AADR05_KERNEL_PROOF"
    assert cli_main(["fsm", "resume", task_id, "--json"]) == 10
    proof = json.loads((run_dir / "proof_state.json").read_text(encoding="utf-8"))
    assert proof["status"] == "PROVED"
    assert "tests/test_calc.py::test_add" in proof["quantitative_proof"]["passed_test_nodes"]
    proof_sha = "sha256:" + hashlib.sha256((run_dir / "proof_state.json").read_bytes()).hexdigest()
    _write_json(
        run_dir / "qa_review.post_code.r1.json",
        {
            "schema_version": 1, "task_id": task_id, "phase": "post_code", "qa_round": 1,
            "isolation_mode": "test_signed_fixture", "blocking_count": 0, "qa_edge_cases_checked": None,
            "status": "PASS", "findings": [], "edge_cases_added": [], "ac_contract_sha256": ac_sha,
            "spec_bundle_sha256": None, "commit_sha": w_sha, "proof_state_sha256": proof_sha,
        },
    )
    assert cli_main(["fsm", "resume", task_id, "--json"]) == 10
    assert StateStore.from_repo(repo).get_task(task_id)["state"] == "AADR06_WAIT_REVIEW"

    record = record_review_decision(
        repo,
        ReviewDecisionInput(
            task_id=task_id, target_unit="calc", decision="APPROVED", release_approved=True,
            approved_target_version="0.0.0", manual_test_completed=True,
            decided_by="alice", sign_key_path=key_path,
        ),
    )
    assert record["exit_code"] == 0, record
    assert cli_main(["fsm", "resume", task_id, "--json"]) == 0
    assert StateStore.from_repo(repo).get_task(task_id)["state"] == "DONE"
    assert cli_main(["fsm", "resume", task_id, "--json"]) == 0
    assert validate_trace(run_dir / "fsm_trace.jsonl", REPO_ROOT, complete=True) == []
    fingerprint = canonical_sha256(_m2_arch_inputs(repo, load_enabled_plugins(repo)))
    receipt = m2_public_trace_record(repo, task_id, fingerprint)
    assert receipt["path"] == f".harness/runs/{task_id}/fsm_trace.jsonl"
    assert StateStore.from_repo(repo).find_task_for_unit("calc") is None
    assert not any(m.startswith("odoo") or "odoo_stack" in m for m in sys.modules)
