"""Deterministic P=1.0 validator and renderer for `agentic-state-output`."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from harness.checks.check_types import Violation
from harness.checks.text_policy import has_non_english_prose

HEADER_RE = re.compile(
    r"^\[(DONE \| (?:REVIEW_REQUIRED|CLOSED)"
    r"|GAP \| AMBIGUITY"
    r"|ERROR \| (?:CIRCUIT_OPEN|TAMPER_ABORT|LOCK_CONFLICT|BLOCKED)"
    r"|IN_PROGRESS)\]\s+([^\n:]+):\s+(.+)$"
)

REQUIRED_SECTIONS: dict[str, tuple[str, ...]] = {
    "DONE | REVIEW_REQUIRED": (
        "- **Execution & Proof:**",
        "- **Assumptions & Residual Risks:**",
        "- **Review Action Required:**",
    ),
    "DONE | CLOSED": (
        "- **Delivery Receipt:**",
        "- **Artifact:**",
    ),
    "GAP | AMBIGUITY": (
        "- **Blocking Gaps:**",
        "- **Proposed Options:**",
        "- **Decision Needed:**",
    ),
    "ERROR": (
        "- **Root Cause:**",
        "- **Self-Recovery Attempted:**",
        "- **Unblock Action Required:**",
    ),
    "IN_PROGRESS": (
        "- **Progress Checklist:**",
        "- **Status:**",
    ),
}

AGENT_SELF_APPROVE_RE = re.compile(
    r"\b(?:I|agent)\s+(?:executed|ran|signed|approved)\s+"
    r"`?(?:uv run )?odoo-harness approve\b",
    re.IGNORECASE,
)


def _section_key(tag: str) -> str:
    return "ERROR" if tag.startswith("ERROR | ") else tag


def validate_state_output(
    text: str,
    *,
    path: str = "<response>",
    check_ste: bool = False,
    repo_root: Path | None = None,
    require_english: bool = True,
) -> list[Violation]:
    """Validate that `text` strictly follows the `agentic-state-output` contract."""
    stripped = text.lstrip("\ufeff")
    if not stripped.strip():
        return [
            Violation(
                "OUT-STATE-001",
                "ERROR",
                path,
                1,
                "Response is empty; line 1 must start with [STATE | SUBSTATE].",
            )
        ]

    lines = stripped.splitlines()
    first_line = lines[0]
    match = HEADER_RE.match(first_line)
    if not match:
        return [
            Violation(
                "OUT-STATE-001",
                "ERROR",
                path,
                1,
                "Line 1 must match `[STATE | SUBSTATE] <Task-ID / Stage>: <summary>` "
                "with zero leading greetings or meta-intros.",
            )
        ]

    tag = match.group(1)
    violations: list[Violation] = []
    body = "\n".join(lines[1:])

    for section in REQUIRED_SECTIONS[_section_key(tag)]:
        if section not in body:
            violations.append(
                Violation(
                    "OUT-STATE-002",
                    "ERROR",
                    path,
                    1,
                    f"State [{tag}] missing required section {section!r}.",
                )
            )

    if tag == "GAP | AMBIGUITY" and (
        "**Option A" not in body or "**Option B" not in body
    ):
        violations.append(
            Violation(
                "OUT-STATE-003",
                "ERROR",
                path,
                1,
                "State [GAP | AMBIGUITY] must propose both Option A and Option B.",
            )
        )

    if tag == "DONE | REVIEW_REQUIRED" and AGENT_SELF_APPROVE_RE.search(body):
        violations.append(
            Violation(
                "OUT-STATE-004",
                "ERROR",
                path,
                1,
                "HITL boundary violated: agent must never claim to run "
                "`odoo-harness approve`.",
            )
        )

    if require_english and has_non_english_prose(stripped):
        violations.append(
            Violation(
                "OUT-LANG-001",
                "ERROR",
                path,
                1,
                "Non-English prose detected in default agent response. "
                "[AGENT-FIX] Write responses in native English by default unless "
                "the user explicitly requested another language.",
            )
        )

    _ = (check_ste, repo_root)
    return violations


def _render_bullets(items: list[str], default_line: str) -> str:
    entries = items or [default_line]
    return "\n".join(f"  - {item}" for item in entries)


def _render_review_required(task: str, summary: str, data: dict[str, Any]) -> str:
    ui_line = ""
    if data.get("ui_metrics"):
        ui_line = f"\n  - **UI/UX Metrics:** {data['ui_metrics']}"
    risks = _render_bullets(list(data.get("risks") or []), "None.")
    approve_cmd = data.get("approve_cmd", "uv run odoo-harness approve")
    return (
        f"[DONE | REVIEW_REQUIRED] {task}: {summary}\n\n"
        "- **Execution & Proof:**\n"
        f"  - **Scope Modified:** {data.get('scope', '<path>')}\n"
        f"  - **Verification Gates:** {data.get('gates', 'Static PASS, Kernel PROVED')}"
        f"{ui_line}\n"
        "- **Assumptions & Residual Risks:**\n"
        f"{risks}\n"
        "- **Review Action Required:**\n"
        f"  - **Inspect:** {data.get('inspect', '.harness/evidence/')}\n"
        f"  - **Command to Approve:** `{approve_cmd}`\n"
    )


def _render_closed(task: str, summary: str, data: dict[str, Any]) -> str:
    probes = data.get("probes", "Run 2 changed=0, Smoke PASS, Lock released")
    artifact = data.get("artifact", ".harness/runs/<tid>/deploy_receipt.json")
    return (
        f"[DONE | CLOSED] {task}: {summary}\n\n"
        "- **Delivery Receipt:**\n"
        f"  - **Deployed Commit:** {data.get('commit', '<commit_sha>')}\n"
        f"  - **Idempotency & Probes:** {probes}\n"
        f"- **Artifact:** `{artifact}`.\n"
    )


def _render_gap(task: str, summary: str, data: dict[str, Any]) -> str:
    gaps = _render_bullets(list(data.get("gaps") or []), "<Missing rule or spec>")
    opt_a = data.get("option_a", "<Option A>")
    opt_b = data.get("option_b", "<Option B>")
    next_stage = data.get("next_stage", "next stage")
    return (
        f"[GAP | AMBIGUITY] {task}: {summary}\n\n"
        "- **Blocking Gaps:**\n"
        f"{gaps}\n"
        "- **Proposed Options:**\n"
        f"  - **Option A (Recommended Default):** {opt_a}\n"
        f"  - **Option B:** {opt_b}\n"
        f"- **Decision Needed:** Reply **A** or **B** to resume {next_stage}.\n"
    )


def _render_error(state: str, task: str, summary: str, data: dict[str, Any]) -> str:
    attempts = _render_bullets(
        list(data.get("attempts") or []), "Attempt 1: Retry -> <signal>"
    )
    return (
        f"[{state}] {task}: {summary}\n\n"
        f"- **Root Cause:** {data.get('root_cause', '<file:line or rule_id>')}\n"
        "- **Self-Recovery Attempted:**\n"
        f"{attempts}\n"
        f"- **Unblock Action Required:** {data.get('unblock', '<Operator action>')}\n"
    )


def _render_in_progress(task: str, summary: str, data: dict[str, Any]) -> str:
    checklist = _render_bullets(list(data.get("checklist") or []), "[>] `<Step 1/1>`")
    default_status = (
        "Running autonomously. No operator action required unless aborting."
    )
    return (
        f"[IN_PROGRESS] {task}: {summary}\n\n"
        "- **Progress Checklist:**\n"
        f"{checklist}\n"
        f"- **Status:** {data.get('status', default_status)}\n"
    )


def render_state_output(
    state: str,
    task_id: str,
    summary: str,
    data: dict[str, Any] | None = None,
) -> str:
    """Deterministically construct a compliant `agentic-state-output` message."""
    payload = data or {}
    clean_summary = summary.strip()
    if state == "DONE | REVIEW_REQUIRED":
        rendered = _render_review_required(task_id, clean_summary, payload)
    elif state == "DONE | CLOSED":
        rendered = _render_closed(task_id, clean_summary, payload)
    elif state == "GAP | AMBIGUITY":
        rendered = _render_gap(task_id, clean_summary, payload)
    elif state.startswith("ERROR | "):
        rendered = _render_error(state, task_id, clean_summary, payload)
    elif state == "IN_PROGRESS":
        rendered = _render_in_progress(task_id, clean_summary, payload)
    else:
        raise ValueError(f"Unsupported agentic state tag: {state!r}")

    errors = validate_state_output(rendered)
    if errors:
        raise ValueError(
            f"Rendered state output failed validation: {errors[0].message}"
        )
    return rendered
