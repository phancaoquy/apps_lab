# `apps_lab` — Odoo 19.0 Coding Agent Harness (Community / Enterprise)

## Workspace Map

- `01_base/` — Upstream Odoo **19.0 Community** (`origin/19.0`). **READ-ONLY** source of truth for ORM, views, XML IDs, and security groups. Never edit or commit files here.
- `01_enterprise/` — Optional upstream Odoo **19.0 Enterprise** addons (gitignored, enabled when `harness/config.yaml` `odoo.edition: enterprise` or `ODOO_EDITION=enterprise`). **READ-ONLY** when present.
- `02_modules/apps/` — Reusable greenfield OCA-compliant product modules (must never depend on `02_modules/custom/`).
- `02_modules/custom/` — Project-specific customization modules.
- `specs/` — Deterministic module specifications (`specs/<module>.md`) with `AC-XX` acceptance criteria traced to tests and optional BA artifacts (`specs/<module>/` + `APPROVED.lock`).
- `project/` — Deterministic Project State (`features.json`, `tasks.json`, append-only `timeline.jsonl`, generated `CURRENT_STATUS.md`, `ROADMAP.md`) validated by `check-state`.
- `docs/` — Structured pipeline (`00_raw_inputs/` **READ-ONLY** human inputs, `01_requirements/`, `02_specs/`, `03_resources/`, `04_workflows/`), ADRs (`docs/adr/ADR-XXXX-*.md`), and `docs/GLOSSARY.md`.
- `harness/` — Foundation config (`harness/config.yaml`), static checkers, compressed Odoo 19 core/enterprise index (`harness/data/`), OCA scaffolder, state engine, runtime runner, and Antigravity hooks.
- `docker/` — Hardened dev/test (`odoo:19.0` + `docker/docker-compose.enterprise.yml` overlay) and production Compose configs plus `backup.sh` / `upgrade.sh` / `rollback.sh`.
- `.github/workflows/` — Stage 1 CI (`ci-stage1.yml`), manual Stage 2 Docker runtime (`ci-stage2-runtime.yml`), and gated production CD (`cd-deploy.yml`).
- `.agents/` — Skills (`odoo-19.0`, `odoo-auto-develop`, `ba-*`, `code-review`, `dyl-review`, `thermo-nuclear-*`, `blast-radius`) and lifecycle guardrails (`hooks.json`).
- `.harness/evidence/` — Machine-generated verification bundles (`.json` + `latest-<module>.md`).

## Non-Negotiable Rules

1. **Deterministic gates over prose**: Formatting, imports, OCA 19.0 manifest/lint/PO rules, XML `<list>`/`t-out` rules, cross-module XML ID & `_inherit` validation, multi-company guards, edition/architecture/slop checks, BA openness/freeze gates, spec `AC-XX` traceability, Odoo 19 API checks, and tiered LOC + low-level Python/OWL organization limits are enforced automatically by `odoo-harness`, `.ruff.toml`, `eslint.config.cjs`, and `.agents/hooks.json`. Fix reported failures rather than bypassing hooks (`--no-verify` is blocked).
2. **Ground in `01_base/` (and `01_enterprise/` if Enterprise) before coding**: Inspect the real Odoo 19 model/view/security XML instead of guessing field names or inheritance targets.
3. **BA -> Coding handoff boundary**: Before implementing a new module that uses BA artifacts, `specs/<module>.md` / `docs/01_requirements/` must have **0 unresolved `[OQ]` / `TBD` items** (`BA-OQ-001`), valid Swimlane SVG/PUML diagrams when required, and a valid `specs/<module>/APPROVED.lock` SHA-256 lock checked by `check-ba`.
4. **Never claim done without evidence**: Local development is only complete after `uv run odoo-harness verify <module>` (or `verify-changed`) and `uv run odoo-harness check-state` pass Stage 1 and write `.harness/evidence/latest-<module>.md`. Stage 2 Docker runtime (`--with-runtime` / `test`) runs via `ci-stage2-runtime.yml` (`workflow_dispatch`) and on the deploy server.

## Mandatory Harness Commands

- Check environment readiness (supports `--json`):
  `uv run odoo-harness doctor`
- Scaffold a new OCA 19.0 module (supports `--dry-run`, `--with-owl`):
  `uv run odoo-harness scaffold <name> --tier <apps|custom> --summary "<summary>" --depends base,... [--with-owl]`
- Check commit, PR, or feature LOC budgets (`--mode commit|pr|feature`, supports `--allow-exception`, `--json`):
  `uv run odoo-harness check-loc --mode <commit|pr|feature> [--staged] [--base <ref>]`
- Validate spec schema and `AC-XX` test traceability (`specs/<name>.md`):
  `uv run odoo-harness check-spec <name>`
- Validate BA artifacts, diagrams, open questions (`BA-OQ-001`), and `APPROVED.lock`:
  `uv run odoo-harness check-ba <name>` / `uv run odoo-harness guard-freeze`
- Run Stage 1 static OCA 19.0 gates (`--fix` auto-formats Python & XML, `--json` supported):
  `uv run odoo-harness lint 02_modules/<tier>/<name> [--fix]`
- Run Stage 1 verification locally (or only git-changed modules) and emit `.harness/evidence/latest-<name>.md`:
  `uv run odoo-harness verify <name>` / `uv run odoo-harness verify-changed`
- Run Stage 2 Docker Odoo 19 runtime install + `--test-enable` + upgrade (CI / deploy server):
  `uv run odoo-harness verify <name> --with-runtime` (or `uv run odoo-harness test <name>`)
- Inspect/render deterministic project state & unblocked tasks:
  `uv run odoo-harness status` / `uv run odoo-harness task next` / `uv run odoo-harness render-status`
- Validate deterministic project state (`features.json`, `tasks.json`, `timeline.jsonl`, `docs/adr/`):
  `uv run odoo-harness check-state`
- Manage tasks & decisions:
  `uv run odoo-harness task <add|start|done> ...` / `uv run odoo-harness adr new "<title>"` / `uv run odoo-harness log "<summary>"`
- Rebuild the compressed Odoo 19.0 core (and Enterprise if present) reference index:
  `uv run odoo-harness build-index`

## Autonomous Workflow & Ratchet

- Use the `odoo-auto-develop` skill for greenfield module creation (`Ground -> Scaffold -> Implement + Tests -> Verify Loop -> Cold Review -> Ratchet`).
- Judgment-level review criteria live in [CODING_STANDARDS.md](CODING_STANDARDS.md).
- Every repeatable bug caught during verification or review must be ratcheted into `harness/checks/odoo19_structural.py` with a corresponding test in `tests_harness/`.
