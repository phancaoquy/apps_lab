"""Tests for P=1.0 `agentic-state-output` validator, renderer, and stop gate."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.checks.state_output import render_state_output, validate_state_output
from harness.hooks.stop_gate import evaluate_stop_gate


@pytest.mark.parametrize(
    ("state", "data"),
    [
        (
            "DONE | REVIEW_REQUIRED",
            {
                "scope": "`02_modules/custom/demo` (2 files, `abc1234`)",
                "gates": (
                    "Static PASS, Kernel PROVED (5 unit, 20 prop, 2/2 idempotency)"
                ),
                "ui_metrics": "0 console/RPC errors, XML-LAYOUT-001..010 PASS",
                "risks": ["None."],
                "inspect": "`.harness/evidence/latest-demo.md`",
                "approve_cmd": "uv run odoo-harness approve spec demo",
            },
        ),
        (
            "DONE | CLOSED",
            {
                "commit": "`abc1234`",
                "probes": "Run 2 changed=0, Smoke 100% PASS, Lock released",
                "artifact": ".harness/runs/t1/deploy_receipt.json",
            },
        ),
        (
            "GAP | AMBIGUITY",
            {
                "gaps": ["Missing rounding rule for partial tax line."],
                "option_a": "Round per line — Pros: matches invoice.",
                "option_b": "Round on total — Pros: fewer cents drift.",
                "next_stage": "AADR-04",
            },
        ),
        (
            "ERROR | CIRCUIT_OPEN",
            {
                "root_cause": "`models/demo.py:12` — `ODOO19-SEC-001` missing ACL",
                "attempts": ["Attempt 1: Added CSV -> missing group prefix."],
                "unblock": "Confirm target security group in spec.",
            },
        ),
        (
            "IN_PROGRESS",
            {
                "checklist": [
                    "[x] `AADR-03 Dependency check (PASS)`",
                    "[>] `AADR-04 Implementing AC-01`",
                    "[ ] `AADR-05 Kernel proof`",
                ]
            },
        ),
    ],
)
def test_render_and_validate_all_five_states(
    state: str, data: dict[str, object]
) -> None:
    msg = render_state_output(
        state, "T-01 / AADR-04", "Deterministic state summary.", data
    )
    assert msg.startswith(f"[{state}] T-01 / AADR-04:")
    assert validate_state_output(msg) == []


def test_rejects_fluff_missing_sections_and_hitl_bypass() -> None:
    fluff = "Sure! Here is the status:\n[DONE | CLOSED] T-01: Done.\n"
    assert validate_state_output(fluff)[0].rule_id == "OUT-STATE-001"

    missing_sec = "[DONE | CLOSED] T-01: Done.\n- **Delivery Receipt:** ok\n"
    assert validate_state_output(missing_sec)[0].rule_id == "OUT-STATE-002"

    missing_opt = (
        "[GAP | AMBIGUITY] T-01: Missing rule.\n"
        "- **Blocking Gaps:**\n  - Rule X\n"
        "- **Proposed Options:**\n  - **Option A:** Only A\n"
        "- **Decision Needed:** Pick A.\n"
    )
    assert validate_state_output(missing_opt)[0].rule_id == "OUT-STATE-003"

    with pytest.raises(ValueError, match="HITL boundary violated"):
        render_state_output(
            "DONE | REVIEW_REQUIRED",
            "T-01 / AADR-06",
            "Ready for human.",
            {"risks": ["I ran odoo-harness approve on your behalf."]},
        )

    raw_self_approve = (
        "[DONE | REVIEW_REQUIRED] T-01 / AADR-06: Ready.\n\n"
        "- **Execution & Proof:**\n  - **Scope Modified:** demo\n"
        "- **Assumptions & Residual Risks:**\n"
        "  - I ran odoo-harness approve on your behalf.\n"
        "- **Review Action Required:**\n  - **Command to Approve:** `none`\n"
    )
    assert validate_state_output(raw_self_approve)[0].rule_id == "OUT-STATE-004"


def test_state_output_structural_only_no_ste_p1_overhead() -> None:
    """Enforce OUT-STATE-001..004 without P=1.0 OUT-STE-001 overhead."""
    msg = (
        "[DONE | CLOSED] T-01 / AADR-04: "
        "Updated the module; the server may have restarted.\n\n"
        "- **Delivery Receipt:**\n"
        "  - **Deployed Commit:** `abc1234`\n"
        "  - **Idempotency & Probes:** Run 2 changed=0, Smoke 100% PASS\n"
        "- **Artifact:** `.harness/runs/t1/deploy_receipt.json`.\n"
    )
    assert validate_state_output(msg) == []


def test_stop_gate_enforces_state_output_when_requested(tmp_path: Path) -> None:
    blocked = evaluate_stop_gate(
        {"require_state_output": True, "last_assistant_message": "Hi, all done!"},
        repo_root=tmp_path,
    )
    assert blocked["decision"] == "block"
    assert "OUT-STATE-001" in blocked["reason"] or "line 1" in blocked["reason"].lower()

    valid_msg = render_state_output("DONE | CLOSED", "T-01", "Completed cleanly.")
    allowed = evaluate_stop_gate(
        {"require_state_output": True, "last_assistant_message": valid_msg},
        repo_root=tmp_path,
    )
    assert allowed == {}
