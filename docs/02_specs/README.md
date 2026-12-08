# Module Specifications (`docs/02_specs/`)

Every greenfield Odoo 19.0 module built autonomously should have a spec at `docs/02_specs/<module_name>.md` before implementation begins.

## Required Structure

`uv run odoo-harness check-spec <module_name>` and `uv run odoo-harness verify <module_name>` enforce this deterministic contract when `docs/02_specs/<module_name>.md` exists:

```markdown
# <Module Title> (`<module_name>`)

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
  - `workflow`: requires `flow.mmd`, `state.mmd`, `erd.mmd` under `docs/02_specs/<module_name>/`.
  - `data_only`: requires `erd.mmd`.
  - `small_feature`, `bugfix`, `tinker`: require **0** Mermaid diagrams (only `docs/02_specs/<module_name>.md` + human `APPROVED.lock`).
- **AC Quality Lint (`check-ac`)**: every `AC-XX` must use structured `Given/When/Then` (or Vietnamese `Cho/Khi/Thì`), name an actor/role, avoid vague words (`TBD`, `etc`, `fast`, `nhanh`, `phù hợp`...), cover all states in `state.mmd` (when present), and include negative security coverage when security boundaries are declared.
- **Architecture & Design Sign-off (`HITL-2`)**: place optional `docs/02_specs/<module_name>/architecture.md` and/or `design.md` inside `docs/02_specs/<module_name>/` when architectural or UI/UX design sign-off applies; both are hashed into `APPROVED.lock` and `docs/06_project/approvals.jsonl` via `uv run odoo-harness approve architecture|design <module_name>`.

## Traceability Rule (`SPEC-TRACE-001`)

Every `AC-XX` identifier defined under `## Acceptance Criteria` must appear in at least one `tests/test_*.py` file (for example in the test method docstring or `# Verifies AC-01` comment). This deterministically links `to-spec` / `to-tickets` requirements to Stage 2 Odoo tests and `code-review`'s **Spec** axis.
