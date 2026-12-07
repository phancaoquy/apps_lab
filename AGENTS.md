# `apps_lab` — Odoo 19.0 Community Coding Agent Harness

## Workspace Map

- `01_base/` — Upstream Odoo **19.0 Community** (`origin/19.0`). **READ-ONLY** source of truth for ORM, views, XML IDs, and security groups. Never edit or commit files here.
- `02_modules/apps/` — Reusable greenfield OCA-compliant product modules.
- `02_modules/custom/` — Project-specific customization modules.
- `harness/` — Deterministic static checkers, OCA scaffolder, runtime test runner, and Antigravity lifecycle hooks.
- `docker/` — Docker Compose runtime (`odoo:19.0` + `postgres:16-alpine` tmpfs test DB).
- `.agents/` — Skills (`odoo-19.0`, `odoo-auto-develop`, `odoo-test-writer`, `code-review`, etc.) and lifecycle guardrails (`hooks.json`).
- `.harness/evidence/` — Machine-generated verification bundles (`.json` + `latest-<module>.md`).

## Non-Negotiable Rules

1. **Deterministic gates over prose**: Formatting, imports, OCA 19.0 manifest/lint rules, XML `<list>`/`t-out` rules, and Odoo 19 API checks are enforced automatically by `odoo-harness` and `.agents/hooks.json`. Fix reported failures rather than bypassing hooks (`--no-verify` is blocked).
2. **Ground in `01_base/` before coding**: Inspect the real Odoo 19 model/view/security XML in `01_base/` instead of guessing field names or inheritance targets.
3. **Never claim done without evidence**: Local development is only complete after `uv run odoo-harness verify <module>` passes Stage 1 and writes `.harness/evidence/latest-<module>.md`. Stage 2 Docker runtime (`--with-runtime` / `test`) runs on the deploy server.

## Mandatory Harness Commands

- Check environment readiness:
  `uv run odoo-harness doctor`
- Scaffold a new OCA 19.0 module:
  `uv run odoo-harness scaffold <name> --tier <apps|custom> --summary "<summary>" --depends base,...`
- Run Stage 1 static OCA 19.0 gates (`--fix` auto-formats Python & XML):
  `uv run odoo-harness lint 02_modules/<tier>/<name> [--fix]`
- Run Stage 1 verification locally and emit `.harness/evidence/latest-<name>.md`:
  `uv run odoo-harness verify <name>`
- Run Stage 2 Docker Odoo 19 runtime install + `--test-enable` + upgrade (deploy server only):
  `uv run odoo-harness verify <name> --with-runtime` (or `uv run odoo-harness test <name>`)

## Autonomous Workflow & Ratchet

- Use the `odoo-auto-develop` skill for greenfield module creation (`Ground -> Scaffold -> Implement + Tests -> Verify Loop -> Cold Review -> Ratchet`).
- Judgment-level review criteria live in [CODING_STANDARDS.md](CODING_STANDARDS.md).
- Every repeatable bug caught during verification or review must be ratcheted into `harness/checks/odoo19_structural.py` with a corresponding test in `tests_harness/`.
