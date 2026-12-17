# Verdict Format & `qa_review.v1.json` Output

```markdown
## Intent
<what the author is trying to achieve>

## Execution Isolation
<cold_subagent | configured_runner> — Lenses run: <Skeptic, Architect, Minimalist>
<actual host and model if known>

## Verdict: PASS | BLOCKED
<one-line summary + blocking_count>

## Findings
<numbered list ordered blocker -> major -> minor>

For each finding:
- **[blocker|major|minor]** `<id>` Description with `<file:line>` or `<ac_id>`
- **Lens:** `<Skeptic | Architect | Minimalist>`
- **Principle:** `<mapped standard from AGENTS.md / CODING_STANDARDS.md / lens>`
- **Recommendation:** <concrete actionable change>

## What Went Well
<1-3 verified strengths>

## Lead Judgment
<for each finding: accept (resolution) or reject_false_positive with one-line rationale>
```

## Verdict & `qa_review.v1.json` Rules

- **`PASS`**: `blocking_count == 0` AND all accepted `pre_tdd` edge cases are committed in `ac_contract.json` (`qa_edge_cases_checked: true`).
- **`BLOCKED`**: `blocking_count > 0` OR `qa_edge_cases_checked == false` (FSM `PLUG-003` blocks TDD / `human_review`).
- Allowed finding resolutions: `added_ac_edge_case`, `must_fix`, `fixed`, `rejected_false_positive`.
