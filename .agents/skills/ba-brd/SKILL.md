---
name: ba-brd
description: Produces or updates a normalized post-BPMN Business Requirements Document (business problem, objectives, scope boundaries, stakeholders, business rules, and operational risks) ready for downstream specification and AC contract generation.
metadata:
  owner_layer: ba-pipeline
  portability: generic+agy
  language: en
---

> **Isolated BA Layer (`ba-pipeline`):** Stack-agnostic Post-BPMN skill. Consumes finalized To-Be process inputs from `docs/00_raw_inputs/` (read-only) and writes normalized requirements to `docs/01_requirements/<unit>.md`. Resolve all `[OQ-XX]` / placeholder items and pass `uv run odoo-harness check-ba <unit>` before coding handoff.

# `ba-brd` — Post-BPMN Business Requirements Document

## Goal

Produce [`docs/01_requirements/<unit>.md`](../../../docs/01_requirements/) answering *why the business needs this change, what measurable outcomes define success, what boundaries apply, and which business rules constrain execution*. Maintain an unbroken traceability chain:

`Business Problem (BP-*) -> Business Objective (BO-*) -> Success Measure -> Business Requirement (BREQ-*) -> Business Rule (BR-*) / Risk (RISK-*)`

## Hard Rules

1. **Strict Post-BPMN Boundary (`BA-POST-001`):** Only consume finalized To-Be process inputs placed in `docs/00_raw_inputs/` (read-only) or existing requirement files in `docs/01_requirements/`. Never conduct open-ended BPMN discovery or invent unapproved accounting, tax, or compliance exceptions.
2. **Preserve Business-Layer Focus:** Keep database tables, framework APIs, UI CSS/XML layouts, and deployment scripts out of the BRD (they belong to downstream spec/stack contracts). Describe external integrations purely by service name and business purpose.
3. **Evidence Transparency:** Every baseline, target metric, or constraint MUST cite its `docs/00_raw_inputs/` source (`file:line`) or be explicitly tagged as an `[Assumption]` / open question `[OQ-XX]` for stakeholder confirmation. Never fabricate financial models or unverified benchmarks.
4. **Qualitative Cost-Benefit Only:** Summarize cost drivers, operational benefits, and priority tier without inventing NPV/IRR scenarios.
5. **Single Clarification Batch + Approval Preview:** Read existing docs first (`resources/brd.md`), ask only missing/conflicting business facts in one concise numbered batch, and present a clear preview summary to the human before writing `docs/01_requirements/<unit>.md`.
6. **Zero Unresolved `[OQ]` Gate:** Before marking ready for coding handoff, resolve all `[OQ-XX]` items and run `uv run odoo-harness check-ba <unit>`.
7. **Contradictions & Supersession (`BA-SUPERSEDE`):** Never silently overwrite an existing business rule or requirement when newer `docs/00_raw_inputs/` inputs change or contradict it. For confirmed updates (`lifecycle_mode == "update"` or newer dated stakeholder input), preserve lineage inline as `~~<old rule>~~ superseded <YYYY-MM-DD> by <docs/00_raw_inputs/...>` for `HITL-1` auditability. For unresolved stakeholder conflicts, keep both attributed, dated positions and open a blocking `[OQ-XX]` item until human resolution.

## Workflow

1. **Resolve Target Unit & Sources:** Identify `<unit>`, read finalized inputs in `docs/00_raw_inputs/` and any existing `docs/01_requirements/<unit>.md`.
2. **Build Coverage Map:** Classify each BRD dimension (`known`, `inferable`, `missing`, `conflicting`) against [`resources/brd.md`](./resources/brd.md):
   - Business Problem, Baseline & Strategic Alignment (`BP-*`)
   - Current State, Target To-Be State & Gap
   - Stakeholders & Role Expectations
   - Objectives & Measurable Success Criteria (`BO-*`)
   - Business Scope (`In-Scope` / `Out-of-Scope`), Assumptions & Dependencies
   - High-Level Business Requirements (`BREQ-*`) & Business Rules (`BR-*`)
   - Operational Risks (`RISK-*`) & Qualitative Cost-Benefit
   - Open Questions (`[OQ-XX]`)
3. **Clarify Missing Facts:** Ask one bounded batch of business-language questions for blocking gaps; mark minor defaults as explicit `[Assumption]`.
4. **Synthesize & Self-Review:** Draft using [`resources/brd.md`](./resources/brd.md) and review against the persona checklists in [`references/agents/`](./references/agents/senior-ba.md) (`senior-ba.md`, `po-reviewer.md`, `pm-reviewer.md`) ensuring:
   - Every `BO-*` has at least one measurable success criterion.
   - Zero technical implementation leakage (`API`, `SQL`, framework classes).
   - Traceability holds end-to-end (`BP-* -> BO-* -> BREQ-* -> BR-* / RISK-*`).
5. **Write & Verify Gate:** Write `docs/01_requirements/<unit>.md` after human confirmation and verify `uv run odoo-harness check-ba <unit>` (zero unresolved `[OQ]` once finalized).

## References

- [BRD Template](./resources/brd.md)
- [Example BRD](./references/example-brd.md)
- [Senior BA Review Rubric](./references/agents/senior-ba.md)
- [PO Review Rubric](./references/agents/po-reviewer.md)
- [PM Review Rubric](./references/agents/pm-reviewer.md)
