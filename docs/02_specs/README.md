# Module Specifications (`docs/02_specs/`)

Every module built autonomously in `apps_lab` needs a spec at `docs/02_specs/<target_unit>/<target_unit>.md` plus `ac_contract.json` and `approval_lock.json` before coding begins.

## Required Structure

`check-spec <target_unit>` and `verify <target_unit>` enforce this contract when the spec exists:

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

## Work-Kind Tiering

Default `Kind` is `workflow` when omitted.

| `Kind` | Required Diagrams | Additional Requirements |
| --- | --- | --- |
| `workflow` | `flow.mmd`, `state.mmd`, `erd.mmd` | Under `docs/02_specs/<target_unit>/` |
| `data_only` | `erd.mmd` | Under `docs/02_specs/<target_unit>/` |
| `small_feature`, `bugfix`, `tinker` | `0` diagrams | Spec `.md` + human `approval_lock.json` |

## AC Lint & Sign-Off Gates

- **AC quality lint (`check-ac`):** Require structured English `Given/When/Then`, a named actor, no vague terms (`TBD`, `etc`, `fast`, `appropriate`), full `state.mmd` coverage, and negative security ACs when security boundaries exist.
- **`HITL-1` lock (`approval_lock.json`):** Immutable lock sealing `spec.md`, `.mmd`, `ac_contract.json`, `qa_review.pre_tdd.r<N>.json`, `tests/golden/`, optional `tests/ac/`, and linked `docs/01_requirements/` (when `hitl.hash_requirements_md: true`).
- **`HITL-2` sign-off (`architecture.md` / `design.md`):** Optional files signed via `uv run odoo-harness approve architecture|design <target_unit>` into non-Git `.harness/approvals_ledger.jsonl` (via `--git-common-dir`); never mutates `approval_lock.json` or `docs/06_project/approvals.jsonl`, and keeps `design_contract.json` timestamp-free.

## Traceability Rule (`SPEC-TRACE-001`)

- **Test linking:** Every `AC-XX` under `## Acceptance Criteria` must appear in `tests/test_*.py` as a `test_ac01_*` method name (or 1-line docstring `<= 100` chars; never inline `#` comments banned by `CODE-COMMENT-001`).
- **Downstream effect:** Links requirements to Stage 2 Odoo tests and `code-review`'s **Spec** axis.
