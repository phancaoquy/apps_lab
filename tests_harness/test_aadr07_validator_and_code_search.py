"""T-020b TDD suite: Core validate_contract package and fail-closed ICodeSearch + context_packer binding."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from harness.cli import main as cli_main
from harness.context_packer import pack_module_context
from harness.core import plugin_loader as pl
from harness.core.adapters import code_search as cs
from harness.core.validate_contract import bridge_validator as bv
from harness.core.validate_contract import schema_loader as sl
from harness.core.validate_contract import stage_chain as sc

REPO_ROOT = Path(__file__).resolve().parents[1]


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True, encoding="utf-8")
    return proc.stdout.strip()


def _commit_file(repo: Path, rel: str, content: str, msg: str) -> str:
    target = repo / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8", newline="\n")
    _git(repo, "add", rel)
    _git(repo, "commit", "-m", msg)
    return _git(repo, "rev-parse", "HEAD")


def _setup_bridge_repo(tmp_path: Path) -> tuple[Path, Path, str, str, str]:
    main_repo = tmp_path / "repo"
    main_repo.mkdir()
    _git(main_repo, "init", "-b", "main")
    _git(main_repo, "config", "user.email", "test@example.com")
    _git(main_repo, "config", "user.name", "Test User")
    _commit_file(main_repo, "02_modules/apps/x_mod/models/x.py", "X = 1\n", "base")
    wt = tmp_path / "wt"
    _git(main_repo, "worktree", "add", "-b", "feat/x", str(wt))
    w_sha = _commit_file(wt, "02_modules/apps/x_mod/models/x.py", "X = 2\n", "work")
    _git(main_repo, "merge", "--no-ff", "feat/x", "-m", "merge feat/x")
    m_sha = _git(main_repo, "rev-parse", "HEAD")
    r_sha = _commit_file(main_repo, "docs/06_project/modules/x_mod/REFERENCE.md", "# ref\n", "release")
    return main_repo, wt, w_sha, m_sha, r_sha


def _write_bridge_contracts(run_dir: Path, w_sha: str, m_sha: str, deploy_sha: str, *, release_ok: bool = True) -> bv.BridgeInput:
    run_dir.mkdir(parents=True, exist_ok=True)
    zero_sha = "sha256:" + "0" * 64
    proof = {
        "schema_version": 1, "task_id": "T-1", "commit_sha": w_sha,
        "approval_lock_sha256": zero_sha, "dep_manifest_sha256": None, "static_gate_sha256": zero_sha,
        "precheck_passed": None, "evidence_dir": None, "media_sha256": None, "status": "PROVED",
        "idempotency": {"runs_executed": 2, "run_diff_empty": True, "orphaned_dbs": 0},
        "quantitative_proof": {
            "unit_ac": {"passed": 1, "failed": 0, "skipped": 0, "errors": 0},
            "stack_unit": None, "passed_test_nodes": ["tests/test_x.py::test_a"],
            "property_invariants": {"examples_tested": 0, "executed_property_ac_ids": [], "counterexamples": 0},
            "golden_fixtures": {"datasets_checked": 0, "executed_golden_ac_ids": [], "cell_mismatches": 0},
            "ui_ux_metrics": None,
        },
        "stack_extensions": {},
    }
    proof_path = run_dir / "proof_state.json"
    proof_path.write_text(json.dumps(proof), encoding="utf-8")
    decision = {
        "schema_version": 1, "task_id": "T-1", "review_round": 1, "decision": "APPROVED",
        "approved_worktree_sha": w_sha, "proof_state_sha256": sc.sha256_file(proof_path),
        "qa_post_code_sha256": None, "release_approved": True, "approved_target_version": "19.0.1.0.0" if release_ok else None,
        "required_artifacts_present": True, "manual_test_completed": True, "rejection_feedback": None,
        "decided_by": "alice", "decided_at": "2026-12-16T00:00:00Z", "stack_extensions": {},
    }
    dec_path = run_dir / "review_decision.r1.json"
    dec_path.write_text(json.dumps(decision), encoding="utf-8")
    receipt = {
        "schema_version": 1, "receipt_seq": 1, "task_id": "T-1", "target_unit": "x_mod",
        "target_env": "staging", "deployed_version": "19.0.1.0.0" if release_ok else None,
        "approved_worktree_sha": w_sha, "merged_main_sha": m_sha, "deployed_commit_sha": deploy_sha,
        "review_decision_sha256": sc.sha256_file(dec_path), "release_entry_hash": None, "git_tag": None,
        "idempotency_run2_changed": 0, "rollback_target_version": None, "rollback_target_commit_sha": None,
        "status": "DEPLOYED", "completed_at": "2026-12-16T00:00:00Z", "stack_extensions": {},
    }
    (run_dir / "deploy_receipt.staging.json").write_text(json.dumps(receipt), encoding="utf-8")
    return bv.BridgeInput(
        task_id="T-1", target_unit="x_mod", target_unit_path="02_modules/apps/x_mod",
        target_env="staging", merged_main_sha=m_sha, release_commit_sha=deploy_sha if release_ok else None,
    )


def test_schema_registry_and_pipeline_contracts_validation() -> None:
    """AADR-07:AC-01/AC-11: 13 schemas load dynamically, reject extra keys, and match 14-state .mmd."""
    plugins = pl.load_enabled_plugins(REPO_ROOT)
    reg = sl.load_schema_registry(REPO_ROOT, plugins)
    assert len(reg) >= 13
    bad_plugin = {"schema_version": 1, "id": "ok", "version": "1.0.0", "kind": "ba", "extra": True}
    assert sl.validate_artifact(reg["plugin"], bad_plugin)
    assert sl.validate_pipeline_config(REPO_ROOT) == []


def test_dual_sha_bridge_branch_a_b_and_tamper_failures(tmp_path: Path) -> None:
    """AADR-07:AC-02: Validates Branch A/B Dual-SHA Bridge and catches W..M drift, bad ancestry, and hook fail."""
    main_repo, _wt, w_sha, m_sha, r_sha = _setup_bridge_repo(tmp_path)
    run_dir = tmp_path / "runs"
    inp_b = _write_bridge_contracts(run_dir, w_sha, m_sha, r_sha, release_ok=True)
    assert bv.validate_dual_sha_bridge(main_repo, run_dir, inp_b, release_validator=lambda _ctx: []) == []
    assert bv.validate_post_deploy(main_repo, run_dir, inp_b, release_validator=lambda _ctx: []) == []
    assert bv.validate_dual_sha_bridge(main_repo, run_dir, inp_b, release_validator=lambda _ctx: ["tag_mismatch"]) == ["tag_mismatch"]

    _git(main_repo, "reset", "--hard", m_sha)
    inp_a = _write_bridge_contracts(run_dir, w_sha, m_sha, m_sha, release_ok=False)
    assert bv.validate_dual_sha_bridge(main_repo, run_dir, inp_a) == []
    assert bv.validate_post_deploy(main_repo, run_dir, inp_a) == []

    bad_lineage = bv.BridgeInput(task_id="T-1", target_unit="x_mod", target_unit_path="02_modules/apps/x_mod", target_env="staging", merged_main_sha=w_sha, release_commit_sha=None)
    assert bv.validate_dual_sha_bridge(main_repo, run_dir, bad_lineage)


def test_icode_search_stripping_exclusion_and_fail_closed(tmp_path: Path) -> None:
    """AADR-07:AC-07: ICodeSearch strips comments cleanly, excludes golden/ac/.harness, and fails closed."""
    (tmp_path / "harness").mkdir()
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    mod = tmp_path / "02_modules" / "apps" / "x_mod"
    (mod / "models").mkdir(parents=True)
    (mod / "views").mkdir(parents=True)
    (mod / "static" / "src").mkdir(parents=True)
    (mod / "tests" / "golden").mkdir(parents=True)
    (mod / "tests" / "ac").mkdir(parents=True)
    (tmp_path / ".harness").mkdir()
    (mod / "models" / "m.py").write_text(
        '"""Secret docstring.\nline2"""\ndef real_fn(x):\n    # FAKE-LOGIC secret\n    return f"val={x}"\n',
        encoding="utf-8",
    )
    (mod / "views" / "v.xml").write_text("<!-- FAKE-LOGIC xml -->\n<odoo>\n  <record id=\"r1\"/>\n</odoo>\n", encoding="utf-8")
    (mod / "static" / "src" / "w.js").write_text('// FAKE-LOGIC js\nconst url = "http://keep//me";\nexport function run() { return 1; }\n', encoding="utf-8")
    (mod / "tests" / "golden" / "g.json").write_text('{"secret_golden": "GOLDEN-ONLY-999"}\n', encoding="utf-8")
    (mod / "tests" / "ac" / "test_a.py").write_text("SECRET_AC = 'AC-ONLY-888'\n", encoding="utf-8")

    search = cs.ICodeSearch(tmp_path)
    stripped_py = search.query({"mode": "code_stripped", "path": "02_modules/apps/x_mod/models/m.py", "strip_comments": False, "strip_docstrings": False})
    assert "FAKE-LOGIC" not in stripped_py["text"] and "Secret docstring" not in stripped_py["text"]
    assert "def real_fn(x):" in stripped_py["text"] and stripped_py["text"].splitlines()[2] == "def real_fn(x):"
    outline = search.query({"mode": "ast_outline", "path": "02_modules/apps/x_mod/models/m.py"})
    assert "def real_fn(x)" in outline["text"] and "FAKE-LOGIC" not in outline["text"]
    stripped_xml = search.query({"mode": "code_stripped", "path": "02_modules/apps/x_mod/views/v.xml"})
    assert "FAKE-LOGIC" not in stripped_xml["text"] and 'id="r1"' in stripped_xml["text"]
    stripped_js = search.query({"mode": "code_stripped", "path": "02_modules/apps/x_mod/static/src/w.js"})
    assert "FAKE-LOGIC" not in stripped_js["text"] and "http://keep//me" in stripped_js["text"]

    assert search.query({"mode": "fulltext", "query": "FAKE-LOGIC"})["hits"] == []
    assert search.query({"mode": "fulltext", "query": "GOLDEN-ONLY-999"})["hits"] == []
    assert any(h["path"].endswith("models/m.py") for h in search.query({"mode": "fulltext", "query": "real_fn"})["hits"])

    (mod / "models" / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    with pytest.raises(cs.CodeSearchParseError):
        search.query({"mode": "code_stripped", "path": "02_modules/apps/x_mod/models/broken.py"})
    with pytest.raises(cs.CodeSearchDeniedError):
        search.query({"mode": "code_stripped", "path": "02_modules/apps/x_mod/tests/golden/g.json"})


def test_context_packer_and_cli_integration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """AADR-07:AC-07/11: context_packer uses sanitized ICodeSearch, CLI validate-contract passes, PLUG-002 clean."""
    (tmp_path / "harness").mkdir()
    (tmp_path / "harness" / "config.yaml").write_text("version: 1\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    mod = tmp_path / "02_modules" / "apps" / "demo_x"
    (mod / "models").mkdir(parents=True)
    (mod / "tests" / "golden").mkdir(parents=True)
    (mod / "__manifest__.py").write_text("{'name': 'Demo', 'depends': ['base']}\n", encoding="utf-8")
    (mod / "models" / "demo.py").write_text("def visible_api():\n    # SECRET-COMMENT-XYZ\n    return True\n", encoding="utf-8")
    (mod / "tests" / "golden" / "fix.json").write_text('{"k": "SECRET-GOLDEN-XYZ"}\n', encoding="utf-8")

    ctx = pack_module_context("demo_x", tmp_path)
    dump = json.dumps(ctx)
    assert "visible_api" in dump and "SECRET-COMMENT-XYZ" not in dump and "SECRET-GOLDEN-XYZ" not in dump

    monkeypatch.chdir(REPO_ROOT)
    assert cli_main(["validate-contract", "--config", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["valid"] is True and pl.scan_core_imports(REPO_ROOT) == []
