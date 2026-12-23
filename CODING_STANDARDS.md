# Coding Standards: Odoo (Version-Generic, OCA Standard, Community / Enterprise)

Apply these standards alongside deterministic gates (`lint`, `verify`, `check-loc`). Detect the active Odoo series from `01_base/community/odoo/release.py` via `uv run odoo-harness detect-version` (currently **19.0**, Community, OWL 2.8) and confirm names in `01_base/community/` (plus `01_base/enterprise/` when Enterprise is enabled).

- **Version profile source:** `harness/standards/versions/<series>/profile.yaml` defines series-specific rules; never use an API newer than the detected series.
- **Mechanically enforced rules (skip in manual review):** Ruff/PEP 8 formatting, isort order, manifest keys, `<series>.x.y.z` versions, load order, mandatory `pylint-odoo`, deprecated constructs (`<tree>`, `attrs`/`states`, `t-raw`/`t-esc`, `_sql_constraints`, `groups_id`, `_cr`, `odoo.osv`, `read_group()`, `type="json"`, `check_access_rights()`, `name_get`, `odoo.define`, QUnit), ACL presence, cross-module XML ID/`_inherit`, multi-company wiring, `.po`/`.pot`, `AC-XX` traceability, and LOC/Python/OWL limits.
- **Canonical waiver tags (`# WAIVER(<kind>): DEC-YYYY-NNN`):** Back every waiver in `docs/02_specs/<target_unit>/decisions.jsonl` using kinds `sudo`, `auth-review`, `csrf-review`, `sql-review`, `multi-company-exempt`, `check-company-exempt`, or `side-effect-dep`.

## 1. OCA Module Architecture & Boundaries

- **Single responsibility:** Place reusable domain addons under `02_modules/apps/` and project glue or overrides under `02_modules/custom/`. Do not bundle unrelated models or views.
- **Minimal `_inherit` overrides:** Keep overrides small, preserve `super()` return contracts, and extract `_prepare_*`, `_compute_*`, or `_check_*` helpers.
- **XML ID and folder layout:** Use `<model_name>_view_<type>` (`XML-LAYOUT-009`), `<module>_action_<model>`, and `rule_<model>_company`. Separate `views/`, `data/`, and `security/` directories.
- **Upgrade safety:** Keep schema and SQL constraints valid on both clean install (`-i`) and upgrade (`-u`). Use `models.Constraint` / `models.Index` on 19.0+ and `_sql_constraints` before 19.0.

## 2. Security, Access Control & Multi-Company Isolation

- **Least-privilege ACLs:** Grant only required `perm_read`/`perm_write`/`perm_create`/`perm_unlink` flags in `security/ir.model.access.csv`. Separate user and manager/system groups for privileged writes.
- **Record rules (`ir.rule`):** Enforce explicit `ir.rule` domains for per-user ownership and multi-company (`company_ids`). UI filters alone do not protect records.
- **Multi-company checks:** Set `_check_company_auto = True` and `check_company=True` on company-dependent `Many2one`, `One2many`, and `Many2many` fields whenever `company_id` exists.
- **Safe `sudo()` and RPC boundaries:** Tag every `sudo()` with `# WAIVER(sudo): DEC-YYYY-NNN` (`CODE-COMMENT-001`; legacy `# sudo:` permitted only until `T-005` cutover), check caller permissions first, and minimize scope. Prefix internal helpers with `_` (or decorate with `@api.private` on 19.0+).
- **Controllers and routes:** Justify `auth=`, verify record ownership, escape HTML, and keep CSRF on unless stateless signed tokens apply. Use `type="jsonrpc"` on 19.0+ and `type="json"` before 19.0.

## 3. ORM & Performance (Version-Aware)

- **Batch-first methods:** Support multi-record recordsets in `@api.model_create_multi`, `write`, `unlink`, and `@api.depends`. Avoid `self.ensure_one()` unless strictly single-record (e.g., button wizards).
- **Avoid N+1 queries:** Never call `search()` or `browse()` inside `for record in self:`. Prefetch with `mapped()`, grouping APIs, or one batched `search()`.
- **Domain and SQL safety:** Compose dynamic domains with the series' combinator, never list `+`. Use parameterized `odoo.tools.SQL` (17.0+) for queries the ORM cannot express.
- **Translation hygiene:** Wrap every user-facing string (exceptions, notifications, dynamic labels) with the series' translation helper. Never pass f-strings to `_()`.

### API by Series

| Concern | 16.0 to 17.0 | 18.0 | 19.0+ |
| --- | --- | --- | --- |
| Domain composition | `expression.AND/OR` | `expression.AND/OR` | `odoo.fields.Domain` (`&`, `\|`) |
| Raw SQL | 16: `cr.execute`; 17: `odoo.tools.SQL` | `odoo.tools.SQL` | `odoo.tools.SQL` via `env.cr` |
| Aggregation | 16: `read_group()`; 17: `_read_group()` | `_read_group()` | `_read_group()` / `formatted_read_group()` |
| Grouping helper | 16: n/a; 17: `grouped()` | `grouped()` | `grouped()` |
| Translation | `_()` | `self.env._()` | `self.env._()` |
| SQL constraints | `_sql_constraints` | `_sql_constraints` | `models.Constraint` / `models.Index` |
| List views | `<tree>` | `<list>` | `<list>` |
| Conditional UI | 16: `attrs`/`states`; 17: inline | inline `invisible`/`readonly` | inline `invisible`/`readonly` |
| JS unit tests | QUnit | Hoot | Hoot |

## 4. Test Quality & Verification Evidence

- **Behavioral coverage:** Cover happy paths, constraint errors (`ValidationError` or DB constraints), computed/inverse logic, and `with_user(...)` `AccessError` checks in `tests/test_*.py`.
- **Deterministic isolation:** Avoid external network calls, wall-clock dependence, and demo data (`--without-demo=all`).
- **Evidence-backed review:** Attach fresh `.harness/evidence/latest-<module>.md` from `uv run odoo-harness verify <module>`. Run Stage 2 Docker install/test/upgrade (`--with-runtime`) via `ci-stage2-runtime.yml` or the Stage 2 server with an image tag matching the detected series (`harness/config.yaml` `stage2`).

## 5. Pure Core / Thin Orchestrator & LOC Budgets (Python + OWL)

- **Pure domain layer:** Put deterministic logic without `odoo`, I/O, or wall-clock calls in `domain/` (Python), and without `@odoo/owl`, DOM, `fetch`, or `Date.now()` in `static/src/domain/` (JS).
- **Thin orchestrators:** Keep `models/`, `controllers/`, `static/src/components/`, and `static/src/views/` thin.
- **High-risk primitives:** Isolate `.sudo()`, parameterized `cr.execute()`, and raw `rpc`/`fetch` inside `primitives/` or `static/src/services/`.
- **Low-level thresholds:** Enforced by `.ruff.toml`, `eslint.config.cjs`, `code_org.py`, and `loc_budget.py`: functions `<= 60` SLOC, cyclomatic complexity `<= 10`, nesting `<= 3`, business params `<= 3`, classes `<= 300` SLOC, max `1` Python base class and `1` OWL Component per file.
- **Test-to-source reverse rule:** When Source SLOC `>= 50`, require Test SLOC / Source SLOC `>= 0.8`.

### LOC Budgets (`.py`, `.js` only)

Excludes tests, formal specs, lockfiles, migrations, deletions, and `.xml`/`.scss`/`.json`/`.yaml` assets.

| Unit | Soft Limit | Hard Limit | Notes |
| --- | --- | --- | --- |
| File | `500` SLOC | `1,000` SLOC | Per source file |
| Commit | `250` LOC | `500` LOC | Interactive; FSM `W` uses PR / Feature caps |
| PR | `400` LOC | `1,000` LOC | Diff scope |
| Feature addon | `2,500` SLOC | `4,000` SLOC | Whole module |
