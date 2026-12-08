# Execution Plan: <Title>

- **Module / Target**: `<module_or_scope>`
- **Risk Tier**: `T2` | `T3` (`uv run odoo-harness classify <module>`)
- **Authoritative Spec / ADR**: `docs/02_specs/<module>.md`, `docs/03_adr/ADR-XXXX-*.md`

## Outcome

Observable end state once complete.

## Context & Authority

Links to `01_base/` references, `docs/02_specs/`, and accepted ADRs.

## Scope & Non-Goals

- **In scope**: ...
- **Non-goals**: ...

## Approach

Ordered vertical slices mapped to `AC-XX` and `docs/06_project/tasks.json` IDs.

## Risks And Recovery

Rollback plan, migration/upgrade risks, and reversible checkpoints (`commit <= 250 LOC`).

## Validation

Exact Stage 1 (`verify`, `check-loc`, `premerge`) and Stage 2 (`--with-runtime`) proof commands.

## Result

Recorded evidence paths (`.harness/evidence/latest-<module>.md`) and approval state.
