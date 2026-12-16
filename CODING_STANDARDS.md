# Coding Standards — Odoo (Version-Generic, OCA Standard, Community / Enterprise)

> **Target version**: These standards are version-generic. The active Odoo series is the one vendored in `01_base/` (read from `01_base/community/odoo/release.py`) and reported by `uv run odoo-harness detect-version` (currently **19.0**, Community, OWL 2.8). Version-specific mechanical rules come from `harness/standards/versions/<series>/profile.yaml`; never apply an API newer than the detected series, and always confirm names against `01_base/community/` (plus `01_base/enterprise/` when the edition is Enterprise) before coding.
>
> **Scope**: Mechanical rules are enforced deterministically by `uv run odoo-harness lint` / `verify` / `check-loc`, using the active version profile. They cover PEP 8/Ruff formatting, isort section ordering, manifest keys, `<series>.x.y.z` versions and load order, the mandatory `pylint-odoo` checks, and deprecated or forbidden constructs for the series (for example `<tree>`, `attrs`/`states`, `t-raw`/`t-esc`, `_sql_constraints`, `groups_id`, `_cr`, `odoo.osv`, `read_group()`, `type="json"`, `check_access_rights()`, `name_get`, `odoo.define`, QUnit). They also cover ACL presence for concrete and transient models, cross-module XML ID and `_inherit` validation, multi-company `_check_company_auto`/`check_company`/`ir.rule` wiring, canonical `# WAIVER(<kind>): DEC-YYYY-NNN` annotations (`sudo`, `auth-review`, `csrf-review`, `sql-review`, `multi-company-exempt`, `check-company-exempt`, `side-effect-dep` backed by `docs/02_specs/<target_unit>/decisions.jsonl`), `.po`/`.pot` checks, `AC-XX` spec traceability, and deterministic LOC plus low-level Python/OWL limits. Reviewers should skip those and focus on the architectural, security, and behavioral standards below.

## 1. OCA Module Architecture & Boundaries

- **Single responsibility**: Put reusable domain capabilities under `02_modules/apps/` and project glue or overrides under `02_modules/custom/`. Do not pack unrelated models or views into one module.
- **Extension cleanliness**: When you inherit existing Odoo models (`_inherit`), keep overrides minimal, preserve the `super()` return contract, and extract cohesive private helpers (`_prepare_*`, `_compute_*`, `_check_*`).
- **XML & ID naming**: Prefix XML record IDs by model and type (`<model_name>_view_<type>` per `XML-LAYOUT-009`, `<module>_action_<model>`, `rule_<model>_company`). Keep views, menus, data, and security in separate `views/`, `data/`, and `security/` folders.
- **Upgrade safety**: Schema changes and SQL constraints must survive both a clean install (`-i`) and a module upgrade (`-u`) without manual steps. Use the series' constraint API: `models.Constraint` / `models.Index` from 19.0, `_sql_constraints` before that.

## 2. Security, Access Control & Multi-Company Isolation

- **Least-privilege ACLs**: In `security/ir.model.access.csv`, grant only the `perm_read`/`perm_write`/`perm_create`/`perm_unlink` rights each group needs. Use separate user and manager/system groups when changes are privileged.
- **Record rules (`ir.rule`)**: Models with per-user ownership or multiple companies must enforce explicit `ir.rule` domains (using `company_ids` for multi-company). UI filters alone are not enough.
- **Multi-company safety**: Models with `company_id` must set `_check_company_auto = True` and `check_company=True` on company-dependent relational fields (`Many2one`, `One2many`, `Many2many`).
- **Safe `sudo()` & RPC boundaries**: Every `sudo()` requires a waiver tag (`# WAIVER(sudo): DEC-YYYY-NNN` under `CODE-COMMENT-001`; legacy `# sudo:` permitted strictly until `T-005` cutover), must wrap the smallest possible operation, and only run after checking the user's permissions or ownership. Internal helper methods must start with `_` (or carry `@api.private` from 19.0) so they cannot be called over RPC.
- **Controllers & routes**: Public and portal routes must justify their `auth=` value, check record ownership, avoid unescaped HTML, and keep CSRF protection on unless stateless signed tokens are required. Use the series' JSON route type (`type="jsonrpc"` from 19.0, `type="json"` before).

## 3. ORM & Performance (Version-Aware)

- **Batch-first methods**: Methods decorated with `@api.model_create_multi`, plus `write`, `unlink`, and `@api.depends` compute methods, must handle multi-record recordsets. Do not call `self.ensure_one()` in them unless the action is strictly single-record (for example, button wizards).
- **Avoid N+1 queries**: Do not call `search()` or `browse()` inside `for record in self:` loops. Prefetch with `mapped()`, the series' grouping API, or one batched `search()` instead.
- **Domain & SQL safety**: Build dynamic domains with the series' domain combinators, never with list concatenation (`+`). For queries the ORM cannot express cleanly, use parameterized SQL (`odoo.tools.SQL` from 17.0).
- **Translation hygiene**: Mark every user-facing string (exceptions, notifications, dynamic labels) for translation with the series' translation helper. Never put f-strings inside `_()`.
- **API by series**: Use the newest API the detected series provides:

| Concern | 16.0 | 17.0 | 18.0 | 19.0+ |
| --- | --- | --- | --- | --- |
| Domain composition | `expression.AND/OR` | `expression.AND/OR` | `expression.AND/OR` | `odoo.fields.Domain` (`&`, `\|`) |
| Raw SQL | `cr.execute(query, params)` | `odoo.tools.SQL` | `odoo.tools.SQL` | `odoo.tools.SQL` via `env.cr` |
| Aggregation | `read_group()` | `_read_group()` | `_read_group()` | `_read_group()` / `formatted_read_group()` |
| Grouping helper | — | `grouped()` | `grouped()` | `grouped()` |
| Translation | `_()` | `_()` | `self.env._()` | `self.env._()` |
| SQL constraints | `_sql_constraints` | `_sql_constraints` | `_sql_constraints` | `models.Constraint` / `models.Index` |
| List views | `<tree>` | `<tree>` | `<list>` | `<list>` |
| Conditional UI | `attrs` / `states` | inline `invisible`/`readonly` | inline | inline |
| JS unit tests | QUnit | QUnit | Hoot | Hoot |

## 4. Test Quality & Verification Evidence

- **Behavioral coverage**: Tests in `tests/test_*.py` must cover happy paths, constraint rejections (`ValidationError` or database constraint errors), computed/inverse logic, and access checks (`with_user(...)` expecting `AccessError` for unauthorized users).
- **Deterministic isolation**: Tests must not depend on external network calls, wall-clock timing, or existing demo data (`--without-demo=all`).
- **Evidence-backed review**: Every change must come with a fresh `.harness/evidence/latest-<module>.md` from local Stage 1 verification (`uv run odoo-harness verify <module>`). Stage 2 Docker install/test/upgrade (`--with-runtime`) and acceptance evidence run after Stage 1 passes, as configured in `harness/config.yaml` (`stage2`), through `ci-stage2-runtime.yml` and the Stage 2 server. The Docker image tag must match the detected series.

## 5. Pure Core / Thin Orchestrator & LOC Budgets (Python + OWL)

- **Layered addon layout**:
  - Put deterministic, pure business logic under `domain/` (Python without `odoo`, I/O, or wall-clock calls) and `static/src/domain/` (JS without `@odoo/owl`, DOM, `fetch`, or `Date.now()`).
  - Keep `models/`, `controllers/`, `static/src/components/`, and `static/src/views/` as thin orchestrators.
  - Isolate high-risk wrappers (`.sudo()`, parameterized `cr.execute()`, raw `rpc`/`fetch`) inside `primitives/` or `static/src/services/`.
- **Low-level thresholds** (enforced by `.ruff.toml`, `eslint.config.cjs`, `code_org.py`, and `loc_budget.py`):
  - Python and JS/OWL functions ≤ 60 SLOC, cyclomatic complexity ≤ 10, nesting depth ≤ 3, business params ≤ 3, classes ≤ 300 SLOC; at most 1 Python base class and 1 OWL Component per file.
  - LOC limits track `loc_limits.source_extensions` (`.py`, `.js`) and exclude tests, formal specs, lockfiles, migrations, deletions, and `.xml`/`.scss`/`.json`/`.yaml` assets:

| Unit | Soft limit | Hard limit |
| --- | --- | --- |
| File | 500 SLOC | 1,000 SLOC |
| Commit *(interactive; FSM `W` uses `PR` / `Feature addon` caps)* | 250 LOC | 500 LOC |
| PR | 400 LOC | 1,000 LOC |
| Feature addon | 2,500 SLOC | 4,000 SLOC |

  - Reverse rule: once Source SLOC ≥ 50, Test SLOC / Source SLOC must be ≥ 0.8.
