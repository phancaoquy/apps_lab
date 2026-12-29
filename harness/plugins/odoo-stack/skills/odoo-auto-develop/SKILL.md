---
name: odoo-auto-develop
description: 'Autonomous version-generic Odoo module lifecycle (16.0-20.0) under OCA standards: ground via ICodeSearch and profile.yaml, check BA contracts, scaffold, implement Pure Core + Thin ORM, verify Stage 1/2, review via adversarial-review + odoo-security-review, and ratchet invariants.'
metadata:
  owner_layer: odoo-stack
  portability: generic
  language: en
---

# Odoo Autonomous Development Workflow (Version-Generic, OCA Standard)

Follow this closed-loop workflow for every addon under `02_modules/apps/` (`deps` only on core/OCA/`apps`) or `02_modules/custom/`. Trust only deterministic gate outputs and runtime evidence, never diff inspection alone.

## Phase 1: Ground in Truth & Contract Boundary

1. Run `uv run odoo-harness detect-version`, `uv run odoo-harness context <module>`, `uv run odoo-harness status`, and `uv run odoo-harness task next`, and inspect `harness/config.yaml` (`edition: community | enterprise`).
2. Confirm `docs/02_specs/<module>/ac_contract.json` (and `docs/02_specs/<module>.md` with numbered `AC-XX` items) has **0 unresolved `[OQ]` / `TBD`** via `uv run odoo-harness check-ba <module>`. If business rules or `[OQ]` items are open, halt immediately with `BA-OQ-001` back to the `ba-pipeline` layer—never invoke BA skills from `odoo-stack`.
3. **Comment-Blind Base Lookup (`READ-AST-001`):** Never raw-read `01_base/**/*.{py,xml,js,scss}` directly when running under Worker policy. Query models, fields, views, XML IDs, and OWL exports exclusively via:
   - `uv run odoo-harness search "<model_or_xml_id>" --scope base --json` (and `--scope enterprise` when active)
   - `uv run odoo-harness search "<topic>" --scope standards --json`
4. Load `CODING_STANDARDS.md` and `harness/standards/versions/<series>/profile.yaml` for the active series. Compose specialized domains: `odoo-ui-design` (views/OWL/SCSS), `odoo-testing` (Python/Hoot/Playwright), `odoo-report-design` (QWeb/PDF), `odoo-security-review` (controllers/ORM security). Run `uv run odoo-harness impact <module>` when modifying inherited models or `02_modules/apps/`.

- **Pre-implementation framing:** For Odoo scope or priority trade-offs before Phase 2, pair Core `project-goals` (targeting `02_modules/apps/` or `02_modules/custom/` and `harness/config.yaml` budgets), `empirical-research` (spiking `01_base/` APIs at rung 3+ via `uv run odoo-harness search` or minimal probes), and `design-principles` (alongside `CODING_STANDARDS.md`).

## Phase 2: Trace & Scaffold

1. Before overriding an existing flow (`action_*`, `write`, `create`, controllers, crons), trace the call chain via `uv run odoo-harness search` (entrypoints, `super()` returns, `@api.depends`, constraints, ACLs, company domains) so overrides preserve side effects.
2. Scaffold new modules deterministically:

```powershell
uv run odoo-harness scaffold <module_name> --tier <apps|custom> --summary "<one-line summary>" --depends base,... [--with-owl]
```

## Phase 3: Implement (Pure Core / Thin ORM)

- **Layer separation:** Put pure domain math/rules in `domain/` (0 `odoo`/I/O/wall-clock imports) and pure frontend logic in `static/src/domain/` (0 `@odoo/owl`/DOM/`fetch`/`Date.now()`). Keep `models/`, `controllers/`, and `static/src/components/` thin (`<= 60` SLOC/func, `<= 300` SLOC/class, complexity `<= 10`, depth `<= 3`, explicit type hints on `domain/` and public helpers).
- **Series-pinned ORM & SQL (`profile.yaml`):** On `19.0+`, use `models.Constraint`, `models.Index`, `group_ids`, `self.env.cr`, `odoo.fields.Domain`, `formatted_read_group()`/`_read_group()`, `Command.*`, `odoo.tools.SQL`, and `type="jsonrpc"`. On `16.0-17.0`, match the active `profile.yaml`. Never mix raw list-concat domains (`+`) or f-string SQL.
- **Multi-company & security:** Set `_check_company_auto = True`, `check_company=True` on company-dependent relational fields, and add `ir.rule` filtering `company_ids`. Register every concrete/transient model in `security/ir.model.access.csv` in load-safe `__manifest__.py` order (`groups -> access CSV -> data -> views`).
- **Comments & docstrings (`CODE-COMMENT-001` / `CODE-DOCSTRING-001`):** Zero `#` comments in `02_modules/` except lines 1-10 OCA license headers and active waivers `# WAIVER(<kind>): DEC-YYYY-NNN` (`sudo`, `auth-review`, `csrf-review`, `sql-review`, `multi-company-exempt`, `check-company-exempt`; bare `# sudo:` is forbidden). Docstrings are optional single-line (`<= 100` chars) summaries without control-flow leakage; explain "why" via unit test names or `decisions.jsonl`.
- **Views, reports & tests:** Delegate UI layout to `odoo-ui-design`, QWeb print templates to `odoo-report-design`, and tests (`AC-XX` traced in test names/docstrings, `Test/Source >= 0.8`) to `odoo-testing`. Run `blast-radius` before touching shared `apps/` interfaces.

## Phase 4: Deterministic Verify, Bugfix & Review

1. For bugfixes/CRs, run `uv run odoo-harness debug start|repro|propose` (`RED` reproduction before any production edit).
2. Execute the deterministic Stage 1 verification loop:

```powershell
uv run odoo-harness check-spec <module_name>
uv run odoo-harness check-ba <module_name>
uv run odoo-harness verify <module_name> --scoped --fail-fast --format goal
uv run odoo-harness check-loc --mode feature --target <module_name>
uv run odoo-harness check-state
uv run odoo-harness guard-freeze
```

3. Use `uv run odoo-harness lint 02_modules/<tier>/<module_name> --fix` for formatting fixes and `uv run odoo-harness verify-changed` before committing. Stop and escalate after 3 consecutive failures on the same `active_goal` (`CIRCUIT_OPEN`).
4. On CI/deploy server, Stage 2 clean DB install/upgrade + tests runs via `uv run odoo-harness verify <module_name> --with-runtime`.
5. Once verified, add a concise change fragment under `readme/newsfragments/` when modifying module behavior or fixes (never hand-edit `readme/HISTORY.md`), and run `adversarial-review` paired with `odoo-security-review` (focused strictly on architecture, security, N+1/batch ORM, multi-company, and AC coverage—never duplicating deterministic linters).

## Phase 5: Ratchet

Whenever verification or review catches a repeatable bug or deprecated pattern not caught statically, use `encode-invariant` (when explicitly requested) or add a deterministic rule in `harness/checks/` plus a negative test in `tests_harness/`.
