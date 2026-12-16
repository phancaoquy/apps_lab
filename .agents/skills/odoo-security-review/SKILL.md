---
name: odoo-security-review
description: Domain review checklist for Odoo ORM correctness, ACLs, record rules, multi-company isolation, HTTP/portal/JSON-RPC controller security, QWeb XSS escaping, and N+1 performance. Skips formatting/style rules already enforced statically by Stage 1.
metadata:
  owner_layer: odoo-stack
  portability: generic+agy
  language: en
---

# Odoo Security & Domain Review

Use this domain checklist alongside `adversarial-review` (`qa_review.v1.json`) or `code-review` on changed `02_modules/` code. Skip formatting, imports, deprecated syntax, LOC, and comment rules already enforced mechanically (`ruff`, `pylint-odoo`, `oca-checks-*`, `odoo19_structural`).

## 1. Access Control, Multi-Company & Privilege Boundaries

- **Least-privilege ACLs (`ir.model.access.csv`):** Verify every new `models.Model` and `models.TransientModel` grants the minimal `perm_read`/`perm_write`/`perm_create`/`perm_unlink` rights per role (separate user vs. manager groups).
- **Record rules (`ir.rule`):** Models scoped by user ownership or `company_id` MUST enforce server-side `ir.rule` domains (filtering `company_ids`); UI domain filters alone are a `blocker`.
- **Multi-company wiring:** Check `_check_company_auto = True`, `check_company=True` on company-dependent relational fields, and cross-company read/write tests.
- **Tight `sudo()` & RPC surface:** Every `sudo()` requires `# WAIVER(sudo): DEC-YYYY-NNN` (`decisions.jsonl`), MUST execute only *after* explicit authorization/ownership checks, and MUST wrap the minimum possible call. Internal helpers must be `_prefixed` or `@api.private` (`19.0+`) so they are unreachable via RPC.

## 2. Web, Portal, QWeb & Token Security

- **Route auth (`auth='user' | 'public' | 'none' | 'bearer'`):** Public/portal routes must verify record access tokens (`_document_check_access` / `consteq`), avoid raw `.sudo().browse(id)` IDOR leaks, justify `csrf=False` with HMAC/webhook signature validation, and use `type="jsonrpc"` (`19.0+`, never `type="json"` or `GET` with `jsonrpc`).
- **XSS / QWeb output:** Verify user input uses escaped `t-out` / `t-field` (never `t-raw`, and never pass unsanitized strings through `markupsafe.Markup(...)`).
- **SQL & domain safety:** Reject string formatting inside SQL or list concatenation (`+`) in domains; require parameterized `odoo.tools.SQL` (`17.0+`) and `odoo.fields.Domain` (`19.0+`) / `expression.AND` (`16-18`).

## 3. ORM Correctness, Performance & Upgrade Safety

- **Batch safety:** Flag `self.ensure_one()` inside `@api.model_create_multi`, `write`, `unlink`, or `@api.depends` computes unless strictly single-record.
- **N+1 queries:** Flag `search()` / `browse()` inside `for rec in self:` loops; require prefetching, `mapped()`, `grouped()`, or `_read_group()` / `formatted_read_group()`.
- **Upgrade safety & transaction discipline:** Verify constraints/indexes survive both clean `-i` and upgrade `-u` (`models.Constraint`/`models.Index` on `19.0+`), and forbid `cr.commit()`/`cr.rollback()` inside standard business methods.

## 4. Output Contract

- Emit findings ordered `blocker -> major -> minor` with `<file:line>`, violated principle, concrete exploit/failure scenario, and actionable fix so `adversarial-review` can serialize them into `.harness/runs/<tid>/qa_review.json`.
