# Module Specifications (`docs/02_specs/`)

Every module built autonomously in `apps_lab` must have a spec at `docs/02_specs/<target_unit>/<target_unit>.md` (plus `ac_contract.json` and `approval_lock.json`) before implementation begins.

## Required Structure

`uv run odoo-harness check-spec <target_unit>` and `uv run odoo-harness verify <target_unit>` enforce this deterministic contract when `docs/02_specs/<target_unit>/<target_unit>.md` exists:

```markdown
# <Module Title> (`<target_unit>`)

- Tier: `apps` | `custom`
- Kind: `workflow` | `data_only` | `small_feature` | `bugfix` | `tinker`

## Problem Statement

Why this module exists and who uses it.

## Module Scope

- Tier: `apps` | `custom`
- Dependencies: `base`, ...
- Models / Views / Routes / Reports in scope and out of scope.

## Security & Multi-Company

- User / Manager groups and `ir.model.access.csv` boundaries.
- Multi-company isolation (`company_id`, `_check_company_auto = True`, `ir.rule`).

## Acceptance Criteria

- [ ] **AC-01**: Given <actor/state>, when <action>, then <observable outcome>.
- [ ] **AC-02**: Given an unauthorized user, when accessing <resource>, then `AccessError` is raised.
```

## Work-Kind Tiering, AC Lint & Approval Lock

- **`Kind` metadata** (optional, defaults to `workflow`):
  - `workflow`: requires `flow.mmd`, `state.mmd`, `erd.mmd` under `docs/02_specs/<target_unit>/`.
  - `data_only`: requires `erd.mmd`.
  - `small_feature`, `bugfix`, `tinker`: require **0** Mermaid diagrams (only `docs/02_specs/<target_unit>/<target_unit>.md` + human `approval_lock.json`).
- **AC Quality Lint (`check-ac`)**: every `AC-XX` must use structured English `Given/When/Then`, name an actor/role, avoid vague words (`TBD`, `etc`, `fast`, `appropriate`...), cover all states in `state.mmd` (when present), and include negative security coverage when security boundaries are declared.
- **Architecture & Design Sign-off (`HITL-2`)**: place optional `docs/02_specs/<target_unit>/architecture.md` and/or `design.md` inside `docs/02_specs/<target_unit>/` when architectural or UI/UX design sign-off applies; both record per-task worktree SHA-256 sign-off in non-Git `.harness/approvals_ledger.jsonl` (resolved via `--git-common-dir`, keeping Git-tracked `docs/06_project/approvals.jsonl` exclusively for repo-level `main` approvals and without adding timestamps to deterministic `design_contract.json`) via `uv run odoo-harness approve architecture|design <target_unit>` without modifying `HITL-1`'s immutable `approval_lock.json` (which seals `spec.md`, `.mmd`, `ac_contract.json`, `qa_review.pre_tdd.r<N>.json`, `tests/golden/`, optional `tests/ac/`, and linked `docs/01_requirements/` when `hitl.hash_requirements_md: true`).

## Traceability Rule (`SPEC-TRACE-001`)

Every `AC-XX` identifier defined under `## Acceptance Criteria` must appear in at least one `tests/test_*.py` file via a structured `test_ac01_*` test method name (or single-line method docstring `<= 100` chars, never inline `#` comments banned by `CODE-COMMENT-001`). This deterministically links `to-spec` / `to-tickets` requirements to Stage 2 Odoo tests and `code-review`'s **Spec** axis.
