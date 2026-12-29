---
name: empirical-research
description: Evaluate new asks, proposals, and technical hypotheses against design principles, project goals, and runnable small experiments before committing to implementation. Use for /empirical-research, feasibility checks, comparing libraries or architectures, validating assumptions about existing code, or spiking unfamiliar behavior.
metadata:
  owner_layer: agentic-core
  portability: generic
  language: en
---

# Empirical Research

Test new asks, technical hypotheses, and assumptions with small runnable experiments before committing to full implementation. Pair with `design-principles` (rule fit) and `project-goals` (metric impact). Use `blast-radius` for concrete diff/change regression impact; use `diagnosing-bugs` for active failures.

## 1. Evidence Ladder

Report the highest rung actually reached for every load-bearing claim:

1. **Unverified hypothesis:** Inference or memory only. Never present as fact.
2. **Source inspection & static trace:** Exact `file:line`, schema definition, config key, pinned dependency source, or static failure-path walkthrough.
3. **Isolated spike:** Minimal script, CLI invocation, or unit probe executing real code or libraries (distinct from rung 2 static traces).
4. **End-to-end measurement:** Observed behavior in the integrated app or full verification pipeline.

## 2. Research Loop

1. **Frame questions:** Write 1-3 concrete questions and falsifiable hypotheses before opening broad code or writing prototypes.
2. **Screen fit:** Check each idea against `design-principles`, `project-goals`, and existing specs or ADRs (`docs/02_specs/`, `docs/03_adr/`). Reject non-starters early.
3. **Inspect primary sources:** Query real code, schemas, and installed dependency versions (`uv run odoo-harness search` or targeted read-only reads). Verify assumptions instead of trusting summaries.
4. **Run the smallest experiment:** Execute the cheapest probe that distinguishes competing hypotheses (dry-run command, minimal unit probe, timed benchmark, or 2-option throwaway spike). Keep the repository working tree clean.
5. **Synthesize findings:** Return a concise recommendation, an evidence table, principle/goal alignment, and explicit **Unknowns** with the next check required to close them.

## 3. Output Format

- **Recommendation:** Adopt, adapt, defer, or reject, in 1 line.
- **Evidence table:** `Claim | Source / Command | Rung (1-4)`.
- **Fit check:** Principle tensions (`design-principles`) and expected metric delta (`project-goals`).
- **Unknowns:** Any assumption left at rung 1 or untested edge case, plus how to verify it.

## 4. Completion Criterion

An empirical-research pass is complete when:

- Every load-bearing claim cites a primary source or runnable command output with its rung (1-4).
- Every unverified assumption appears under **Unknowns**.
- Zero temporary spike scripts or debug artifacts remain in the repository.
