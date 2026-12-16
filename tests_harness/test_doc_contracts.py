"""Doc-contract tests preventing drift across AGENTS.md, docs/, skills, and CI."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from harness.cli import build_parser
from harness.installer import expand_install_manifest

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI_CMD_RE = re.compile(r"\bodoo-harness\s+([a-z][a-z0-9-]*)")
MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)#:\s]+)\)")


def _subcommand_names() -> set[str]:
    parser = build_parser()
    for action in parser._actions:
        choices = getattr(action, "choices", None)
        if isinstance(choices, dict):
            return set(choices.keys())
    return set()


def test_documented_cli_commands_exist_in_parser() -> None:
    """Every `odoo-harness <cmd>` cited in AGENTS.md/docs/skills must exist in CLI."""
    valid_cmds = _subcommand_names()
    doc_paths = [
        REPO_ROOT / "AGENTS.md",
        REPO_ROOT / "docs" / "README.md",
        REPO_ROOT / "docs" / "WORKFLOW.md",
        REPO_ROOT / "docs" / "patterns" / "encoding-invariants.md",
        REPO_ROOT / "harness" / "plugins" / "odoo-stack" / "skills" / "odoo-auto-develop" / "SKILL.md",
        REPO_ROOT / "harness" / "core" / "skills" / "encode-invariant" / "SKILL.md",
        REPO_ROOT / "harness" / "core" / "skills" / "improve-harness" / "SKILL.md",
    ]
    for path in doc_paths:
        assert path.is_file(), f"Missing doc: {path}"
        text = path.read_text(encoding="utf-8")
        found = set(CLI_CMD_RE.findall(text))
        unknown = found - valid_cmds
        assert not unknown, f"{path.name} references unknown CLI commands: {unknown}"


def test_docs_readme_links_and_authority_contracts() -> None:
    """Verify markdown links in docs/README.md resolve and authority rules exist."""
    readme = REPO_ROOT / "docs" / "README.md"
    readme_text = readme.read_text(encoding="utf-8")
    for raw_target in MD_LINK_RE.findall(readme_text):
        resolved = (readme.parent / raw_target).resolve()
        assert resolved.exists(), f"Broken link in docs/README.md: {raw_target}"

    agents = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
    workflow = (REPO_ROOT / "docs" / "WORKFLOW.md").read_text(encoding="utf-8")
    assert "<!-- HARNESS:BEGIN -->" in agents
    assert "<!-- HARNESS:END -->" in agents
    assert "01_base/community/" in agents
    assert "01_base/enterprise/" in agents
    assert "Inspection does not authorize edits" in agents
    assert "configurable defaults are not authority" in agents
    assert "Four Enforcement Levels" in workflow

    ci_stage1 = (REPO_ROOT / ".github" / "workflows" / "ci-stage1.yml").read_text(
        encoding="utf-8"
    )
    assert "uv run odoo-harness premerge" in ci_stage1


def test_install_manifest_and_meta_skills_contracts() -> None:
    """Every entry in harness-install-files.txt must exclude consumer trees."""
    entries = expand_install_manifest(REPO_ROOT)
    assert "AGENTS.md" in entries
    assert "harness/installer.py" in entries
    assert "harness/core/skills/encode-invariant/SKILL.md" in entries
    assert not any(p.startswith(".agents/skills/") for p in entries)
    assert "scripts/install-harness.ps1" in entries
    assert "scripts/install-harness.sh" in entries
    assert "docs/patterns/encoding-invariants.md" in entries
    assert "docs/02_specs/templates/flow.mmd" in entries
    assert not any(
        p.startswith(("01_base/", "02_modules/", "docs/06_project/")) for p in entries
    )

    for skill in ("encode-invariant", "improve-harness"):
        skill_md = REPO_ROOT / "harness" / "core" / "skills" / skill / "SKILL.md"
        assert skill_md.is_file()
        match = re.match(
            r"^---\r?\n(.*?)\r?\n---",
            skill_md.read_text(encoding="utf-8"),
            re.DOTALL,
        )
        assert match is not None
        fm = yaml.safe_load(match.group(1))
        assert fm.get("name") == skill
        assert isinstance(fm.get("description"), str) and fm["description"].strip()


def test_unified_docs_input_to_output_layout_and_fallbacks(tmp_path: Path) -> None:
    """Verify docs/ 00..06 Input->Output pipeline layout and legacy path fallbacks."""
    from harness.config import (
        get_adr_dir,
        get_plans_dir,
        get_project_state_dir,
        get_specs_dir,
        get_workflows_dir,
    )

    assert (REPO_ROOT / "docs" / "00_raw_inputs").is_dir()
    assert (REPO_ROOT / "docs" / "01_requirements").is_dir()
    assert (REPO_ROOT / "docs" / "02_specs" / "templates").is_dir()
    assert (REPO_ROOT / "docs" / "03_adr").is_dir()
    assert (REPO_ROOT / "docs" / "04_plans" / "active").is_dir()
    assert (REPO_ROOT / "docs" / "05_workflows").is_dir()
    assert (REPO_ROOT / "docs" / "06_project" / "features.json").is_file()
    assert not (REPO_ROOT / "specs").exists()
    assert not (REPO_ROOT / "project").exists()

    # Empty workspace resolves to canonical docs/02_specs..docs/06_project defaults
    empty = tmp_path / "canonical"
    empty.mkdir()
    assert get_specs_dir(empty) == (empty / "docs" / "02_specs").resolve()
    assert get_adr_dir(empty) == (empty / "docs" / "03_adr").resolve()
    assert get_plans_dir(empty) == (empty / "docs" / "04_plans").resolve()
    assert get_workflows_dir(empty) == (empty / "docs" / "05_workflows").resolve()
    assert get_project_state_dir(empty) == (empty / "docs" / "06_project").resolve()

    # Legacy repos (specs/, project/, docs/adr/) resolve when canonical dirs are absent
    legacy = tmp_path / "legacy"
    for rel in ("specs", "project", "docs/adr", "docs/plans", "docs/04_workflows"):
        (legacy / rel).mkdir(parents=True)
    assert get_specs_dir(legacy) == (legacy / "specs").resolve()
    assert get_adr_dir(legacy) == (legacy / "docs" / "adr").resolve()
    assert get_plans_dir(legacy) == (legacy / "docs" / "plans").resolve()
    assert get_workflows_dir(legacy) == (legacy / "docs" / "04_workflows").resolve()
    assert get_project_state_dir(legacy) == (legacy / "project").resolve()
