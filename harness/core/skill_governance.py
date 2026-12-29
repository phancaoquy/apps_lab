"""Static skill governance validator (SKILL-GOV-002..006) for Core SSOT, plugins, and staging."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from harness.core.plugin_loader import load_enabled_plugins
from harness.core.skill_sync import collect_active_skills

VN_DIACRITICS_RE = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡ"
    r"ùúụủũưừứựửữỳýỵỷỹđÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴÈÉẸẺẼÊỀẾỆỂỄÌÍỊỈĨ"
    r"ÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠÙÚỤỦŨƯỪỨỰỬỮỲÝỴỶỸĐ]"
)
VENDOR_LOCK_RE = re.compile(
    r"(\.claude/|CLAUDE\.md|CLAUDE_|poteto-mode|\.\./\.\./rules/|brain/principles|"
    r"TaskOutput|AskUserQuestion|\b(?:claude|codex|cursor|anthropic|setup-matt-pocock-skills)\b)",
    re.IGNORECASE,
)
GHOST_REF_RE = re.compile(
    r"(odoo-17\.0|odoo-18\.0|odoo-19\.0|odoo-20\.0|odoo-migration|odoo-grill-me|"
    r"odoo-website|odoo-report-migration|thermo-nuclear-review|dyl-review|\bgrilling\b|"
    r"create-verification-skill|create-formal-verification-skill|"
    r"maintain-verification-skill|maintain-formal-verification-skill|"
    r"`(?:how|why|arena|unslop)`|"
    r"\$ODOO_SOURCE|\$ODOO_TOOL_README|\$ODOO_BASE_COMMAND|\bstatechart\b)"
)
MD_REL_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
FENCE_BLOCK_RE = re.compile(r"```.*?```", re.DOTALL)


def _issue(rule_id: str, path: Path, message: str) -> dict[str, str]:
    return {"rule_id": rule_id, "path": path.as_posix(), "message": message}


def _check_markdown_links(md_file: Path, raw_text: str) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    non_fenced = FENCE_BLOCK_RE.sub("", raw_text)
    for raw_target in MD_REL_LINK_RE.findall(non_fenced):
        target = raw_target.strip().split()[0]
        if target.startswith(("http://", "https://", "#", "mailto:")) or "<" in target or ">" in target:
            continue
        rel_path = target.split("#", 1)[0]
        if rel_path and not (md_file.parent / rel_path).resolve().exists():
            issues.append(_issue("SKILL-GOV-005", md_file, f"Broken relative link: {raw_target!r}"))
    return issues


def _check_frontmatter(skill_dir: Path, skill_md: Path, expected_layer: str | None) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    content = skill_md.read_text(encoding="utf-8", errors="replace")
    match = re.match(r"^---\r?\n(.*?)\r?\n---", content, re.DOTALL)
    if match is None:
        return [_issue("SKILL-GOV-004", skill_md, "Missing YAML frontmatter")]

    fm = yaml.safe_load(match.group(1)) or {}
    meta = fm.get("metadata") if isinstance(fm, dict) else None
    if not isinstance(fm, dict) or fm.get("name") != skill_dir.name or not str(fm.get("description") or "").strip():
        issues.append(_issue("SKILL-GOV-004", skill_md, "Invalid or empty name/description frontmatter"))
    if not isinstance(meta, dict) or meta.get("portability") != "generic" or meta.get("language") != "en":
        issues.append(_issue("SKILL-GOV-004", skill_md, "metadata must set portability=generic and language=en"))
    if expected_layer and isinstance(meta, dict) and meta.get("owner_layer") != expected_layer:
        issues.append(_issue("SKILL-GOV-002", skill_md, f"owner_layer={meta.get('owner_layer')!r} != {expected_layer!r}"))
    return issues


def validate_skill_dir(skill_dir: Path, *, expected_layer: str | None = None) -> list[dict[str, str]]:
    """Validate one skill directory against SKILL-GOV-002..005."""
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return [_issue("SKILL-GOV-004", skill_dir, "Missing SKILL.md")]

    issues: list[dict[str, str]] = []
    if list(skill_dir.rglob("openai.yaml")):
        issues.append(_issue("SKILL-GOV-004", skill_dir, "Forbidden openai.yaml artifact found"))
    issues.extend(_check_frontmatter(skill_dir, skill_md, expected_layer))

    for sub in sorted(skill_dir.rglob("*")):
        if not sub.is_file() or sub.suffix.lower() not in {".md", ".py", ".mjs", ".sh", ".puml"}:
            continue
        text = sub.read_text(encoding="utf-8", errors="replace")
        if VN_DIACRITICS_RE.search(text):
            issues.append(_issue("SKILL-GOV-003", sub, "Non-English prose detected"))
        if bad := VENDOR_LOCK_RE.findall(text):
            issues.append(_issue("SKILL-GOV-004", sub, f"Vendor-locked token(s): {bad}"))
        if sub.suffix.lower() == ".md":
            if ghosts := GHOST_REF_RE.findall(text):
                issues.append(_issue("SKILL-GOV-005", sub, f"Ghost/retired skill ref(s): {ghosts}"))
            issues.extend(_check_markdown_links(sub, text))
    return issues


def validate_staging_candidate(candidate_dir: Path) -> list[dict[str, str]]:
    """Reject unported raw staging skills prior to 3-Filter promotion (AC-06 / SKILL-GOV-006)."""
    return validate_skill_dir(candidate_dir)


def audit_ssot_and_projection(repo_root: Path) -> list[dict[str, str]]:
    """Verify 2-Zone SSOT partition and exact .agents/skills/ projection parity."""
    root = repo_root.resolve()
    issues: list[dict[str, str]] = []
    core_root = root / "harness" / "core" / "skills"
    if core_root.is_dir():
        for d in sorted(core_root.iterdir()):
            if d.is_dir():
                issues.extend(validate_skill_dir(d, expected_layer="agentic-core"))

    plugins = load_enabled_plugins(root)
    for p in plugins:
        for rel in p.manifest.get("skills", []):
            issues.extend(validate_skill_dir((p.plugin_dir / str(rel)).resolve().parent, expected_layer=p.plugin_id))

    expected_active = set(collect_active_skills(root, plugins).keys())
    proj_root = root / ".agents" / "skills"
    actual_proj = {d.name for d in proj_root.iterdir() if d.is_dir()} if proj_root.is_dir() else set()
    if actual_proj != expected_active:
        issues.append(
            _issue(
                "SKILL-GOV-002",
                proj_root,
                f"Projected skills drift: extra={sorted(actual_proj - expected_active)} missing={sorted(expected_active - actual_proj)}",
            )
        )
    return issues
