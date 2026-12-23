# Execution Plan: <Title>

Record scope, authority, validation, and evidence for one `T2`/`T3` execution plan.

- **Module / Target:** `<module_or_scope>`
- **Risk Tier:** `T2` | `T3` (`uv run odoo-harness classify <module>`)
- **Authoritative Spec / ADR:** `docs/02_specs/<module>.md`, `docs/03_adr/ADR-XXXX-*.md`

## Outcome

- **Observable end state:** ...

## Context & Authority

- **References:** Links to `01_base/`, `docs/02_specs/`, and accepted ADRs.

## Scope & Non-Goals

- **In scope:** ...
- **Non-goals:** ...

## Approach

1. **Slice 1:** Mapped to `AC-XX` and `docs/06_project/tasks.json` ID.

## Risks And Recovery

- **Rollback & checkpoints:** Migration/upgrade risks, rollback plan, reversible commits (`<= 250` LOC).

## Validation

- **Stage 1:** `verify`, `check-loc`, `premerge`.
- **Stage 2:** `verify <module> --with-runtime` when runtime applies.

## Result

- **Evidence & approval:** `.harness/evidence/latest-<module>.md` and approval state.
