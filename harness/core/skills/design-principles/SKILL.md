---
name: design-principles
description: Durable engineering decision principles and trade-off hierarchy for resolving design choices, API shapes, scope boundaries, and architectural ambiguities. Use for /design-principles, choosing between competing designs, reviewing new abstractions, or checking whether a proposal fits project principles.
metadata:
  owner_layer: agentic-core
  portability: generic
  language: en
---

# Design Principles

Durable tie-breakers for consistent design and architecture choices inside accepted repository authority.

## 1. Authority Order

Ground every choice in accepted sources before applying general principles:

1. `docs/WORKFLOW.md` (authority boundaries, scope limits, enforcement levels).
2. `docs/02_specs/` and `docs/01_requirements/` (human-approved product policy and acceptance criteria).
3. `docs/03_adr/` (accepted architectural decisions).
4. `CODING_STANDARDS.md` and `harness/config.yaml` (stack standards, budgets, and gates).

Principles guide judgment inside these boundaries. They never override an approved spec, accepted ADR, or missing human policy decision.

## 2. Core Principles

1. **One clear way:** Keep one canonical pattern per concern. Migrate or delete parallel paths instead of adding compatibility branches.
2. **Evidence over prose:** Prefer runnable tests, types, schemas, lints, and runtime probes over written assertions. Encode recurring rules mechanically rather than repeating reminders (apply `encode-invariant` or `no-prose` when encoding rules).
3. **Pure core, thin adapter/boundary:** Isolate deterministic domain logic from framework glue, I/O, network calls, clocks, and privileged side effects.
4. **Data shapes and contracts first:** Define data structures, invariants, error cases, and public interfaces before writing orchestration or UI layers.
5. **Minimal diff and bias toward deletion:** Ship the smallest change that satisfies the contract. Delete dead code, unused abstractions, and speculative configurability.
6. **Fail closed at trust boundaries:** Surface missing authority, ambiguous policy, or unverified state immediately instead of silently falling back to defaults.
7. **Localize blast radius:** Keep module seams narrow and dependencies directional (use `codebase-design` for seam/interface design when enabled). Reusable shared layers never depend on project-specific glue.

## 3. Decision Protocol

1. **Frame options:** State the design choice, binding constraints, and at least 2 concrete options (including "do nothing" or "reuse existing" when plausible).
2. **Score and break ties:** Evaluate each option against the 7 principles above and name the single principle that decides the trade-off.
3. **Check authority:** If the choice changes observable product policy, external contracts, or security posture without accepted authority, stop and ask the human for the smallest decision.
4. **Record durable choices:** When a decision is hard to reverse, surprising without context, and involves a real trade-off, propose or record an ADR under `docs/03_adr/` (see `domain-modeling` when enabled). Update these principles only with human approval.

## 4. Completion Criterion

A design-principles pass is complete when the output states:

- Chosen option and rejected alternative(s).
- Exact binding authority or tie-breaking principle cited.
- Whether human sign-off or an ADR is required before implementation.
