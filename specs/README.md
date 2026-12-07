# Module Specifications (`specs/`)

Every greenfield Odoo 19.0 module built autonomously should have a spec at `specs/<module_name>.md` before implementation begins.

## Required Structure

`uv run odoo-harness check-spec <module_name>` and `uv run odoo-harness verify <module_name>` enforce this deterministic contract when `specs/<module_name>.md` exists:

```markdown
# <Module Title> (`<module_name>`)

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

- [ ] **AC-01**: <Testable behavior 1>
- [ ] **AC-02**: <Testable behavior 2>
```

## Traceability Rule (`SPEC-TRACE-001`)

Every `AC-XX` identifier defined under `## Acceptance Criteria` must appear in at least one `tests/test_*.py` file (for example in the test method docstring or `# Verifies AC-01` comment). This deterministically links `to-spec` / `to-tickets` requirements to Stage 2 Odoo tests and `code-review`'s **Spec** axis.
