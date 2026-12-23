"""Deterministic Acceptance Criteria (AC) quality and testability linter."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from harness.checks.check_types import Violation
from harness.config import get_specs_dir

DEFAULT_AC_QUALITY: dict[str, Any] = {
    "require_structured_format": True,
    "require_actor": True,
    "banned_terms": [
        "TBD", "TODO", "etc", "etc.", "v.v.", "appropriate", "properly",
        "fast", "user-friendly", "nhanh", "dễ dùng", "phù hợp", "tối ưu", "hợp lý",
    ],
    "require_state_transition_coverage": True,
    "require_negative_security_ac": True,
}

AC_ITEM_RE = re.compile(r"\b(AC-\d+)\b")
EN_GIVEN_RE = re.compile(r"(?<!\w)given(?!\w)", re.IGNORECASE)
EN_WHEN_RE = re.compile(r"(?<!\w)when(?!\w)", re.IGNORECASE)
EN_THEN_RE = re.compile(r"(?<!\w)then(?!\w)", re.IGNORECASE)
VI_GIVEN_RE = re.compile(r"(?<!\w)(?:cho|điều kiện)(?!\w)", re.IGNORECASE | re.UNICODE)
VI_WHEN_RE = re.compile(r"(?<!\w)(?:khi|hành động)(?!\w)", re.IGNORECASE | re.UNICODE)
VI_THEN_RE = re.compile(r"(?<!\w)(?:thì|kết quả)(?!\w)", re.IGNORECASE | re.UNICODE)

ACTOR_RE = re.compile(
    r"(?<!\w)(?:"
    r"user|manager|admin|administrator|system|portal|public|group|role|"
    r"accountant|sales|salesperson|approver|reviewer|owner|cron|api|webhook|"
    r"employee|staff|customer|vendor|operator|"
    r"người dùng|quản lý|nhân viên|quản trị|hệ thống|khách hàng|kế toán|nhà cung cấp"
    r")(?!\w)",
    re.IGNORECASE | re.UNICODE,
)
SECURITY_HINT_RE = re.compile(
    r"(?<!\w)(?:group|user|manager|rule|ir\.rule|acl|company_id|quyền)(?!\w)",
    re.IGNORECASE | re.UNICODE,
)
NEGATIVE_SECURITY_RE = re.compile(
    r"(?<!\w)(?:"
    r"accesserror|denied|forbid|forbidden|unauthorized|cannot|reject|rejected|"
    r"blocked|not allowed|must fail|raise|"
    r"không có quyền|từ chối|chặn|cô lập|isolated"
    r")(?!\w)",
    re.IGNORECASE | re.UNICODE,
)
STATE_TRANSITION_RE = re.compile(
    r"^\s*([A-Za-z0-9_]+|\[\*\])\s*-->\s*([A-Za-z0-9_]+|\[\*\])"
)


@dataclass
class AcLintReport:
    """Structured result of deterministic AC quality linting."""

    module: str
    spec_path: str
    clarity: str
    ac_count: int
    violations: list[Violation]

    def to_dict(self) -> dict[str, Any]:
        """Serialize AC lint report to dictionary."""
        return {
            "module": self.module,
            "spec_path": self.spec_path,
            "clarity": self.clarity,
            "ac_count": self.ac_count,
            "passed": self.clarity == "CLEAR",
            "violations": [asdict(v) for v in self.violations],
        }


def _extract_sections(content: str) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    ac_lines: list[tuple[int, str]] = []
    sec_lines: list[tuple[int, str]] = []
    section = ""
    for lineno, line in enumerate(content.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("## "):
            section = stripped
            continue
        if section == "## Acceptance Criteria":
            ac_lines.append((lineno, line))
        elif section == "## Security & Multi-Company":
            sec_lines.append((lineno, line))
    return ac_lines, sec_lines


def _parse_ac_blocks(ac_lines: list[tuple[int, str]]) -> list[tuple[str, int, str]]:
    blocks: list[tuple[str, int, str]] = []
    cur_id: str | None = None
    cur_line = 0
    cur_parts: list[str] = []

    for lineno, line in ac_lines:
        m = AC_ITEM_RE.search(line)
        if m:
            if cur_id is not None:
                blocks.append((cur_id, cur_line, "\n".join(cur_parts)))
            cur_id = m.group(1)
            cur_line = lineno
            cur_parts = [line]
        elif cur_id is not None and line.strip():
            cur_parts.append(line)

    if cur_id is not None:
        blocks.append((cur_id, cur_line, "\n".join(cur_parts)))
    return blocks


def _has_structured_gwt(text: str) -> bool:
    en_ok = bool(EN_GIVEN_RE.search(text) and EN_WHEN_RE.search(text) and EN_THEN_RE.search(text))
    vi_ok = bool(VI_GIVEN_RE.search(text) and VI_WHEN_RE.search(text) and VI_THEN_RE.search(text))
    return en_ok or vi_ok


def _find_banned_terms(text: str, banned_terms: list[str]) -> list[str]:
    hits: list[str] = []
    for raw_term in banned_terms:
        term = str(raw_term).strip()
        if not term:
            continue
        end_boundary = r"(?!\w)" if term[-1].isalnum() else ""
        pat = re.compile(rf"(?<!\w){re.escape(term)}{end_boundary}", re.IGNORECASE | re.UNICODE)
        if pat.search(text):
            hits.append(term)
    return hits


def _extract_state_names(state_mmd: Path) -> list[str]:
    if not state_mmd.is_file():
        return []
    states: list[str] = []
    seen: set[str] = set()
    for line in state_mmd.read_text(encoding="utf-8", errors="replace").splitlines():
        m = STATE_TRANSITION_RE.match(line)
        if not m:
            continue
        for node in (m.group(1), m.group(2)):
            if node != "[*]" and node not in seen:
                seen.add(node)
                states.append(node)
    return states


def _lint_ac_blocks(
    blocks: list[tuple[str, int, str]],
    spec_rel: str,
    ac_cfg: dict[str, Any],
) -> list[Violation]:
    require_gwt = bool(ac_cfg.get("require_structured_format", True))
    require_actor = bool(ac_cfg.get("require_actor", True))
    banned_terms = list(ac_cfg.get("banned_terms", []))
    violations: list[Violation] = []

    for ac_id, lineno, text in blocks:
        if require_gwt and not _has_structured_gwt(text):
            violations.append(
                Violation(
                    rule_id="AC-LINT-001",
                    severity="ERROR",
                    path=spec_rel,
                    line=lineno,
                    message=(
                        f"{ac_id} lacks structured Given/When/Then "
                        "(or Vietnamese Cho/Khi/Thì) clauses."
                    ),
                )
            )
        hits = _find_banned_terms(text, banned_terms)
        if hits:
            violations.append(
                Violation(
                    rule_id="AC-LINT-002",
                    severity="ERROR",
                    path=spec_rel,
                    line=lineno,
                    message=(
                        f"{ac_id} contains vague/banned term(s): {', '.join(hits)}. "
                        "Replace with measurable outcomes."
                    ),
                )
            )
        if require_actor and not ACTOR_RE.search(text):
            violations.append(
                Violation(
                    rule_id="AC-LINT-003",
                    severity="ERROR",
                    path=spec_rel,
                    line=lineno,
                    message=(
                        f"{ac_id} does not identify an actor/role "
                        "(e.g. User, Manager, System, Portal, Cron)."
                    ),
                )
            )
    return violations


def _lint_coverage(
    module_name: str,
    root: Path,
    spec_rel: str,
    all_ac_text: str,
    sec_lines: list[tuple[int, str]],
    ac_cfg: dict[str, Any],
) -> list[Violation]:
    violations: list[Violation] = []
    if bool(ac_cfg.get("require_state_transition_coverage", True)):
        specs_root = get_specs_dir(root)
        state_mmd = specs_root / module_name / "state.mmd"
        try:
            state_rel = state_mmd.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            state_rel = state_mmd.as_posix()
        for state_name in _extract_state_names(state_mmd):
            pat = re.compile(rf"(?<!\w){re.escape(state_name)}(?!\w)", re.IGNORECASE)
            if not pat.search(all_ac_text):
                violations.append(
                    Violation(
                        rule_id="AC-LINT-004",
                        severity="ERROR",
                        path=spec_rel,
                        line=1,
                        message=(
                            f"State {state_name!r} from {state_rel} "
                            "is not referenced in ## Acceptance Criteria."
                        ),
                    )
                )

    if bool(ac_cfg.get("require_negative_security_ac", True)):
        sec_text = "\n".join(line for _, line in sec_lines)
        if SECURITY_HINT_RE.search(sec_text) and not NEGATIVE_SECURITY_RE.search(
            all_ac_text
        ):
            violations.append(
                Violation(
                    rule_id="AC-LINT-005",
                    severity="ERROR",
                    path=spec_rel,
                    line=1,
                    message=(
                        "Security boundaries are declared under "
                        "'## Security & Multi-Company', but ## Acceptance Criteria "
                        "has no negative/unauthorized test case "
                        "(e.g. AccessError, denied, isolated)."
                    ),
                )
            )
    return violations


def check_ac_quality(module_name: str, repo_root: Path) -> AcLintReport:
    """Lint <specs_dir>/<module_name>.md Acceptance Criteria for clarity and coverage."""
    root = repo_root.resolve()
    specs_root = get_specs_dir(root)
    canonical = specs_root / module_name / f"{module_name}.md"
    spec_path = canonical if canonical.is_file() else specs_root / f"{module_name}.md"
    try:
        spec_rel = spec_path.resolve().relative_to(root).as_posix()
    except ValueError:
        spec_rel = spec_path.as_posix()

    if not spec_path.is_file():
        return AcLintReport(
            module=module_name,
            spec_path=spec_rel,
            clarity="UNCLEAR",
            ac_count=0,
            violations=[
                Violation(
                    rule_id="AC-LINT-001",
                    severity="ERROR",
                    path=spec_rel,
                    line=1,
                    message=f"Specification file not found: {spec_rel}",
                )
            ],
        )

    ac_cfg = DEFAULT_AC_QUALITY
    content = spec_path.read_text(encoding="utf-8", errors="replace")
    ac_lines, sec_lines = _extract_sections(content)
    blocks = _parse_ac_blocks(ac_lines)

    if not blocks:
        return AcLintReport(
            module=module_name,
            spec_path=spec_rel,
            clarity="UNCLEAR",
            ac_count=0,
            violations=[
                Violation(
                    rule_id="AC-LINT-001",
                    severity="ERROR",
                    path=spec_rel,
                    line=1,
                    message=(
                        "No AC-XX items found under '## Acceptance Criteria'. "
                        "Define testable Given/When/Then criteria before approval."
                    ),
                )
            ],
        )

    violations = _lint_ac_blocks(blocks, spec_rel, ac_cfg)
    all_ac_text = "\n".join(text for _, _, text in blocks)
    violations.extend(
        _lint_coverage(module_name, root, spec_rel, all_ac_text, sec_lines, ac_cfg)
    )

    has_error = any(v.severity == "ERROR" for v in violations)
    return AcLintReport(
        module=module_name,
        spec_path=spec_rel,
        clarity="CLEAR" if not has_error else "UNCLEAR",
        ac_count=len(blocks),
        violations=violations,
    )
