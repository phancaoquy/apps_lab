"""Regression tests for Gói 2: BA-OQ-001 gate & 29 curated portable skills."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from harness.checks.ba_diagram_gate import check_ba_gate, check_open_questions
from harness.cli import build_parser
from harness.config import load_harness_config
from harness.core.skill_governance import (
    FENCE_BLOCK_RE,
    GHOST_REF_RE as GHOST_SKILL_REFS_RE,
    MD_REL_LINK_RE,
    VENDOR_LOCK_RE,
    VN_DIACRITICS_RE,
)
from harness.standards.sync import SOURCE_TEMPLATES

REPO_ROOT = Path(__file__).resolve().parents[1]

CURATED_OFFICIAL_SKILLS = {
    # agentic-core (12)
    "agentic-state-output": "agentic-core",
    "blast-radius": "agentic-core",
    "design-principles": "agentic-core",
    "diagnosing-bugs": "agentic-core",
    "empirical-research": "agentic-core",
    "encode-invariant": "agentic-core",
    "find-skills": "agentic-core",
    "improve-harness": "agentic-core",
    "no-prose": "agentic-core",
    "project-goals": "agentic-core",
    "ste80-humanizer": "agentic-core",
    "writing-for-agents": "agentic-core",
    # ba-pipeline (5)
    "ba-activity-swimlane": "ba-pipeline",
    "ba-ask": "ba-pipeline",
    "ba-brd": "ba-pipeline",
    "ba-cr": "ba-pipeline",
    "ba-gap": "ba-pipeline",
    # dev-pipeline (6)
    "adversarial-review": "dev-pipeline",
    "code-review": "dev-pipeline",
    "codebase-design": "dev-pipeline",
    "domain-modeling": "dev-pipeline",
    "pr": "dev-pipeline",
    "tdd": "dev-pipeline",
    # odoo-stack (5)
    "odoo-auto-develop": "odoo-stack",
    "odoo-report-design": "odoo-stack",
    "odoo-security-review": "odoo-stack",
    "odoo-testing": "odoo-stack",
    "odoo-ui-design": "odoo-stack",
    # verifiers (1)
    "formal-spec-authoring": "verifiers",
}

SSOT_LAYER_ROOTS = {
    "agentic-core": REPO_ROOT / "harness" / "core" / "skills",
    "ba-pipeline": REPO_ROOT / "harness" / "plugins" / "ba-pipeline" / "skills",
    "dev-pipeline": REPO_ROOT / "harness" / "plugins" / "dev-pipeline" / "skills",
    "odoo-stack": REPO_ROOT / "harness" / "plugins" / "odoo-stack" / "skills",
    "verifiers": REPO_ROOT / "harness" / "plugins" / "verifiers" / "skills",
}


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

    gate_violations = check_ba_gate("demo_billing", repo_root=tmp_path)
    assert any(v.rule_id == "BA-OQ-001" for v in gate_violations)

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


def test_all_curated_skills_are_english_portable_and_strictly_partitioned() -> None:
    """Every skill across 2-Zone SSOT matches the curated 29-skill portable catalog."""
    actual_by_layer: dict[str, str] = {}
    for layer, layer_root in SSOT_LAYER_ROOTS.items():
        if layer_root.is_dir():
            for d in layer_root.iterdir():
                if d.is_dir():
                    actual_by_layer[d.name] = layer
    assert actual_by_layer == CURATED_OFFICIAL_SKILLS

    for skill_name, expected_layer in CURATED_OFFICIAL_SKILLS.items():
        skill_dir = SSOT_LAYER_ROOTS[expected_layer] / skill_name
        skill_md = skill_dir / "SKILL.md"
        assert skill_md.is_file(), f"Missing SKILL.md for {skill_name}"

        content = skill_md.read_text(encoding="utf-8")
        match = re.match(r"^---\r?\n(.*?)\r?\n---", content, re.DOTALL)
        assert match is not None, f"Missing YAML frontmatter in {skill_md}"

        frontmatter = yaml.safe_load(match.group(1))
        assert isinstance(frontmatter, dict), f"Invalid YAML frontmatter in {skill_md}"
        assert frontmatter.get("name") == skill_name
        desc = frontmatter.get("description")
        assert isinstance(desc, str) and desc.strip(), f"Empty description in {skill_md}"

        meta = frontmatter.get("metadata")
        assert isinstance(meta, dict), f"Missing metadata block in {skill_md}"
        assert meta.get("owner_layer") == expected_layer
        assert meta.get("portability") == "generic"
        assert meta.get("language") == "en"

        # SKILL-GOV-003: native English SKILL.md across all curated skills
        assert not VN_DIACRITICS_RE.search(content), f"Non-English prose in {skill_md}"

        # SKILL-GOV-004: zero vendor locks or broken external vault links
        for subfile in skill_dir.rglob("*"):
            if subfile.is_file() and subfile.suffix.lower() in {".md", ".py", ".mjs", ".sh", ".puml"}:
                text = subfile.read_text(encoding="utf-8", errors="replace")
                bad = VENDOR_LOCK_RE.findall(text)
                assert not bad, f"Vendor-locked/broken pattern {bad} in {subfile}"
                if skill_name.startswith("ba-"):
                    assert not VN_DIACRITICS_RE.search(text), f"Non-English text in BA file {subfile}"


ODOO_BANNED_FENCE_RE = re.compile(
    r"(states=|type\s*=\s*['\"]json['\"]|lazyTranslation|default_code\s*=|"
    r"load_lang\(|useService\(['\"](?:user|router)['\"]\)|#\s*sudo:)"
)


def test_skill_gov_005_no_ghost_refs_broken_links_vendor_files_or_odoo_hallucinations() -> None:
    """Enforce SKILL-GOV-005 link integrity, vendor cleanup, and zero Odoo API hallucinations."""
    for expected_layer, skills_root in SSOT_LAYER_ROOTS.items():
        assert list(skills_root.rglob("openai.yaml")) == []
        for md_file in sorted(skills_root.rglob("*.md")):
            raw = md_file.read_text(encoding="utf-8")
            ghosts = GHOST_SKILL_REFS_RE.findall(raw)
            assert not ghosts, f"Ghost/pruned reference {ghosts} in {md_file}"

            non_fenced = FENCE_BLOCK_RE.sub("", raw)
            for raw_target in MD_REL_LINK_RE.findall(non_fenced):
                target = raw_target.strip().split()[0]
                if target.startswith(("http://", "https://", "#", "mailto:")) or "<" in target or ">" in target:
                    continue
                rel_path = target.split("#", 1)[0]
                if not rel_path:
                    continue
                assert (md_file.parent / rel_path).resolve().exists(), (
                    f"Broken relative markdown link {raw_target!r} in {md_file}"
                )

            if expected_layer == "odoo-stack":
                for block in FENCE_BLOCK_RE.findall(raw):
                    bad_api = ODOO_BANNED_FENCE_RE.findall(block)
                    assert not bad_api, f"Banned/hallucinated Odoo pattern {bad_api} in {md_file}"


def test_standards_sync_and_search_scope_wired() -> None:
    """Verify standards sync includes Views/Reports/i18n and search CLI exposes scope=standards."""
    keys = {entry[0] for entry in SOURCE_TEMPLATES}
    assert {"backend_views", "backend_reports", "backend_translations"} <= keys

    parser = build_parser()
    for action in parser._actions:
        choices = getattr(action, "choices", None)
        if isinstance(choices, dict) and "search" in choices:
            search_parser = choices["search"]
            scope_act = next(a for a in search_parser._actions if a.dest == "scope")
            assert "standards" in list(scope_act.choices)
            return
    raise AssertionError("search subcommand missing from CLI parser")


def test_ste80_humanizer_guide_only_and_no_p1_overhead() -> None:
    """Verify ste80-humanizer is guide-only with check-ste retired."""
    cfg = load_harness_config(REPO_ROOT)
    assert "english_ste100" not in cfg

    skill_md = REPO_ROOT / ".agents" / "skills" / "ste80-humanizer" / "SKILL.md"
    assert skill_md.is_file()
    assert len(skill_md.read_text(encoding="utf-8").splitlines()) <= 120

    parser = build_parser()
    sub_choices = next(
        a.choices
        for a in parser._actions
        if isinstance(getattr(a, "choices", None), dict)
    )
    assert "check-ste" not in sub_choices
    allowed = cfg["hitl"]["agent_allowed_commands"]
    assert all(
        "check-ste" not in (item.get("allow_subcommand") or []) for item in allowed
    )


def test_new_core_skills_stack_agnostic_and_evidence_ladder_ssot() -> None:
    """Ensure new core skills stay stack-agnostic and reuse evidence ladder."""
    core_root = SSOT_LAYER_ROOTS["agentic-core"]
    odoo_word_re = re.compile(r"(?i)\bodoo\b(?!-harness)")

    for skill_name in ("design-principles", "empirical-research", "project-goals"):
        skill_md = core_root / skill_name / "SKILL.md"
        assert skill_md.is_file(), f"Missing {skill_md}"
        text = skill_md.read_text(encoding="utf-8")
        assert len(text.splitlines()) <= 100, f"{skill_name} exceeds 100 lines"
        assert "02_modules/" not in text, f"{skill_name} leaks 02_modules/"
        assert not odoo_word_re.search(text), (
            f"{skill_name} leaks stack-specific Odoo term"
        )

    blast_md = (core_root / "blast-radius" / "SKILL.md").read_text(encoding="utf-8")
    assert len(blast_md.splitlines()) <= 100, "blast-radius exceeds 100 lines"
    assert "empirical-research" in blast_md
    assert "### How sure are you" not in blast_md


def test_stage_skills_and_requirements_stay_synced() -> None:
    """Verify stage skills, §3.5 requirements, and AGENTS.md match core catalog."""
    contracts_path = REPO_ROOT / "harness" / "aadr_pipeline_contracts.yaml"
    contracts = yaml.safe_load(contracts_path.read_text(encoding="utf-8"))
    valid_states = set(contracts["states"])
    stage_skills = contracts["active_stage_skills"]
    assert isinstance(stage_skills, dict) and stage_skills

    used_skills: set[str] = set()
    for stage_name, skills in stage_skills.items():
        assert stage_name in valid_states, f"Unknown stage key {stage_name!r}"
        assert isinstance(skills, list), f"{stage_name} skills must be a list"
        assert "agentic-state-output" in skills, (
            f"{stage_name} missing agentic-state-output"
        )
        for skill in skills:
            assert CURATED_OFFICIAL_SKILLS.get(skill) == "agentic-core", (
                f"{stage_name} references non-core/unknown skill {skill!r}"
            )
            used_skills.add(skill)
    assert {
        "design-principles",
        "project-goals",
        "empirical-research",
        "blast-radius",
    } <= used_skills

    req_text = (
        REPO_ROOT / "docs" / "01_requirements" / "agentic-harness-requirements.md"
    ).read_text(encoding="utf-8")
    section_match = re.search(r"### 3\.5\b.*?(?=\n---\n|\n## )", req_text, re.DOTALL)
    assert section_match is not None, "Missing §3.5 in agentic-harness-requirements.md"
    section_35 = section_match.group(0)
    core_skills = sorted(
        name
        for name, layer in CURATED_OFFICIAL_SKILLS.items()
        if layer == "agentic-core"
    )
    assert len(core_skills) == 12
    for skill in core_skills:
        assert skill in section_35, f"§3.5 missing core skill {skill!r}"

    agents_text = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for skill in ("design-principles", "project-goals", "empirical-research"):
        assert skill in agents_text, f"AGENTS.md missing {skill!r}"
