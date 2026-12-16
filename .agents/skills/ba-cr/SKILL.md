---
name: ba-cr
description: Two-phase Change Request workflow for existing BA requirements and specs — performs impact analysis, generates a self-contained CR report with baseline hashes and HARD STOP, and applies edits only after explicit human confirmation.
metadata:
  owner_layer: ba-pipeline
  portability: generic+agy
  language: en
---

> **Isolated BA Layer (`ba-pipeline`):** Stack-agnostic Post-BPMN Change Request skill operating over `docs/01_requirements/` and `docs/02_specs/<unit>/`. Uses two separate turns (**Assess + Report HARD STOP** -> **Human `apply`**). Resolve all `[OQ-XX]` items and re-verify `uv run odoo-harness check-ba <unit>` / `check-ac <unit>` before re-freezing `APPROVED.lock`.

# `ba-cr` — Unified Change Request Workflow

## Goal

Handle specification/requirement changes safely across two distinct human-gated phases:
1. **Phase A (Assess & Write CR Report -> HARD STOP):** Analyze 6-dimensional impact, capture per-file baseline SHA-256 hashes, write one self-contained CR record (`docs/04_plans/active/cr-YYYYMMDD-NNN.md`), and **halt immediately**. Modify zero requirement or spec files in this turn.
2. **Phase B (Apply After Human Confirmation):** Runs ONLY in a subsequent turn when the human explicitly replies `apply` (or `ba-cr apply <cr-id>`). Verifies baseline hashes have not drifted, applies per-file diffs after preview confirmation, tracks the persistent Apply Checklist, and verifies downstream gaps (`ba-gap`) and BA gates (`odoo-harness check-ba` / `check-ac`).

## Lifecycle State Machine

`proposed -> impact-assessed -> [partially-applied] -> applied -> closed` (with pre-apply `rejected` allowed only prior to editing target docs).

## Hard Rules

1. **Report-First HARD STOP:** Never edit requirement, spec, `.mmd`, or `ac_contract.json` files during the assessment turn—even for small (`direct-edit-ok`) changes. Always emit the self-contained CR record (`status: impact-assessed`) and stop.
2. **Intake Clarity Gate Before Impact Analysis:** Require four minimum facts before running deep analysis:
   - What rule, wording, state, or field changes
   - Current state (`from`) -> desired state (`to`)
   - Business driver/source (compliance, stakeholder decision, defect)
   - Boundary / exceptions / effective scope
   If missing, ask one concise clarifying batch instead of guessing.
3. **Resolving Ambiguity & Preserving Supersession:** Whenever docs disagree or cross-unit scope expands, pause and ask the human to choose; never resolve policy conflicts silently. When applying a confirmed CR that replaces an existing business rule (`BR-*` / `BREQ-*`), preserve lineage inline (`~~<old rule>~~ superseded <YYYY-MM-DD> by CR-<id> / <source>`) instead of deleting prior intent silently; if two stakeholder sources still conflict, preserve both attributed, dated positions and block via `[OQ-XX]` until human resolution.
4. **Main-Conversation HITL Only:** Never execute the apply loop inside an unattended background subagent; HITL gates must reach the operator directly. Parallel read-only Antigravity (`agy`) `research` subagents via `invoke_subagent` (`@change-tracker`, `@gap-analyst`) may analyze impacts, while edits happen sequentially with verified diffs.
5. **1 CR = 1 Self-Contained File (`docs/04_plans/active/cr-YYYYMMDD-NNN.md`):** Keep Impact Matrix, Detailed Impact, Baseline Hashes, Apply Checklist, Rollback Plan, and Applied Changes inside one file using [`resources/change-request.md`](./resources/change-request.md).
6. **Baseline SHA-256 Verification Before Apply:** On `apply`, compare live `git hash-object <file>` (or SHA-256) against the recorded `Baseline` column in the CR file. Any mismatch triggers a **HARD STOP** asking the human to choose `re-assess` | `apply-anyway` | `cancel`.
7. **Persistent Apply Checklist & Safe Rollback:** Update the CR record (`✅ done` / `⏭ skipped`) after every file edit so interrupted runs resume cleanly without duplicate edits. Never roll back using destructive `git checkout -- <file>`; reverse changes using recorded before/after diffs.

## Phase 1–3: Intake, Impact Analysis & Report HARD STOP

1. **Identify Target Unit(s) & Intake Check:** Locate affected docs under `docs/01_requirements/` and `docs/02_specs/<unit>/`. Verify the 4 minimum CR inputs above.
2. **Impact Analysis & Cross-Unit Sweep:**
   - Search keyword, value, rule ID (`BR-*`, `BREQ-*`, `AC-*`), and entity name references across `docs/01_requirements/` and `docs/02_specs/**/`.
   - When multiple units are impacted, confirm cross-unit scope expansion with the human.
   - Read full prose of every candidate document before concluding impact; spawn read-only Antigravity (`agy`) `research` subagents via `invoke_subagent` (`@change-tracker` and `@gap-analyst` from `./references/agents/`) for `cr-needed` / multi-file changes.
3. **Classify Verdict:**
   - `direct-edit-ok`: All impacted files are still unlocked/draft and severity is `<= medium`.
   - `cr-needed`: Any file is under `APPROVED.lock` / `approval_lock.json`, severity is `high`/`critical`, or cascade depth `> 2` (downstream specs/diagrams/AC contracts affected).
4. **Write Self-Contained CR Report & Stop:**
   - Write `docs/04_plans/active/cr-YYYYMMDD-NNN.md` using [`resources/change-request.md`](./resources/change-request.md) (`status: impact-assessed`, populated 6-way Impact Matrix, `Baseline` SHA-256 column, Detailed Impact, Rollback Plan, and `⬜ pending` Apply Checklist).
   - Output the summary prompt from [`references/output-templates.md`](./references/output-templates.md) and **end the turn**.

## Phase 4–5: Apply, Verify & Close (Separate Turn on Human `apply`)

1. **Resolve CR Record From Disk:** Load explicit `CR-{id}` (or scan `docs/04_plans/active/cr-*.md` for `impact-assessed` / `partially-applied`; if `>= 2` are open, ask the human to choose—never guess from memory).
2. **Verify Baseline Hashes:** Recompute file digests against the `Baseline` column; halt on any mismatch.
3. **Preview & Sequential Diff Loop:** Preview the change plan, transition CR `status: partially-applied`, apply each remaining `⬜ pending` item via targeted edits, and update the CR Apply Checklist + `Applied Changes` before/after snippets immediately after each file.
4. **Reconcile & Verify:**
   - Update CR `status: applied` and populate `Artifacts to rebuild` (diagrams `.mmd`, `ac_contract.json`, `APPROVED.lock` invalidation notice).
   - Run `ba-gap` analysis + `uv run odoo-harness check-ba <unit>` and `check-ac <unit>` on every modified unit.
   -Remind the human to re-sign `approve spec <unit>` (HITL-1) for any locked spec changes and close the CR (`cr-status: closed`) once downstream artifacts are rebuilt or explicitly waived.

## References

- [CR Template](./resources/change-request.md)
- [CR Output Templates](./references/output-templates.md)
- [Change Tracker Rubric](./references/agents/change-tracker.md)
- [Gap Analyst Rubric](./references/agents/gap-analyst.md)
