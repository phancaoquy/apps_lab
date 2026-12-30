"""Positive and negative proof tests for DOC-LANG-001, OUT-LANG-001, and TEXT-FILE-001."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness.checks import harness_hygiene, text_policy
from harness.checks.state_output import render_state_output, validate_state_output
from harness.core.plugin_loader import load_module_from_path
from harness.hooks.post_edit_lint import evaluate_post_tool
from harness.hooks.pre_tool_guard import evaluate_pre_tool
from harness.hooks.pre_tool_guard.interactive_guard import (
    evaluate_interactive_sealed_pre_tool,
)
from harness.hooks.pre_tool_guard.legacy_guard import evaluate_legacy_pre_tool

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_hygiene_mod():
    hygiene_path = REPO_ROOT / "harness" / "plugins" / "odoo-stack" / "checks" / "hygiene.py"
    return load_module_from_path(hygiene_path, mod_name="_test_odoo_hygiene_policy", cache=True)


def test_doc_lang_001_positive_and_negative(tmp_path: Path) -> None:
    raw_dir = tmp_path / "docs" / "00_raw_inputs"
    raw_dir.mkdir(parents=True)
    (raw_dir / "note.md").write_text("# Yêu cầu gốc từ người dùng\n", encoding="utf-8")

    req_dir = tmp_path / "docs" / "01_requirements"
    req_dir.mkdir(parents=True)
    (req_dir / "ok.md").write_text(
        "# Harness Spec\n\n"
        "Reference: Birgitta Böckeler (2026).\n\n"
        "```text\nVí dụ tiếng Việt trong code block\n```\n\n"
        "Quoted literal: `không có quyền`.\n",
        encoding="utf-8",
    )
    assert text_policy.check_english_first_docs(tmp_path) == []

    bad_req = req_dir / "demo.md"
    bad_req.write_text("# Title\n\nĐây là mô tả tiếng Việt.\n", encoding="utf-8")
    bad_root = tmp_path / "NOTES.md"
    bad_root.write_text("# Notes\n\n中文说明\n", encoding="utf-8")

    viols = text_policy.check_english_first_docs(tmp_path)
    by_path = {v.path: v for v in viols}
    assert set(by_path) == {"docs/01_requirements/demo.md", "NOTES.md"}
    assert by_path["docs/01_requirements/demo.md"].rule_id == "DOC-LANG-001"
    assert by_path["docs/01_requirements/demo.md"].line == 3
    assert by_path["NOTES.md"].rule_id == "DOC-LANG-001"
    assert by_path["NOTES.md"].line == 3


def test_doc_lang_001_skips_third_party_addons(tmp_path: Path) -> None:
    cfg_dir = tmp_path / "harness"
    cfg_dir.mkdir()
    (cfg_dir / "config.yaml").write_text(
        "plugins:\n  odoo_stack:\n    third_party_addons: ['vendor_mod']\n",
        encoding="utf-8",
    )
    vendor = tmp_path / "02_modules" / "apps" / "vendor_mod" / "doc"
    vendor.mkdir(parents=True)
    (vendor / "RELEASE_NOTES.md").write_text("# Ghi chú nhà cung cấp\n", encoding="utf-8")

    assert text_policy.check_english_first_docs(tmp_path) == []
    assert text_policy.check_unsolicited_text_files(tmp_path) == []


def test_out_lang_001_positive_and_negative() -> None:
    english_msg = render_state_output(
        "DONE | CLOSED",
        "T-01",
        "Updated token literal `không có quyền` cleanly.",
        {
            "commit": "`abc1234`",
            "probes": "Run 2 changed=0, Smoke 100% PASS",
            "artifact": ".harness/runs/t1/deploy_receipt.json",
        },
    )
    assert validate_state_output(english_msg) == []

    with pytest.raises(ValueError, match="Non-English prose detected"):
        render_state_output(
            "DONE | CLOSED",
            "T-01",
            "Đã hoàn thành kiểm tra hệ thống.",
            {
                "commit": "`abc1234`",
                "probes": "Run 2 changed=0",
                "artifact": ".harness/runs/t1/deploy_receipt.json",
            },
        )

    vn_msg = (
        "[DONE | CLOSED] T-01: Đã hoàn thành kiểm tra hệ thống.\n\n"
        "- **Delivery Receipt:**\n"
        "  - **Deployed Commit:** `abc1234`\n"
        "  - **Idempotency & Probes:** Run 2 changed=0\n"
        "- **Artifact:** `.harness/runs/t1/deploy_receipt.json`.\n"
    )
    viols = validate_state_output(vn_msg)
    assert len(viols) == 1
    assert viols[0].rule_id == "OUT-LANG-001"
    assert validate_state_output(vn_msg, require_english=False) == []


@pytest.mark.parametrize(
    "rel_path",
    [
        "SUMMARY.md",
        "notes.txt",
        "debug.log",
        "docs/scratch.txt",
        "02_modules/custom/anniversary_remind/NOTES.md",
        "02_modules/custom/anniversary_remind/dump.log",
    ],
)
def test_pre_tool_denies_unsolicited_new_text_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    rel_path: str,
) -> None:
    monkeypatch.delenv("ODOO_HARNESS_ALLOW_TEXT_FILES", raising=False)
    monkeypatch.delenv("ODOO_HARNESS_EXPLICIT_TEXT_PATHS", raising=False)
    monkeypatch.delenv("ODOO_HARNESS_AGENT", raising=False)
    payload = {"toolCall": {"name": "write_file", "args": {"Path": rel_path}}}

    sealed_res = evaluate_interactive_sealed_pre_tool(payload, tmp_path)
    legacy_res = evaluate_legacy_pre_tool(payload, tmp_path)
    assert sealed_res["decision"] == "deny"
    assert "TEXT-FILE-001" in sealed_res["reason"]
    assert legacy_res["decision"] == "deny"
    assert "TEXT-FILE-001" in legacy_res["reason"]

    monkeypatch.setenv("ODOO_HARNESS_AGENT", "1")
    cedar_res = evaluate_pre_tool(payload, repo_root=REPO_ROOT)
    assert cedar_res["decision"] == "deny"
    assert "TEXT-FILE-001" in cedar_res["reason"]


@pytest.mark.parametrize(
    "rel_path",
    [
        "data.json",
        "events.jsonl",
        "docs/01_requirements/demo.md",
        "docs/02_specs/demo/demo.md",
        "docs/03_adr/ADR-0099-demo.md",
        "docs/04_plans/active/demo.md",
        "docs/06_project/DEMO.md",
        "02_modules/custom/demo/README.rst",
        "02_modules/custom/demo/readme/USAGE.md",
        "02_modules/custom/demo/requirements.txt",
    ],
)
def test_pre_tool_allows_json_jsonl_and_canonical_pipeline_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    rel_path: str,
) -> None:
    monkeypatch.delenv("ODOO_HARNESS_ALLOW_TEXT_FILES", raising=False)
    monkeypatch.delenv("ODOO_HARNESS_EXPLICIT_TEXT_PATHS", raising=False)
    payload = {"toolCall": {"name": "write_file", "args": {"Path": rel_path}}}

    sealed_res = evaluate_interactive_sealed_pre_tool(payload, tmp_path)
    legacy_res = evaluate_legacy_pre_tool(payload, tmp_path)
    assert sealed_res["decision"] == "allow", f"sealed {rel_path}: {sealed_res}"
    assert legacy_res["decision"] == "allow", f"legacy {rel_path}: {legacy_res}"


def test_pre_tool_allows_existing_file_edits_and_explicit_user_overrides(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    existing = tmp_path / "NOTES.md"
    existing.write_text("# Existing notes\n", encoding="utf-8")

    for tool_name in ("edit_file", "write_file"):
        res = evaluate_interactive_sealed_pre_tool(
            {"toolCall": {"name": tool_name, "args": {"Path": "NOTES.md"}}},
            tmp_path,
        )
        assert res["decision"] == "allow"

    monkeypatch.setenv("ODOO_HARNESS_EXPLICIT_TEXT_PATHS", json.dumps(["SUMMARY.md"]))
    assert (
        evaluate_interactive_sealed_pre_tool(
            {"toolCall": {"name": "write_file", "args": {"Path": "SUMMARY.md"}}},
            tmp_path,
        )["decision"]
        == "allow"
    )
    assert (
        evaluate_interactive_sealed_pre_tool(
            {"toolCall": {"name": "write_file", "args": {"Path": "OTHER.md"}}},
            tmp_path,
        )["decision"]
        == "deny"
    )

    monkeypatch.delenv("ODOO_HARNESS_EXPLICIT_TEXT_PATHS", raising=False)
    monkeypatch.setenv("ODOO_HARNESS_ALLOW_TEXT_FILES", "1")
    assert (
        evaluate_interactive_sealed_pre_tool(
            {"toolCall": {"name": "write_file", "args": {"Path": "OTHER.md"}}},
            tmp_path,
        )["decision"]
        == "allow"
    )


def test_unsolicited_text_files_and_harness_hygiene_checks(tmp_path: Path) -> None:
    assert text_policy.check_english_first_docs(REPO_ROOT) == []
    assert text_policy.check_unsolicited_text_files(REPO_ROOT) == []
    assert harness_hygiene.check_harness_hygiene(REPO_ROOT, include_ruff=False) == []

    (tmp_path / "SUMMARY.md").write_text("# Stray\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("stray\n", encoding="utf-8")
    (tmp_path / "debug.log").write_text("log\n", encoding="utf-8")
    (tmp_path / "state.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / "events.jsonl").write_text("{}\n", encoding="utf-8")

    viols = text_policy.check_unsolicited_text_files(tmp_path)
    assert {v.path for v in viols} == {"SUMMARY.md", "notes.txt", "debug.log"}
    assert all(v.rule_id == "TEXT-FILE-001" for v in viols)


def test_code_hyg_001_and_post_edit_lint_cover_extra_prose_suffixes(tmp_path: Path) -> None:
    hygiene = _load_hygiene_mod()
    mod = tmp_path / "02_modules" / "custom" / "demo"
    mod.mkdir(parents=True)
    log_file = mod / "debug.log"
    log_file.write_text("boom\n", encoding="utf-8")
    rst_file = mod / "extra.rst"
    rst_file.write_text("notes\n", encoding="utf-8")
    readme = mod / "README.rst"
    readme.write_text("Demo\n", encoding="utf-8")
    data_json = mod / "data.json"
    data_json.write_text("{}\n", encoding="utf-8")
    events_jsonl = mod / "events.jsonl"
    events_jsonl.write_text("{}\n", encoding="utf-8")

    assert [v["rule_id"] for v in hygiene.scan_hygiene_file(tmp_path, "demo", log_file)] == ["CODE-HYG-001"]
    assert [v["rule_id"] for v in hygiene.scan_hygiene_file(tmp_path, "demo", rst_file)] == ["CODE-HYG-001"]
    assert hygiene.scan_hygiene_file(tmp_path, "demo", readme) == []
    assert hygiene.scan_hygiene_file(tmp_path, "demo", data_json) == []
    assert hygiene.scan_hygiene_file(tmp_path, "demo", events_jsonl) == []

    # Wire minimal plugin config for post_edit_lint VerifyFast dispatch
    import shutil

    (tmp_path / "harness" / "plugins").mkdir(parents=True)
    (tmp_path / "harness" / "config.yaml").write_text(
        "enabled_plugins: ['odoo-stack']\n", encoding="utf-8"
    )
    shutil.copytree(
        REPO_ROOT / "harness" / "plugins" / "odoo-stack",
        tmp_path / "harness" / "plugins" / "odoo-stack",
    )
    res_log = evaluate_post_tool(
        {"toolCall": {"name": "write_file", "args": {"Path": str(log_file)}}},
        repo_root=tmp_path,
    )
    assert "CODE-HYG-001" in res_log.get("overwriteResult", "")
    res_rst = evaluate_post_tool(
        {"toolCall": {"name": "write_file", "args": {"Path": str(rst_file)}}},
        repo_root=tmp_path,
    )
    assert "CODE-HYG-001" in res_rst.get("overwriteResult", "")
    res_readme = evaluate_post_tool(
        {"toolCall": {"name": "write_file", "args": {"Path": str(readme)}}},
        repo_root=tmp_path,
    )
    assert "CODE-HYG-001" not in res_readme.get("overwriteResult", "")
