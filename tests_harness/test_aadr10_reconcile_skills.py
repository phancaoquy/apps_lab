"""AADR-10:AC-17 tests for 3-source self-reconciled Odoo skill pipeline."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "harness" / "plugins" / "odoo-stack" / "scripts" / "reconcile_skills.py"


def _load_reconcile() -> Any:
    spec = importlib.util.spec_from_file_location("_aadr10_reconcile_skills_mod", SCRIPT_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_reconcile_skills_deterministic_and_zero_drift() -> None:
    """AC-17: Two consecutive runs on odoo-stack/skills pass with identical canonical output."""
    assert not (REPO_ROOT / "harness" / "plugins" / "odoo-stack" / "scripts" / "extract_odoo_facts.py").exists()
    mod = _load_reconcile()
    rc1 = mod.main(["--repo-root", str(REPO_ROOT), "--json"])
    assert rc1 == 0
    rep1 = mod.reconcile_skills(REPO_ROOT)
    rep2 = mod.reconcile_skills(REPO_ROOT)
    assert rep1["status"] == "PASS"
    assert rep1["issues"] == []
    assert rep1 == rep2
    assert rep1["report_sha256"] == rep2["report_sha256"]
    assert set(rep1["source_identities"]) == {
        "series", "profile_sha256", "core_index_sha256", "odoo_source_revision"
    }


def test_reconcile_skills_requires_all_sources_in_ci_mode(tmp_path: Path) -> None:
    """The strict CI mode fails closed when the Odoo checkout or inventories are absent."""
    mod = _load_reconcile()
    root = tmp_path / "repo"
    (root / "harness" / "standards" / "versions" / "19.0").mkdir(parents=True)
    (root / "harness" / "standards" / "versions" / "19.0" / "profile.yaml").write_text("{}\n", encoding="utf-8")
    (root / "harness" / "data").mkdir(parents=True)
    with (root / "harness" / "data" / "odoo_19.0_core_index.json.gz").open("wb") as handle:
        import gzip

        handle.write(gzip.compress(b'{"base": {"models": ["res.users"]}}'))

    report = mod.reconcile_skills(root, series="19.0", require_sources=True)
    assert report["status"] == "FAIL"
    assert "source checkout is missing" in report["issues"][0]["message"]


def test_reconcile_skills_strict_report_binds_input_identities(tmp_path: Path) -> None:
    """Strict reports bind hashes for the profile/index and the checked Odoo Git revision."""
    mod = _load_reconcile()
    for rel in (
        "harness/standards/versions/19.0/profile.yaml",
        "harness/data/odoo_19.0_core_index.json.gz",
    ):
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / rel, target)
    checkout = tmp_path / "01_base" / "community"
    release = checkout / "odoo" / "release.py"
    release.parent.mkdir(parents=True)
    release.write_text("version_info = (19, 0, 0, 'final', 0)\n", encoding="utf-8")
    subprocess.run(["git", "init"], cwd=checkout, check=True, capture_output=True)
    subprocess.run(["git", "add", "odoo/release.py"], cwd=checkout, check=True, capture_output=True)
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "fixture"],
        cwd=checkout, check=True, capture_output=True,
    )
    report = mod.reconcile_skills(tmp_path, series="19.0", require_sources=True)
    assert report["status"] == "PASS", report["issues"]
    assert report["source_identities"]["profile_sha256"] != "missing"
    assert report["source_identities"]["core_index_sha256"] != "missing"
    assert report["source_identities"]["odoo_source_revision"] != "missing"
    assert mod.reconcile_skills(tmp_path, series="19.0", require_sources=True) == report
    release.write_text("version_info = (18, 0, 0, 'final', 0)\n", encoding="utf-8")
    wrong_series = mod.reconcile_skills(tmp_path, series="19.0", require_sources=True)
    assert wrong_series["status"] == "FAIL"
    assert "does not match requested series" in wrong_series["issues"][0]["message"]


def test_reconcile_skills_fails_on_hallucinated_api_fence_or_dead_link(tmp_path: Path) -> None:
    """AC-17 & SKILL-GOV-005: Synthetic hallucinated API fence or dead link fails exit 1."""
    mod = _load_reconcile()
    skills_copy = tmp_path / "skills"
    shutil.copytree(REPO_ROOT / "harness" / "plugins" / "odoo-stack" / "skills", skills_copy)

    # Case 1: Hallucinated Python API / deprecated profile.yaml method inside fenced block.
    target_md = skills_copy / "odoo-auto-develop" / "SKILL.md"
    target_md.write_text(
        target_md.read_text(encoding="utf-8")
        + "\n```python\nfrom odoo.magic_nonexistent import ghost\nres = self.env['res.nonexistent.model'].name_get()\n```\n",
        encoding="utf-8",
    )
    assert mod.main(["--repo-root", str(REPO_ROOT), "--skills-dir", str(skills_copy)]) == 1
    rep = mod.reconcile_skills(REPO_ROOT, skills_dir=skills_copy)
    assert rep["status"] == "FAIL"
    assert any(i["rule_id"] == "SKILL-GOV-005" for i in rep["issues"])

    # Case 2: Dead relative markdown link also fails SKILL-GOV-005.
    skills_copy2 = tmp_path / "skills2"
    shutil.copytree(REPO_ROOT / "harness" / "plugins" / "odoo-stack" / "skills", skills_copy2)
    target_md2 = skills_copy2 / "odoo-testing" / "SKILL.md"
    target_md2.write_text(
        target_md2.read_text(encoding="utf-8") + "\nSee [missing](references/does-not-exist.md).\n",
        encoding="utf-8",
    )
    rep2 = mod.reconcile_skills(REPO_ROOT, skills_dir=skills_copy2)
    assert rep2["status"] == "FAIL"
    assert any(i["rule_id"] == "SKILL-GOV-005" for i in rep2["issues"])
    assert not any(m.startswith("odoo") or "odoo_stack" in m for m in sys.modules)
