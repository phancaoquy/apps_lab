---
name: odoo-auto-develop
description: "Autonomous deterministic loop for building greenfield Odoo 19 Community modules following OCA standards: Ground in 01_base -> Scaffold -> Implement + Tests -> Harness Verify Loop -> Cold Two-Axis Review -> Ratchet."
---

# Odoo 19 Autonomous Development Workflow (OCA Standard)

Follow this closed-loop workflow for every greenfield module under `02_modules/apps/` or `02_modules/custom/`. Never claim a task is complete based on reading diffs alone—only trust deterministic gate outputs and runtime evidence.

## Phase 1: Ground in Truth (Never Guess Odoo 19 APIs)

1. Read the user request or spec. If requirements or domain boundaries are ambiguous, clarify upfront (use `grill-me` / `to-spec`).
2. Before writing any model, field, view inheritance, security group, or controller, inspect the actual Odoo 19.0 Community implementation in `01_base/`:
   - Models & fields: `01_base/addons/<module>/models/` and `01_base/odoo/addons/base/models/`
   - Views & XML IDs: `01_base/addons/<module>/views/`
   - Security groups: `01_base/addons/<module>/security/`
3. Load relevant `odoo-19.0` reference guides (and `odoo-owl` / `odoo-report-design` / `odoo-web-security` when applicable).

## Phase 2: OCA 19.0 Scaffold

Create the initial compliant module structure using the deterministic scaffolder:

```powershell
uv run odoo-harness scaffold <module_name> --tier <apps|custom> --summary "<one-line summary>" --depends base,...
```

## Phase 3: Implement + Write Tests

1. **Models & Constraints**:
   - Use Odoo 19 `models.Constraint` instead of deprecated `_sql_constraints`.
   - Use `group_ids` (not `groups_id`), `self.env.cr` (not `self._cr`), `_compute_display_name` (not `name_get`), and `odoo.tools.SQL` / `odoo.fields.Domain`.
   - For multi-company models, set `_check_company_auto = True` and `check_company=True` on relational fields.
   - Any `.sudo()` call in runtime code MUST include an explicit `# sudo: <reason>` comment on the same or preceding line.
2. **Views & QWeb**:
   - Use `<list>` (never `<tree>`), direct Python expressions for `invisible` / `readonly` / `required` (never `attrs=` / `states=`), and `t-out` (never `t-raw`).
3. **Security & Data**:
   - Register every concrete `models.Model` in `security/ir.model.access.csv` and list all data/security/view files in `__manifest__.py` in load order.
   - Add record rules (`ir.rule`) whenever ownership or multi-company isolation applies.
4. **Automated Tests** (load `odoo-test-writer`):
   - Write `TransactionCase` (and `HttpCase` for routes/controllers) tests in `tests/test_<feature>.py` imported in `tests/__init__.py`.
   - Test happy paths, constraints, access rights / record rules with `with_user(...)`, and edge cases.

## Phase 4: Deterministic Verify Loop (Max 5 Self-Healing Iterations)

Run local verification (Stage 1 OCA 19.0 static/AST/XML gates + Evidence Bundle):

```powershell
uv run odoo-harness verify <module_name>
```

- Locally this runs **Stage 1** (Ruff, Pylint-Odoo mandatory OCA 19.0, `oca-checks-odoo-module`, `odoo19_structural`, Prettier, ESLint) and writes `.harness/evidence/latest-<module_name>.md` (noting Stage 2 is deferred to the deploy server).
- If a gate fails, fix the root cause (run `uv run odoo-harness lint 02_modules/... --fix` for formatting), and re-run `verify` up to 5 iterations.
- On the **deploy server**, run Stage 2 (`odoo:19.0` clean DB install + `--test-enable` + `-u` upgrade) via:

```powershell
uv run odoo-harness verify <module_name> --with-runtime
```

## Phase 5: Cold Two-Axis Review

Once `verify` is green, run the `code-review` skill against `CODING_STANDARDS.md` and `odoo-code-review`:
- **Standards axis**: Architecture, security boundaries, N+1/batch ORM performance, multi-company isolation, and test depth (skipping formatting/syntax already enforced by Stage 1).
- **Spec axis**: Requirements coverage against the spec and `.harness/evidence/latest-<module_name>.md`.

## Phase 6: Ratchet

Whenever Phase 4 or Phase 5 catches a repeatable defect or deprecated Odoo 19 pattern not yet caught statically, add a deterministic rule to `harness/checks/odoo19_structural.py` and a negative test case in `tests_harness/test_harness.py` so the mistake can never recur.
