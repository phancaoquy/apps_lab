---
name: improve-harness
description: Explicit-only meta-skill. Test one bounded improvement to apps_lab harness guidance or checks against an observed baseline and a fresh rerun. Do not invoke automatically after normal coding tasks; only invoke when the user explicitly requests improving the harness.
metadata:
  owner_layer: agentic-core
  portability: generic+agy
  language: en
---

# Improve Harness

Improve one bounded agent behavior without turning every edge case into prose bloat.

## 1. Preserve The Baseline

- Record current repo revision, observed representative failure, and exact evidence.
- Do not extrapolate a rule from a single anecdotal mistake without concrete evidence.
- Copy [`docs/templates/harness-improvement.md`](../../../docs/templates/harness-improvement.md) to `docs/04_plans/active/harness-improvement-<slug>.md`.

## 2. Locate The Earliest Gap

Assign the gap to its earliest owner:
- **Context**: missing, stale, or overloaded context (`search`, `context`, `docs/README.md`).
- **Capability**: missing script, index, or CLI affordance (`harness/cli.py`).
- **Domain ownership**: missing pure core boundary or typed contract (`domain/`, `static/src/domain/`).
- **Authority**: unclear HITL gate (`check-ba`, `classify`, `approve`).
- **Proof**: missing static/runtime check (`odoo19_structural.py`, `code_org.py`, `Stage 2`).
- **Environment**: Docker/toolchain prerequisite (`doctor`).

## 3. Apply One Hypothesis & Rerun

State the falsifiable hypothesis + removal condition before editing, apply the smallest deterministic fix, run `uv run odoo-harness premerge`, and validate in a fresh session before archiving to `docs/04_plans/completed/`.

## 4. Periodic "Bets Expire" Pruning & Trajectory Evals

- Every soft guide or workaround rule is a bet that the active model fails without it. On major model upgrades or quarterly maintenance (before re-sealing `HARNESS_LOCK.sha256`), pair `no-prose` ablation with a 3–5 task trajectory smoke eval to retire expired soft rules.
- Grade **trajectories, not only outcomes**: track turn count, repeated tool-error retries, token cost, and ordering invariants (`search` before `edit`, `verify --scoped` before stopping) across N fresh runs; treat a model bump as a change that must pass the smoke suite before retiring guidance.
