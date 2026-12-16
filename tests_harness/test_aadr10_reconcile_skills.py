"""AADR-10:AC-17 tests for 3-source self-reconciled Odoo skill pipeline."""

from __future__ import annotations

import importlib.util
import shutil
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
