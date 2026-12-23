"""Deterministic spec schema and AC-xx test traceability verification."""

from __future__ import annotations

import re
from pathlib import Path

from harness.checks.check_types import Violation
from harness.config import get_specs_dir

REQUIRED_SPEC_HEADINGS = (
    "## Problem Statement",
    "## Module Scope",
    "## Security & Multi-Company",
    "## Acceptance Criteria",
)
AC_DEF_RE = re.compile(r"\b(AC-\d+)\b")


def _rel_posix(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def check_spec_for_addon(
    module_name: str,
    addon_dir: Path | None,
    *,
    repo_root: Path,
) -> list[Violation]:
    """Validate the canonical unit spec, with flat-spec compatibility."""
    root = repo_root.resolve()
    specs_root = get_specs_dir(root)
    canonical = specs_root / module_name / f"{module_name}.md"
    spec_path = canonical if canonical.is_file() else specs_root / f"{module_name}.md"
    spec_rel = _rel_posix(spec_path, root)

    if not spec_path.is_file():
        return [
            Violation(
                rule_id="SPEC-SCHEMA-001",
                severity="ERROR",
                path=spec_rel,
                line=1,
                message=f"Spec file not found: {spec_rel}",
            )
        ]

    content = spec_path.read_text(encoding="utf-8", errors="replace")
    lines = content.splitlines()
    violations: list[Violation] = []

    present_headings = {line.strip() for line in lines if line.strip().startswith("## ")}
    for heading in REQUIRED_SPEC_HEADINGS:
        if heading not in present_headings:
            violations.append(
                Violation(
                    rule_id="SPEC-SCHEMA-001",
                    severity="ERROR",
                    path=spec_rel,
                    line=1,
                    message=f"Spec is missing required section heading {heading!r}.",
                )
            )

    ac_section_lines: list[tuple[int, str]] = []
    in_ac_section = False
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("## "):
            in_ac_section = stripped == "## Acceptance Criteria"
            continue
        if in_ac_section:
            ac_section_lines.append((idx, line))

    defined_acs: dict[str, int] = {}
    for lineno, line in ac_section_lines:
        for match in AC_DEF_RE.finditer(line):
            ac_id = match.group(1)
            if ac_id not in defined_acs:
                defined_acs[ac_id] = lineno

    if not defined_acs:
        violations.append(
            Violation(
                rule_id="SPEC-SCHEMA-002",
                severity="ERROR",
                path=spec_rel,
                line=1,
                message=(
                    "Spec '## Acceptance Criteria' must define at least one numbered "
                    "criterion (e.g., '- [ ] **AC-01**: ...')."
                ),
            )
        )
        return violations

    if addon_dir is None or not addon_dir.is_dir():
        violations.append(
            Violation(
                rule_id="SPEC-TRACE-001",
                severity="ERROR",
                path=spec_rel,
                line=1,
                message=(
                    f"Module directory for {module_name!r} not found; cannot verify "
                    "AC-xx test traceability."
                ),
            )
        )
        return violations

    test_files = sorted((addon_dir / "tests").glob("test_*.py")) if (addon_dir / "tests").is_dir() else []
    tested_acs: set[str] = set()
    for test_file in test_files:
        text = test_file.read_text(encoding="utf-8", errors="replace")
        tested_acs.update(AC_DEF_RE.findall(text))

    for ac_id, lineno in defined_acs.items():
        if ac_id not in tested_acs:
            violations.append(
                Violation(
                    rule_id="SPEC-TRACE-001",
                    severity="ERROR",
                    path=spec_rel,
                    line=lineno,
                    message=(
                        f"Acceptance criterion {ac_id} is not referenced in any "
                        f"{_rel_posix(addon_dir / 'tests', root)}/test_*.py file."
                    ),
                )
            )

    return violations
