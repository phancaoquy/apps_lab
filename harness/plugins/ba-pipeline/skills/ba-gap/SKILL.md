---
name: ba-gap
description: Analyzes requirements, specs, and diagrams for missing business flows (dead-end states, missing reverse actions, uncovered error/edge branches) and generates a traceability matrix before coding handoff.
metadata:
  owner_layer: ba-pipeline
  portability: generic+agy
  language: en
---

> **Isolated BA Layer (`ba-pipeline`):** Stack-agnostic Post-BPMN gap & traceability skill operating over `docs/00_raw_inputs/`, `docs/01_requirements/<unit>.md`, and `docs/02_specs/<unit>/` (`<unit>.md`, `flow.mmd`, `state.mmd`, `erd.mmd`, `ac_contract.json`). Pass `uv run odoo-harness check-ba <unit>` and `check-ac <unit>` before HITL-1 sign-off.

# `ba-gap` — Business Flow Gap & Traceability Audit

## Goal

Answer one critical BA question before engineering begins: *"Which business flows, state exits, reverse operations, or error/edge branches are missing or inconsistent?"*

Output order:
1. **Missing Business Flows** (dead-end states, unreachable states, missing reverse transitions such as `lock` without `unlock`)
2. **Uncovered Decision / Error / Edge Branches**
3. **Requirement-to-AC Traceability Gaps** (`BREQ-*` / `BR-*` without matching `AC-*`)
4. **Traceability Matrix** appended/updated in `docs/02_specs/<unit>/<unit>.md` (or summarized in chat when run read-only)

## Hard Rules

1. **Zero Fabrication — Two-Sided Proof Required:** Never flag "missing B" just from scanning headings. Every finding MUST include:
   - The positive anchor (`<file:line>` where action/state `A` is defined), AND
   - Search confirmation across all relevant files in `docs/01_requirements/<unit>.md` and `docs/02_specs/<unit>/` showing reverse/exit path `B` is absent.
2. **Frame Uncertainty as Questions When Ambiguous:** Distinguish intentional terminal states (`done`, `cancelled`, `expired`) from missing exits; ask the stakeholder before declaring a policy defect.
3. **Lifecycle-Aware Severity:** Classify findings accurately:
   - `not_yet_authored`: downstream artifact intentionally unstarted (`silent` / `info`)
   - `missing_required`: upstream rule present, mandatory reverse flow, exit transition, negative security AC, or error branch absent (`blocking`)
   - `contradiction`: two documents disagree on rules, states, or thresholds (`blocking`)
4. **Read-Only Toward Specs During Audit:** Report findings first; use `ba-cr` when modifying locked/approved docs.
5. **Deterministic Gate Alignment:** Cross-check `uv run odoo-harness check-ba <unit>` and `uv run odoo-harness check-ac <unit>` alongside semantic review.

## Workflow

1. **Resolve Target Unit:** Inspect `docs/01_requirements/<unit>.md` and `docs/02_specs/<unit>/{<unit>.md,flow.mmd,state.mmd,erd.mmd,ac_contract.json}`.
2. **Run Deterministic Checks:** Run `uv run odoo-harness check-ba <unit>` and `uv run odoo-harness check-ac <unit>` to catch syntax errors, `[OQ]`/`TBD` leftovers, AC DAG cycles, and missing negative security ACs.
3. **Analyze State & Flow Topology:**
   - Verify every non-terminal state in `state.mmd` has an outgoing transition toward terminal completion or cancellation.
   - Verify state pairs (`lock`/`unlock`, `activate`/`deactivate`, `approve`/`reject`, `submit`/`cancel`, `charge`/`refund`).
4. **Spawn Independent `agy` Reviewers (when complex `>= 5` ACs or multi-actor flow):**
   - Dispatch read-only Antigravity (`agy`) `research` subagents via `invoke_subagent` using [`./references/agents/flow-reviewer.md`](./references/agents/flow-reviewer.md) and [`./references/agents/senior-ba.md`](./references/agents/senior-ba.md), requiring exact `<file:line>` citations.
5. **Synthesize Report & Traceability Matrix:** Group findings by `Missing Business Flows`, `Uncovered Error/Edge Cases`, and `ID/AC Traceability Matrix`, then recommend `ba-cr` for confirmed gaps.

## References

- [Flow Reviewer Rubric](./references/agents/flow-reviewer.md)
- [Senior BA Edge-Case Rubric](./references/agents/senior-ba.md)
