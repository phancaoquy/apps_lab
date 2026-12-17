"""Tests for Stage 1 governance: Config v2, work-kind BA tiering, AC lint, classifier, and memory ledger."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from harness.checks.ac_lint import check_ac_quality
from harness.checks.ba_diagram_gate import check_ba_gate
from harness.checks.freeze_lock import is_frozen_harness_path, verify_harness_lock_file
from harness.checks.memory_lock import (
    approve_artifact,
    check_memory_integrity,
    load_approvals,
)
from harness.checks.risk_classifier import classify_change
from harness.checks.state_check import check_project_state
from harness.cli import main as cli_main
from harness.config import load_harness_config
from harness.hooks.pre_tool_guard import evaluate_pre_tool
from harness.runner import get_repo_root
from harness.scaffold import scaffold_module
from harness.state import (
    add_task,
    append_timeline,
    complete_task,
    create_adr,
    load_tasks,
    record_verification_result,
    save_features,
    save_tasks,
    start_task,
)


def _init_repo(tmp_path: Path) -> Path:
    (tmp_path / "02_modules" / "apps").mkdir(parents=True)
    (tmp_path / "02_modules" / "custom").mkdir(parents=True)
    (tmp_path / "specs" / "templates").mkdir(parents=True)
    (tmp_path / "docs" / "01_requirements").mkdir(parents=True)
    (tmp_path / "docs" / "adr").mkdir(parents=True)
    (tmp_path / "project").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
    (tmp_path / "harness").mkdir(exist_ok=True)
    (tmp_path / "harness" / "config.yaml").write_text("plugins:\n  enabled_plugins: []\n", encoding="utf-8")
    save_features(tmp_path, {"schema_version": 1, "features": []})
    save_tasks(tmp_path, {"schema_version": 1, "tasks": []})
    append_timeline(tmp_path, event="milestone", summary="Init test repo", commit="abc1234")
    return tmp_path


def _copy_templates(spec_dir: Path) -> None:
    src = get_repo_root() / "docs" / "02_specs" / "templates"
    spec_dir.mkdir(parents=True, exist_ok=True)
    for fname in ("flow.mmd", "state.mmd", "erd.mmd"):
        (spec_dir / fname).write_bytes((src / fname).read_bytes())


def _write_clear_spec(
    root: Path,
    module: str,
    *,
    kind: str = "small_feature",
    vietnamese: bool = False,
    with_states: bool = False,
) -> Path:
    if vietnamese:
        body = (
            f"# Mô tả {module}\n\n"
            f"- Tier: `custom`\n"
            f"- Kind: `{kind}`\n\n"
            "## Problem Statement\n\nChuẩn hóa quy trình.\n\n"
            "## Module Scope\n\n- Tier: `custom`\n- Dependencies: `base`\n\n"
            "## Security & Multi-Company\n\n- User và Manager group, tách `company_id`.\n\n"
            "## Acceptance Criteria\n\n"
            "- [ ] **AC-01**: Cho nhân viên (User) ở trạng thái draft, khi bấm gửi duyệt, "
            "thì trạng thái chuyển sang confirmed.\n"
            "- [ ] **AC-02**: Cho người dùng không có quyền Manager, khi cố gắng duyệt, "
            "thì hệ thống từ chối bằng AccessError.\n"
        )
    else:
        state_clause = (
            " covering states draft, confirmed, and done"
            if with_states
            else ""
        )
        body = (
            f"# Demo {module}\n\n"
            f"- Tier: `custom`\n"
            f"- Kind: `{kind}`\n\n"
            "## Problem Statement\n\nTrack order approvals.\n\n"
            "## Module Scope\n\n- Tier: `custom`\n- Dependencies: `base`\n\n"
            "## Security & Multi-Company\n\n- User and Manager groups with `company_id` rule.\n\n"
            "## Acceptance Criteria\n\n"
            f"- [ ] **AC-01**: Given a Sales User with a record{state_clause}, "
            "when the Manager clicks Confirm, then state becomes confirmed and later done.\n"
            "- [ ] **AC-02**: Given a non-manager User, when attempting to confirm or access "
            "another company record, then AccessError is raised and the action is denied.\n"
        )
    spec_path = root / "specs" / f"{module}.md"
    spec_path.write_text(body, encoding="utf-8", newline="\n")
    return spec_path


def test_config_v2_schema_and_defaults() -> None:
    cfg = load_harness_config(get_repo_root())
    assert cfg["version"] == "2.0-pipeline"
    for key in (
        "pipeline",
        "hitl",
        "ba_gate",
        "ac_quality",
        "risk",
        "memory_integrity",
        "stage2",
        "evidence",
        "staging",
        "deploy",
    ):
        assert key in cfg
    assert cfg["stage2"]["trigger"] == "after_stage1"
    assert cfg["ba_gate"]["required_diagrams_by_kind"]["bugfix"] == []
    assert cfg["ba_gate"]["required_diagrams_by_kind"]["data_only"] == ["erd.mmd"]


def test_work_kind_ba_tiering_and_spec_tamper_detection(tmp_path: Path) -> None:
    root = _init_repo(tmp_path)

    # 1. small_feature & bugfix require 0 diagrams, only specs/<mod>.md + APPROVED.lock
    _write_clear_spec(root, "quick_fix", kind="bugfix")
    assert check_ba_gate("quick_fix", root, require_lock=False) == []
    assert any(
        v.rule_id == "BA-LOCK-001"
        for v in check_ba_gate("quick_fix", root, require_lock=True)
    )

    rec = approve_artifact(root, "spec", "quick_fix", approved_by="octocat")
    assert rec["approved_by"] == "octocat"
    assert "specs/quick_fix.md" in rec["files"]
    assert check_ba_gate("quick_fix", root, require_lock=True) == []

    # 1-byte tamper in specs/quick_fix.md fails BA-LOCK-001
    spec_md = root / "specs" / "quick_fix.md"
    spec_md.write_text(spec_md.read_text(encoding="utf-8") + " ", encoding="utf-8", newline="\n")
    tamper_viols = check_ba_gate("quick_fix", root, require_lock=True)
    assert any(v.rule_id == "BA-LOCK-001" and v.path == "specs/quick_fix.md" for v in tamper_viols)

    # 2. data_only requires only erd.mmd
    _write_clear_spec(root, "master_data", kind="data_only")
    viols_data = check_ba_gate("master_data", root, require_lock=False)
    assert any(v.rule_id == "BA-DIAG-001" for v in viols_data)
    (root / "specs" / "master_data").mkdir()
    src_erd = get_repo_root() / "docs" / "02_specs" / "templates" / "erd.mmd"
    (root / "specs" / "master_data" / "erd.mmd").write_bytes(src_erd.read_bytes())
    assert check_ba_gate("master_data", root, require_lock=False) == []

    # 3. workflow requires all 3 diagrams
    _write_clear_spec(root, "full_flow", kind="workflow", with_states=True)
    (root / "specs" / "full_flow").mkdir()
    (root / "specs" / "full_flow" / "erd.mmd").write_bytes(src_erd.read_bytes())
    wf_viols = check_ba_gate("full_flow", root, require_lock=False)
    missing_paths = {v.path for v in wf_viols if v.rule_id == "BA-DIAG-001"}
    assert "specs/full_flow/flow.mmd" in missing_paths
    assert "specs/full_flow/state.mmd" in missing_paths


def test_ac_quality_lint_english_vietnamese_and_failures(tmp_path: Path) -> None:
    root = _init_repo(tmp_path)

    # Valid English spec + state.mmd coverage
    _write_clear_spec(root, "clean_en", kind="workflow", with_states=True)
    (root / "specs" / "clean_en").mkdir()
    (root / "specs" / "clean_en" / "state.mmd").write_text(
        "stateDiagram-v2\n    [*] --> draft\n    draft --> confirmed\n    confirmed --> done\n",
        encoding="utf-8",
        newline="\n",
    )
    rep_en = check_ac_quality("clean_en", root)
    assert rep_en.clarity == "CLEAR"
    assert rep_en.ac_count == 2

    # Valid Vietnamese spec
    _write_clear_spec(root, "clean_vi", kind="small_feature", vietnamese=True)
    rep_vi = check_ac_quality("clean_vi", root)
    assert rep_vi.clarity == "CLEAR"

    # Bad spec hitting AC-LINT-001, 002, 003, 004, 005
    (root / "specs" / "bad_ac").mkdir()
    (root / "specs" / "bad_ac" / "state.mmd").write_text(
        "stateDiagram-v2\n    [*] --> draft\n    draft --> archived\n",
        encoding="utf-8",
        newline="\n",
    )
    (root / "specs" / "bad_ac.md").write_text(
        "# Bad AC\n\n"
        "## Problem Statement\np\n\n"
        "## Module Scope\ns\n\n"
        "## Security & Multi-Company\n- User group access.\n\n"
        "## Acceptance Criteria\n\n"
        "- [ ] **AC-01**: Load record nhanh, hiển thị phù hợp, v.v.\n",
        encoding="utf-8",
        newline="\n",
    )
    rep_bad = check_ac_quality("bad_ac", root)
    assert rep_bad.clarity == "UNCLEAR"
    rules = {v.rule_id for v in rep_bad.violations}
    assert {"AC-LINT-001", "AC-LINT-002", "AC-LINT-003", "AC-LINT-004", "AC-LINT-005"} <= rules


def test_risk_classifier_tiers_and_core_detection(tmp_path: Path) -> None:
    root = _init_repo(tmp_path)

    # T0: chore path only
    doc_file = root / "docs" / "note.md"
    doc_file.write_text("# Doc\n", encoding="utf-8")
    res_t0 = classify_change(root, paths=[doc_file])
    assert res_t0.tier == "T0"
    assert res_t0.required_hitl == []

    # T3: unclear AC blocks merge
    (root / "specs" / "unclear_mod.md").write_text(
        "# U\n\n## Problem Statement\np\n\n## Module Scope\ns\n\n"
        "## Security & Multi-Company\nnone\n\n## Acceptance Criteria\n- [ ] **AC-01**: works fast.\n",
        encoding="utf-8",
    )
    res_t3 = classify_change(root, module="unclear_mod")
    assert res_t3.tier == "T3"
    assert res_t3.merge_allowed is False
    assert "HITL-1:spec" in res_t3.required_hitl

    # T1: clear small_feature without security/core triggers -> no HITL-3:code_core
    _write_clear_spec(root, "simple_feat", kind="small_feature")
    addon_t1 = scaffold_module(
        "simple_feat",
        tier="custom",
        target_root=root / "02_modules" / "custom",
        repo_root=root,
        register_state=False,
    )
    shutil.rmtree(addon_t1 / "security")
    res_t1 = classify_change(root, module="simple_feat")
    assert res_t1.tier == "T1"
    assert "HITL-3:code_core" not in res_t1.required_hitl
    assert "HITL-4:acceptance" in res_t1.required_hitl
    assert res_t1.evidence_mode == "screenshot"

    # Existing simple bugfix skips HITL-2:arch_design
    _write_clear_spec(root, "simple_bug", kind="bugfix")
    addon_bug = scaffold_module(
        "simple_bug",
        tier="custom",
        target_root=root / "02_modules" / "custom",
        repo_root=root,
        register_state=False,
    )
    shutil.rmtree(addon_bug / "security")
    res_bug = classify_change(root, module="simple_bug")
    assert res_bug.tier == "T1"
    assert res_bug.needs_arch_design is False
    assert "HITL-2:arch_design" not in res_bug.required_hitl

    # T2: inheriting core Odoo CE model (res.partner) triggers HITL-3:code_core & HITL-2
    _write_clear_spec(root, "core_ext", kind="small_feature")
    addon_t2 = scaffold_module(
        "core_ext",
        tier="custom",
        target_root=root / "02_modules" / "custom",
        repo_root=root,
        register_state=False,
    )
    (addon_t2 / "models" / "core_ext.py").write_text(
        "from odoo import fields, models\n\n\n"
        "class ResPartner(models.Model):\n"
        '    _inherit = "res.partner"\n\n'
        "    x_tag = fields.Char()\n",
        encoding="utf-8",
        newline="\n",
    )
    res_t2 = classify_change(root, module="core_ext")
    assert res_t2.tier == "T2"
    assert res_t2.risk_level == "HIGH"
    assert "core_model_inherit:res.partner" in res_t2.core_touches
    assert "HITL-3:code_core" in res_t2.required_hitl
    assert "HITL-2:arch_design" in res_t2.required_hitl


def test_memory_integrity_approvals_immutability_and_dedup(tmp_path: Path) -> None:
    root = _init_repo(tmp_path)

    # Scaffold + spec + architecture + design + ADR + feature + task
    _write_clear_spec(root, "order_app", kind="workflow", with_states=True)
    spec_dir = root / "specs" / "order_app"
    _copy_templates(spec_dir)
    (spec_dir / "state.mmd").write_text(
        "stateDiagram-v2\n    [*] --> draft\n    draft --> confirmed\n    confirmed --> done\n",
        encoding="utf-8",
        newline="\n",
    )
    (spec_dir / "architecture.md").write_text("# Architecture\n\nLayered core.\n", encoding="utf-8")
    (spec_dir / "design.md").write_text("# Design\n\nForm + Kanban.\n", encoding="utf-8")

    scaffold_module(
        "order_app",
        tier="apps",
        repo_root=root,
        register_state=True,
    )
    record_verification_result(root, module="order_app", tier="apps", stage1_passed=True)
    t1 = add_task(root, title="Implement approval flow", module="order_app", ac_ids=["AC-01"])
    start_task(root, t1["id"])
    complete_task(root, t1["id"])

    adr1 = create_adr(root, title="Use Pure Domain Layer", status="Accepted")

    # Duplicate task title rejected
    with pytest.raises(ValueError, match="Duplicate task"):
        add_task(root, title="  implement   approval flow ", module="order_app")

    # Approve every artifact type
    r_spec = approve_artifact(root, "spec", "order_app", approved_by="alice")
    r_arch = approve_artifact(root, "architecture", "order_app", approved_by="alice")
    r_des = approve_artifact(root, "design", "order_app", approved_by="bob")
    r_adr = approve_artifact(root, "adr", "ADR-0001", approved_by="alice")
    r_feat = approve_artifact(root, "feature", "order_app", approved_by="alice")
    r_task = approve_artifact(root, "task", t1["id"], approved_by="bob")
    (root / "harness" / "dummy.py").write_text("X = 1\n", encoding="utf-8")
    approve_artifact(root, "harness", approved_by="alice")

    assert r_spec["version"] == 1
    assert r_arch["approved_by"] == "alice"
    assert r_des["approved_by"] == "bob"
    assert r_adr["adr_status"] == "Accepted"
    assert r_feat["artifact_id"] == "order_app"
    assert r_task["task_snapshot"]["status"] == "done"
    assert (root / "HARNESS_LOCK.sha256").is_file()
    assert len(load_approvals(root)) == 7
    assert check_memory_integrity(root) == []
    assert check_project_state(root) == []

    # Duplicate re-approval without changes rejected
    with pytest.raises(ValueError, match="already approved"):
        approve_artifact(root, "adr", "ADR-0001", approved_by="alice")

    # Duplicate spec content under a new module name rejected
    _write_clear_spec(root, "order_app_copy", kind="workflow", with_states=True)
    (root / "specs" / "order_app_copy.md").write_text(
        (root / "specs" / "order_app.md").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    _copy_templates(root / "specs" / "order_app_copy")
    (root / "specs" / "order_app_copy" / "state.mmd").write_text(
        (spec_dir / "state.mmd").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Duplicate content"):
        approve_artifact(root, "spec", "order_app_copy", approved_by="alice")
    (root / "specs" / "order_app_copy.md").unlink()
    shutil.rmtree(root / "specs" / "order_app_copy")

    # Re-approving modified architecture increments version & links supersedes
    (spec_dir / "architecture.md").write_text("# Architecture\n\nLayered core v2.\n", encoding="utf-8")
    r_arch2 = approve_artifact(root, "architecture", "order_app", approved_by="alice")
    assert r_arch2["version"] == 2
    assert r_arch2["supersedes"] == r_arch["bundle_sha256"]
    assert check_memory_integrity(root) == []

    # Tampering Accepted ADR triggers MEM-HIST-001
    orig_adr = adr1.read_text(encoding="utf-8")
    adr1.write_text(orig_adr + "\nSneaky edit.\n", encoding="utf-8")
    assert any(v.rule_id == "MEM-HIST-001" for v in check_memory_integrity(root))
    adr1.write_text(orig_adr, encoding="utf-8")

    # Tampering done task triggers MEM-HIST-002
    tasks_data = load_tasks(root)
    orig_title = tasks_data["tasks"][0]["title"]
    tasks_data["tasks"][0]["title"] = "Rewritten history"
    save_tasks(root, tasks_data)
    assert any(v.rule_id == "MEM-HIST-002" for v in check_memory_integrity(root))
    tasks_data["tasks"][0]["title"] = orig_title
    save_tasks(root, tasks_data)

    # Tampering timeline hash chain triggers MEM-CHAIN-001
    tl_path = root / "project" / "timeline.jsonl"
    tl_lines = tl_path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(tl_lines[-1])
    tampered["summary"] = "Forged summary"
    tl_lines[-1] = json.dumps(tampered)
    tl_path.write_text("\n".join(tl_lines) + "\n", encoding="utf-8")
    assert any(v.rule_id == "MEM-CHAIN-001" for v in check_project_state(root))


def test_pre_tool_guard_blocks_agent_approval_writes_and_commands(tmp_path: Path) -> None:
    for path_arg in (
        "docs/02_specs/demo/APPROVED.lock",
        "specs/demo/APPROVED.lock",
        "HARNESS_LOCK.sha256",
        "docs/06_project/approvals.jsonl",
        "project/approvals.jsonl",
        ".github/CODEOWNERS",
    ):
        res = evaluate_pre_tool(
            {"toolCall": {"name": "write_file", "args": {"Path": path_arg}}},
            repo_root=tmp_path,
        )
        assert res["decision"] == "deny", f"Expected deny for {path_arg}"

    for cmd in (
        "uv run odoo-harness approve spec demo",
        "echo x > HARNESS_LOCK.sha256",
        "rm specs/demo/APPROVED.lock",
    ):
        res = evaluate_pre_tool(
            {"toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}},
            repo_root=tmp_path,
        )
        assert res["decision"] == "deny", f"Expected deny for {cmd}"


def test_cli_stage1_commands_json(tmp_path: Path, monkeypatch: object, capsys: object) -> None:
    root = _init_repo(tmp_path)
    _write_clear_spec(root, "cli_demo", kind="small_feature")
    monkeypatch.chdir(root)  # type: ignore[attr-defined]

    assert cli_main(["check-ac", "cli_demo", "--json"]) == 0
    ac_out = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert ac_out["clarity"] == "CLEAR"

    assert cli_main(["classify", "cli_demo", "--json"]) == 0
    cls_out = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert cls_out["tier"] == "T1"

    assert cli_main(["check-memory", "--json"]) == 0
    mem_out = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert mem_out["passed"] is True


def test_dotfile_freeze_and_high_path_classification(tmp_path: Path) -> None:
    root = _init_repo(tmp_path)

    assert is_frozen_harness_path(".ruff.toml") is True
    assert is_frozen_harness_path(".agents/hooks.json") is True
    assert is_frozen_harness_path("./.pylintrc-mandatory") is True

    (root / ".ruff.toml").write_text("target-version = 'py312'\n", encoding="utf-8")
    (root / ".agents").mkdir(parents=True, exist_ok=True)
    (root / ".agents" / "hooks.json").write_text("{}\n", encoding="utf-8")
    (root / "harness" / "sample.py").write_text("X = 1\n", encoding="utf-8")

    rec = approve_artifact(root, "harness", approved_by="phancaoquy")
    assert ".ruff.toml" in rec["files"]
    assert ".agents/hooks.json" in rec["files"]
    assert verify_harness_lock_file(root) == []

    # 1-byte mutation of a dotfile must fail FREEZE-HASH-001
    (root / ".ruff.toml").write_text("target-version = 'py313'\n", encoding="utf-8")
    assert any(
        v.rule_id == "FREEZE-HASH-001" and v.path == ".ruff.toml"
        for v in verify_harness_lock_file(root)
    )

    # .github/workflows/ high_path detection must not lose leading dot
    wf_file = root / ".github" / "workflows" / "ci-stage1.yml"
    wf_file.parent.mkdir(parents=True, exist_ok=True)
    wf_file.write_text("name: CI\n", encoding="utf-8")
    cls_wf = classify_change(root, paths=[wf_file])
    assert cls_wf.risk_level == "HIGH"
    assert cls_wf.tier == "T2"
    assert any("high_path:.github/workflows/" in s for s in cls_wf.risk_signals)
