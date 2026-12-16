---
name: ba-ask
description: Read-only business logic explainer that answers how an existing feature or rule works (workflow, constraints, edge cases) grounded strictly in BA requirements and specs, replying inline in chat with optional ASCII diagrams.
metadata:
  owner_layer: ba-pipeline
  portability: generic+agy
  language: en
---

> **Isolated BA Layer (`ba-pipeline`):** Stack-agnostic Post-BPMN skill. Reads only finalized artifacts under `docs/00_raw_inputs/`, `docs/01_requirements/`, and `docs/02_specs/<unit>/`. Never writes or edits files.

# `ba-ask` — Explain Existing Business Logic (Read-Only)

## Goal

Answer a single BA/PO question accurately (*"How does this workflow, business rule, or state transition work?"*) in clear business language:
- **Step-by-step behavior:** rules, thresholds, role responsibilities, and error handling grounded in cited files (`file:line`).
- **ASCII flow diagram** (clean monospace box-drawing `┌ ─ ┐ │ └ ┬ ▼ →`) when explaining a multi-step flow or decision tree.
- **Explicit multi-path breakdown** (happy path vs. error/edge paths) when `>= 2` paths exist.

This skill **explains existing documented behavior** (read-only). Use `ba-gap` to detect missing flows and `ba-cr` to propose document changes.

## Hard Rules

1. **Strictly Read-Only:** Never modify or create files.
2. **Evidence Over Guessing:** Every rule, threshold, or error message MUST cite `<file>:<line>`. If a fact is absent from the inspected documents, state explicitly `"Not defined in current requirements or specs"` and recommend updating the spec via `ba-cr` or resolving an open question before implementation.
3. **Business Framing:** Keep answers in stakeholder business language; do not speculate on database schemas, controller routes, or framework internals.
4. **Clarify Ambiguity First:** If the target unit or feature cannot be determined, list available directories under `docs/02_specs/` and `docs/01_requirements/` and ask a single clarifying question.

## Execution Flow

1. **Locate Sources:** Check `docs/00_raw_inputs/` (read-only To-Be process), `docs/01_requirements/<unit>.md`, and `docs/02_specs/<unit>/{<unit>.md,flow.mmd,state.mmd,erd.mmd,ac_contract.json}`.
2. **Read Full Prose & Diagrams:** Search for exact rule IDs (`BR-*`, `AC-*`, `E-*`) and read complete sections rather than relying on isolated fragments.
3. **Respond Structured Inline:**
   - **Summary (TL;DR):** 1–2 direct sentences answering the question.
   - **ASCII Flow Diagram:** Omit for single-threshold rule lookups; include for multi-step or branching workflows (no emojis inside boxes).
   - **Business Rules & Error Branches:** Cite `(Rule/AC ID, file:line)` for every statement.
   - **Sources Inspected:** Compact list of files and line ranges read.
