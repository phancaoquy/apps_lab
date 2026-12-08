"""Regression tests for Gói 2: BA-OQ-001 gate & 15 integrated skills."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from harness.checks.ba_diagram_gate import check_ba_gate, check_open_questions

REPO_ROOT = Path(__file__).resolve().parents[1]

NEW_SKILLS = [
    "ba-brd",
    "ba-gap",
    "ba-cr",
    "ba-ask",
    "ba-activity-swimlane",
    "blast-radius",
    "create-verification-skill",
    "create-formal-verification-skill",
    "no-prose",
    "statechart",
    "cli-for-agents",
    "thermo-nuclear-review",
    "thermo-nuclear-code-quality-review",
    "principle-the-algorithm",
    "dyl-review",
]


def test_ba_oq_001_catches_unresolved_questions_and_tbd_and_passes_when_resolved(
    tmp_path: Path,
) -> None:
    """BA-OQ-001 flags [OQ] / TBD in specs & requirements, and passes once resolved."""
    specs_dir = tmp_path / "specs"
    req_dir = tmp_path / "docs" / "01_requirements"
    specs_dir.mkdir(parents=True)
    req_dir.mkdir(parents=True)

    spec_file = specs_dir / "demo_billing.md"
    req_file = req_dir / "demo_billing_brd.md"

    spec_file.write_text(
        "# Demo Billing\n\n"
        "## Acceptance Criteria\n"
        "- [ ] AC-01: TBD tax rounding behavior.\n\n"
        "## Open Questions\n"
        "- [ ] [OQ-01]: Confirm rounding mode with Finance.\n",
        encoding="utf-8",
    )
    req_file.write_text(
        "# BRD Demo Billing\n\n[OQ-02] Approval SLA is OPEN.\n",
        encoding="utf-8",
    )

    violations = check_open_questions("demo_billing", tmp_path)
    assert len(violations) == 3
    assert all(v.rule_id == "BA-OQ-001" for v in violations)
    assert any(v.path == "specs/demo_billing.md" and v.line == 4 for v in violations)
    assert any(v.path == "specs/demo_billing.md" and v.line == 7 for v in violations)
    assert any(
        v.path == "docs/01_requirements/demo_billing_brd.md" and v.line == 3
        for v in violations
    )

    # Also verify check_ba_gate integrates BA-OQ-001 when invoked
    gate_violations = check_ba_gate("demo_billing", repo_root=tmp_path)
    assert any(v.rule_id == "BA-OQ-001" for v in gate_violations)

    # Resolve all open questions & TBDs -> 0 violations
    spec_file.write_text(
        "# Demo Billing\n\n"
        "## Acceptance Criteria\n"
        "- [x] AC-01: Round half-up to currency precision.\n\n"
        "## Open Questions\n"
        "- [x] [OQ-01]: Confirmed half-up rounding with Finance.\n",
        encoding="utf-8",
    )
    req_file.write_text(
        "# BRD Demo Billing\n\n[OQ-02] Approval SLA is 24h (CLOSED).\n",
        encoding="utf-8",
    )

    assert check_open_questions("demo_billing", tmp_path) == []


def test_all_new_skills_have_valid_frontmatter_and_no_cursor_plugin_hard_deps() -> None:
    """Every newly installed skill in .agents/skills has valid YAML frontmatter."""
    skills_root = REPO_ROOT / ".agents" / "skills"
    for skill_name in NEW_SKILLS:
        skill_md = skills_root / skill_name / "SKILL.md"
        assert skill_md.is_file(), f"Missing SKILL.md for {skill_name}"

        content = skill_md.read_text(encoding="utf-8")
        match = re.match(r"^---\r?\n(.*?)\r?\n---", content, re.DOTALL)
        assert match is not None, f"Missing YAML frontmatter in {skill_md}"

        frontmatter = yaml.safe_load(match.group(1))
        assert isinstance(frontmatter, dict), (
            f"Invalid YAML frontmatter dict in {skill_md}"
        )
        assert frontmatter.get("name") == skill_name, (
            f"Skill name mismatch in {skill_md}: "
            f"{frontmatter.get('name')} != {skill_name}"
        )
        desc = frontmatter.get("description")
        assert isinstance(desc, str) and desc.strip(), (
            f"Empty description in {skill_md}"
        )

    dyl_content = (skills_root / "dyl-review" / "SKILL.md").read_text(encoding="utf-8")
    assert ".cursor/rules/" not in dyl_content
    assert "/add-plugin" not in dyl_content
    assert "dyl-mode" not in dyl_content
