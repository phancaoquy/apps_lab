---
name: project-goals
description: Measurable project outcomes, subsystem scorecards, and objective success bars for scoping work, prioritizing tasks, and judging whether a change moves the project forward. Use for /project-goals, planning features, evaluating trade-offs against North Star metrics, or defining subsystem acceptance targets.
metadata:
  owner_layer: agentic-core
  portability: generic
  language: en
---

# Project Goals

Measurable outcomes and subsystem scorecards used to prioritize work and judge real progress over activity (commits or LOC).
Governs product and subsystem outcomes; use explicit-only `improve-harness` for harness-only edits and trajectory evals.

## 1. Authoritative Sources

Read live project tracking before setting targets or claiming status:

- `docs/06_project/features.json` and `docs/06_project/tasks.json` (feature status, AC IDs, task completion).
- `docs/01_requirements/` and `docs/02_specs/` (product objectives and acceptance criteria).
- `harness/config.yaml` (LOC, complexity, retry, and Stage 2 gates).
- `.harness/evidence/` (recorded verification bundles).

## 2. North Star Outcomes

1. **Correctness under proof:** Every delivered behavior maps 1:1 to approved acceptance criteria with `0` skipped gates and `0` unapproved waivers.
2. **Deterministic quality:** Static checks, unit/integration tests, and idempotent verification runs pass consistently before merge.
3. **Low maintenance drag:** Modules stay inside complexity and LOC budgets, carry zero duplicate patterns or stale docs, and install/upgrade cleanly.
4. **Fast feedback loops:** Core logic verifies in seconds locally; full runtime checks run cleanly in staged verification without masking failures.

## 3. Subsystem Scorecard Template

Replace `Unknown` baselines only with real observed measurements from runnable checks (such as `uv run odoo-harness doctor`, `verify`, `premerge`, `check-state`, or timed benchmarks).

| Subsystem | Metric | Baseline | Target Bar |
| --- | --- | --- | --- |
| Core harness & tooling | `doctor` / `premerge` errors & runtime | `Unknown` | `0` errors; fast local feedback |
| Shared / reusable units (plugin `unit_path_globs`) | AC coverage, test/source ratio, Stage 1/2 pass | `Unknown` | `100%` AC pass; `harness/config.yaml` ratio |
| Project customizations (plugin `unit_path_globs`) | AC coverage, upgrade safety, LOC budget | `Unknown` | `0` budget/security violations |
| Specs & project state (`docs/`) | Open `[OQ]`/`TBD` count, `check-state` | `Unknown` | `0` unresolved items; `PASS` |

## 4. Goal-Check Protocol

1. **Link to an outcome:** Map the requested change to a North Star outcome or subsystem metric. Flag scope creep if it advances none.
2. **Capture baseline:** Measure the relevant metric before editing. Label unmeasured values `Unknown` instead of estimating.
3. **Set binary exit bar:** Define a command-checkable target before implementing.
4. **Report delta:** After execution, report `before -> after` numbers. Treat flat or regressed metrics as incomplete unless explicitly accepted by the human.

## 5. Completion Criterion

A project-goals pass is complete when it names:

- The linked North Star outcome or subsystem metric.
- Observed baseline value (or explicit `Unknown`).
- Binary exit bar and measured post-change result (if work ran).
