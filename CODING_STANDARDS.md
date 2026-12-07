# Coding Standards — Odoo 19.0 Community (OCA Standard)

> **Scope**: Mechanical rules (PEP 8/Ruff formatting, isort section ordering, manifest keys/versions/load order, `pylint-odoo` mandatory checks, `<list>` instead of `<tree>`, no `attrs`/`states`/`t-raw`/`_sql_constraints`/`groups_id`/`_cr`/`odoo.osv`/`read_group()`/`type="json"`/`check_access_rights()`, ACL presence for concrete & transient models, cross-module XML ID & `_inherit` validation, multi-company `_check_company_auto`/`check_company`/`ir.rule` wiring, `# sudo:`/`# auth-review:`/`# csrf-review:` annotations, `.po`/`.pot` checks, and `AC-XX` spec traceability) are enforced deterministically by `uv run odoo-harness lint` / `verify`. Reviewers should skip those and focus on the architectural, security, and behavioral standards below.

## 1. OCA Module Architecture & Boundaries

- **Single responsibility**: Split reusable domain capabilities under `02_modules/apps/` and project glue/overrides under `02_modules/custom/`. Avoid bloating one module with unrelated models or views.
- **Extension cleanliness**: When inheriting existing Odoo models (`_inherit`), keep overrides minimal, preserve `super()` return contracts, and extract cohesive private helpers (`_prepare_*`, `_compute_*`, `_check_*`).
- **XML & ID naming**: Prefix XML record IDs with the module name or model prefix (`<module>_view_<model>_form`, `<module>_action_<model>`, `rule_<model>_company`). Separate views, menus, data, and security cleanly across `views/`, `data/`, and `security/`.
- **Upgrade safety**: Schema changes and `models.Constraint` definitions must survive both clean install (`-i`) and module upgrade (`-u`) without manual intervention.

## 2. Security, Access Control & Multi-Company Isolation

- **Least-privilege ACLs**: Grant only necessary `perm_read`/`perm_write`/`perm_create`/`perm_unlink` in `security/ir.model.access.csv`; separate user vs manager/system groups when mutations are privileged.
- **Record rules (`ir.rule`)**: Multi-user ownership or multi-company models must enforce explicit `ir.rule` domains (using `company_ids` for multi-company) rather than relying solely on UI filters.
- **Multi-company safety**: Models with `company_id` must set `_check_company_auto = True` and `check_company=True` on company-dependent relational fields (`Many2one`, `One2many`, `Many2many`).
- **Safe `sudo()` & RPC boundaries**: Even with a `# sudo:` comment, `sudo()` must wrap the narrowest possible operation after validating user permissions/ownership. Internal helper methods must start with `_` or carry `@api.private` so they are not RPC-callable.
- **Controllers & routes**: Public/portal routes must explicitly justify `auth=`, validate record ownership, avoid unescaped HTML, and keep CSRF protection enabled unless stateless signed tokens are required.

## 3. Odoo 19 ORM & Performance

- **Batch-first methods**: Methods decorated with `@api.model_create_multi`, `write`, `unlink`, and `@api.depends` compute methods must handle multi-record recordsets without `self.ensure_one()` unless strictly single-record actions (e.g., button wizards).
- **Avoid N+1 queries**: Prefetch via `mapped()`, `grouped()`, `_read_group()` / `formatted_read_group()`, or batch `search()` instead of issuing `search()`/`browse()` inside `for record in self:` loops.
- **Domain & SQL safety**: Compose dynamic domains using `odoo.fields.Domain` (`&`, `|`) rather than list concatenation (`+`), and use `odoo.tools.SQL` for any query that cannot be expressed cleanly via the ORM.
- **Translation hygiene**: Mark all user-facing strings (exceptions, notifications, dynamic labels) with `self.env._("...")` (no f-strings inside `_()`).

## 4. Test Quality & Verification Evidence

- **Behavioral coverage**: Tests in `tests/test_*.py` must cover happy paths, constraint rejections (`ValidationError` / database constraint), computed/inverse logic, and security access checks (`with_user(...)` expecting `AccessError` for unauthorized users).
- **Deterministic isolation**: Tests must not depend on external network calls, wall-clock flakiness, or pre-existing demo data (`--without-demo=all`).
- **Evidence-backed review**: Every change must include a fresh `.harness/evidence/latest-<module>.md` from local Stage 1 verification (`uv run odoo-harness verify <module>`); Stage 2 Docker install/test/upgrade evidence (`--with-runtime`) is generated automatically on PRs (`ci-stage2-runtime.yml`) and on the deploy server.
