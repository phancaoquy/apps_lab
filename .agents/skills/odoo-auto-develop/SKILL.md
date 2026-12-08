---
name: odoo-auto-develop
description: "Autonomous deterministic loop for building greenfield Odoo 19 Community modules following OCA standards: Ground in 01_base -> Scaffold -> Implement + Tests -> Harness Verify Loop -> Cold Two-Axis Review -> Ratchet."
---

# Odoo 19 Autonomous Development Workflow (OCA Standard)

Follow this closed-loop workflow for every greenfield module under `02_modules/apps/` or `02_modules/custom/`. Never claim a task is complete based on reading diffs alone—only trust deterministic gate outputs and runtime evidence.

## Phase 1: Ground in Truth & BA Handoff (Never Guess Odoo 19 APIs)

1. Pull compact deterministic context & next unblocked work via `uv run odoo-harness context <module_name>`, `uv run odoo-harness status`, `uv run odoo-harness task next`, and `harness/config.yaml` (edition: `community` or `enterprise`).
2. Read human inputs in `docs/00_raw_inputs/` (read-only) or the user request. If requirements or domain boundaries are ambiguous, clarify upfront (`ba-brd`, `ba-gap`, `ba-ask`, `ba-activity-swimlane`, or `grilling`) and record non-trivial architectural choices via `uv run odoo-harness adr new "<title>"`.
3. Confirm the module spec at `docs/02_specs/<module_name>.md` (following `docs/02_specs/README.md` with numbered `AC-XX` acceptance criteria) has **0 unresolved `[OQ]` / `TBD` items** (`BA-OQ-001`), verified by `uv run odoo-harness check-ba <module_name>` when BA artifacts exist, and track vertical slices in `docs/06_project/tasks.json` (`uv run odoo-harness task add ...` + `task start <id>`).
4. Before writing any model, field, view inheritance, security group, or controller, query `uv run odoo-harness search "<model_or_xml_id>" --scope base --json` (SQLite FTS5 BM25 + exact symbol lookup) and inspect only the top relevant file ranges in `01_base/community/` (and `01_base/enterprise/` when edition is `enterprise`):
   - Models & fields: `01_base/community/addons/<module>/models/` and `01_base/community/odoo/addons/base/models/`
   - Views & XML IDs: `01_base/community/addons/<module>/views/`
   - Security groups: `01_base/community/addons/<module>/security/`
5. Load relevant `odoo-19.0` reference guides (and `odoo-owl` / `odoo-report-design` / `odoo-web-security` when applicable).

## Phase 2: OCA 19.0 Scaffold

Create the initial compliant module structure using the deterministic scaffolder:

```powershell
uv run odoo-harness scaffold <module_name> --tier <apps|custom> --summary "<one-line summary>" --depends base,... [--with-owl]
```

## Phase 3: Implement + Write Tests

1. **Architecture (Pure Core / Thin Orchestrator)**:
   - Keep pure Python rules/calculations in `domain/` (0 `odoo`/I/O/wall-clock imports) and pure JS helpers in `static/src/domain/` (0 `@odoo/owl`/DOM/`fetch`/`Date.now()`).
   - Keep `models/`, `controllers/`, `static/src/components/`, and `static/src/views/` thin (`<= 60` SLOC/function, complexity `<= 10`, depth `<= 3`, business params `<= 3`, `<= 300` SLOC/class); wrap privileged SQL/`.sudo()` or `rpc`/`fetch` inside `primitives/` or `static/src/services/`.
2. **Models & Constraints**:
   - Use Odoo 19 `models.Constraint` instead of deprecated `_sql_constraints`.
   - Use `group_ids` (not `groups_id`), `self.env.cr` (not `self._cr`), `_compute_display_name` (not `name_get`), `odoo.tools.SQL` / `odoo.fields.Domain` (never `odoo.osv`), `_read_group()` / `formatted_read_group()` (never `read_group()`), `check_access()` / `has_access()` (never `check_access_rights()`), and `@http.route(..., type="jsonrpc")` (never `type="json"`).
   - For multi-company models (`company_id`), set `_check_company_auto = True`, `check_company=True` on company-dependent relational fields, and an `ir.rule` filtering on `company_ids`.
   - Any `.sudo()` call in runtime code MUST include `# sudo: <reason>`; public/none routes require `# auth-review: <reason>`; `csrf=False` requires `# csrf-review: <reason>`.
   - If `external_dependencies.python` is declared in `__manifest__.py`, pin the PyPI package in `docker/requirements.txt`.
2. **Views, QWeb & OWL Frontend**:
   - Use `<list>` (never `<tree>`), direct Python expressions for `invisible` / `readonly` / `required` (never `attrs=` / `states=`), and `t-out` (never `t-raw`).
   - In OWL (`static/src/components/`), define `static template`, keep 1 Component per file, never mutate `this.props`, never use removed `useService("rpc")` (use `import {rpc} from "@web/core/network/rpc"` inside `static/src/services/`).
3. **Security & Data**:
   - Register every concrete `models.Model` and `models.TransientModel` in `security/ir.model.access.csv` with explicit `group_id:id`, and list security group XML -> `security/ir.model.access.csv` -> views in `__manifest__.py` load order.
   - Add record rules (`ir.rule`) whenever ownership or multi-company isolation applies.
4. **Automated Tests** (load `odoo-test-writer`):
   - Write `TransactionCase` (and `HttpCase` for routes/controllers) tests in `tests/test_<feature>.py` imported in `tests/__init__.py` (plus fast pure-Python `domain/` unit tests and Hoot `static/tests/*.test.js` for OWL logic, keeping `Test SLOC / Source SLOC >= 0.8`).
   - Reference every `AC-XX` from `docs/02_specs/<module_name>.md` in the corresponding test docstring or comment (`SPEC-TRACE-001`).
   - Test happy paths, constraints, access rights / record rules with `with_user(...)`, and edge cases.

5. Run `blast-radius` before changing shared/base interfaces (`02_modules/apps/`, core hooks, or widely inherited models).

## Phase 4: Deterministic Verify Loop (Max 5 Self-Healing Iterations)

Run local verification (Stage 1 OCA 19.0 static/AST/XML/PO/spec/BA gates + Evidence Bundle):

```powershell
uv run odoo-harness check-spec <module_name>
uv run odoo-harness check-ba <module_name>
uv run odoo-harness verify <module_name>
uv run odoo-harness check-loc --mode feature --target <module_name>
uv run odoo-harness check-state
uv run odoo-harness guard-freeze
```

- Locally this runs **Stage 1** (Ruff, Pylint-Odoo mandatory OCA 19.0, `oca-checks-odoo-module`, `oca-checks-po`, `odoo19_structural` including edition/arch/slop checks, Prettier, ESLint, `spec-traceability`), deterministically updates `docs/06_project/features.json` + `docs/06_project/timeline.jsonl`, and writes `.harness/evidence/latest-<module_name>.md`. Once passing, mark active tasks done with `uv run odoo-harness task done <T-NNN>`.
- Use `uv run odoo-harness verify-changed` (auto-run by pre-commit) to quickly re-verify all modified modules in git before committing.
- If a gate fails, fix the root cause (run `uv run odoo-harness lint 02_modules/... --fix` for formatting), and re-run `verify` up to 5 iterations.
- On **GitHub Actions** (`ci-stage2-runtime.yml`, `workflow_dispatch`) and on the **deploy server**, Stage 2 (`odoo:19.0` clean DB install + `--test-enable` + `-u` upgrade) runs via:

```powershell
uv run odoo-harness verify <module_name> --with-runtime
```

## Phase 5: Cold Two-Axis Review

Once `verify` is green, run `code-review` against `CODING_STANDARDS.md` and `odoo-code-review` (plus `thermo-nuclear-review` / `dyl-review` for high-risk PRs or branches):
- **Standards axis**: Architecture, security boundaries, N+1/batch ORM performance, multi-company isolation, and test depth (skipping formatting/syntax already enforced by Stage 1).
- **Spec axis**: Requirements coverage against the spec and `.harness/evidence/latest-<module_name>.md`.

## Phase 6: Ratchet

Whenever Phase 4 or Phase 5 catches a repeatable defect or deprecated Odoo 19 pattern not yet caught statically, add a deterministic rule to `harness/checks/odoo19_structural.py` and a negative test case in `tests_harness/test_harness.py` so the mistake can never recur.
