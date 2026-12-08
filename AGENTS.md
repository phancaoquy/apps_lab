# `apps_lab` — Odoo 19.0 Community Coding Agent Harness

## Workspace Map

- `01_base/` — Upstream Odoo **19.0 Community** (`origin/19.0`). **READ-ONLY** source of truth for ORM, views, XML IDs, and security groups. Never edit or commit files here.
- `02_modules/apps/` — Reusable greenfield OCA-compliant product modules.
- `02_modules/custom/` — Project-specific customization modules.
- `specs/` — Deterministic module specifications (`specs/<module>.md`) with `AC-XX` acceptance criteria traced to tests.
- `project/` — Deterministic Project State (`features.json`, `tasks.json`, append-only `timeline.jsonl`) validated by `check-state`.
- `docs/` — Architecture Decision Records (`docs/adr/ADR-XXXX-*.md`) and domain glossary (`docs/GLOSSARY.md`).
- `harness/` — Deterministic static checkers, compressed Odoo 19 core index (`harness/data/`), OCA scaffolder, state engine, runtime runner, and Antigravity hooks.
- `docker/` — Hardened dev/test (`odoo:19.0` + Chromium + `postgres:16-alpine`) and production Compose configs plus `backup.sh` / `upgrade.sh` / `rollback.sh`.
- `.github/workflows/` — Stage 1 CI (`ci-stage1.yml`), manual Stage 2 Docker runtime (`ci-stage2-runtime.yml`), and gated production CD (`cd-deploy.yml`).
- `.agents/` — Skills (`odoo-19.0`, `odoo-auto-develop`, `odoo-test-writer`, `code-review`, etc.) and lifecycle guardrails (`hooks.json`).
- `.harness/evidence/` — Machine-generated verification bundles (`.json` + `latest-<module>.md`).

## Non-Negotiable Rules

1. **Deterministic gates over prose**: Formatting, imports, OCA 19.0 manifest/lint/PO rules, XML `<list>`/`t-out` rules, cross-module XML ID & `_inherit` validation, multi-company guards, spec `AC-XX` traceability, and Odoo 19 API checks are enforced automatically by `odoo-harness` and `.agents/hooks.json`. Fix reported failures rather than bypassing hooks (`--no-verify` is blocked).
2. **Ground in `01_base/` before coding**: Inspect the real Odoo 19 model/view/security XML in `01_base/` instead of guessing field names or inheritance targets.
3. **Never claim done without evidence**: Local development is only complete after `uv run odoo-harness verify <module>` and `uv run odoo-harness check-state` pass Stage 1 and write `.harness/evidence/latest-<module>.md`. Stage 2 Docker runtime (`--with-runtime` / `test`) runs via `ci-stage2-runtime.yml` (`workflow_dispatch`) and on the deploy server.

## Mandatory Harness Commands

- Check environment readiness:
  `uv run odoo-harness doctor`
- Scaffold a new OCA 19.0 module:
  `uv run odoo-harness scaffold <name> --tier <apps|custom> --summary "<summary>" --depends base,...`
- Validate spec schema and `AC-XX` test traceability (`specs/<name>.md`):
  `uv run odoo-harness check-spec <name>`
- Run Stage 1 static OCA 19.0 gates (`--fix` auto-formats Python & XML):
  `uv run odoo-harness lint 02_modules/<tier>/<name> [--fix]`
- Run Stage 1 verification locally and emit `.harness/evidence/latest-<name>.md`:
  `uv run odoo-harness verify <name>` (or `uv run odoo-harness verify --all`)
- Run Stage 2 Docker Odoo 19 runtime install + `--test-enable` + upgrade (CI / deploy server):
  `uv run odoo-harness verify <name> --with-runtime` (or `uv run odoo-harness test <name>`)
- Inspect project state & unblocked tasks:
  `uv run odoo-harness status` / `uv run odoo-harness task next`
- Validate deterministic project state (`features.json`, `tasks.json`, `timeline.jsonl`, `docs/adr/`):
  `uv run odoo-harness check-state`
- Manage tasks & decisions:
  `uv run odoo-harness task <add|start|done> ...` / `uv run odoo-harness adr new "<title>"` / `uv run odoo-harness log "<summary>"`
- Rebuild the compressed Odoo 19.0 core reference index from `01_base/`:
  `uv run odoo-harness build-index`

## Autonomous Workflow & Ratchet

- Use the `odoo-auto-develop` skill for greenfield module creation (`Ground -> Scaffold -> Implement + Tests -> Verify Loop -> Cold Review -> Ratchet`).
- Judgment-level review criteria live in [CODING_STANDARDS.md](CODING_STANDARDS.md).
- Every repeatable bug caught during verification or review must be ratcheted into `harness/checks/odoo19_structural.py` with a corresponding test in `tests_harness/`.
