<!-- HARNESS:BEGIN -->
# `apps_lab` — Odoo 19.0 Coding Agent Harness (Community / Enterprise)

Start with the requested outcome and inspect [`docs/README.md`](docs/README.md) (Repository Map) and [`docs/WORKFLOW.md`](docs/WORKFLOW.md) (Authority, Scope, Missing Capabilities, 4 Enforcement Levels).

## Workspace Map

- `01_base/community/` — Upstream Odoo **19.0 Community** (**READ-ONLY**, gitignored). Source of truth for ORM, views, XML IDs, and security groups. Never edit or commit files here.
- `01_base/enterprise/` — Optional upstream Odoo **19.0 Enterprise** addons (**READ-ONLY**, gitignored, enabled when `harness/config.yaml` `odoo.edition: enterprise` or `ODOO_EDITION=enterprise`).
- `02_modules/apps/` — Reusable greenfield OCA-compliant product modules (must never depend on `02_modules/custom/`).
- `02_modules/custom/` — Project-specific customization modules.
- `docs/` — Unified **Input → Output** documentation & state pipeline (`00_raw_inputs/` **READ-ONLY** → `01_requirements/` → `02_specs/` → `03_adr/` → `04_plans/` → `05_workflows/` → `06_project/`), repository map (`docs/README.md`), authority workflow (`docs/WORKFLOW.md`), invariant pattern (`docs/patterns/encoding-invariants.md`), and `GLOSSARY.md`.
- `harness/` — Foundation config (`harness/config.yaml`), version-generic standards hub (`harness/standards/versions/{16.0..20.0}/`), multi-project manager (`projects.py`), static checkers, compressed index (`harness/data/`), SQLite FTS5 search (`search_index.py`), context packer (`context_packer.py`), version-aware installer/updater (`installer.py`), scaffolder, state engine, and Antigravity hooks.
- `scripts/` — Safe cross-platform installer/updater (`install-harness.ps1`, `install-harness.sh`, `harness-install-files.txt`).
- `docker/` — Hardened dev/test (`odoo:19.0` + `docker/docker-compose.enterprise.yml` overlay) and production Compose configs.
- `.github/workflows/` — Stage 1 CI (`ci-stage1.yml`), manual Stage 2 Docker runtime (`ci-stage2-runtime.yml`), and gated production CD (`cd-deploy.yml`).
- `.agents/` — Curated Odoo, BA, and review skills plus explicit-only meta-skills (`encode-invariant`, `improve-harness`) and lifecycle guardrails (`hooks.json`).
- `.harness/evidence/` — Machine-generated verification bundles (`.json` + `latest-<module>.md`).

## Non-Negotiable Rules

1. **Authority & Scope (`docs/WORKFLOW.md`)**: Inspection does not authorize edits, starting services, or changing policy. Code conventions and configurable defaults are not authority for missing product policy. Only invoke Harness meta-skills (`encode-invariant`, `improve-harness`) when explicitly requested.
2. **Deterministic gates over prose**: Formatting, imports, OCA 19.0 manifest/lint/PO rules, XML `<list>`/`t-out` rules, cross-module XML ID & `_inherit` validation, multi-company guards, edition/architecture/slop checks, BA openness/freeze gates, spec `AC-XX` traceability, Odoo 19 API checks, and tiered LOC + low-level Python/OWL limits are enforced automatically by `odoo-harness`, `.ruff.toml`, `eslint.config.cjs`, and `.agents/hooks.json`. Never bypass hooks (`--no-verify` is blocked).
3. **Ground in `01_base/community/` (and `01_base/enterprise/` if Enterprise) before coding**: Inspect the real Odoo 19 model/view/security XML instead of guessing field names or inheritance targets.
4. **BA -> Coding handoff boundary & HITL nodes**: Before implementing a module, `docs/02_specs/<module>.md` / `docs/01_requirements/` must have **0 unresolved `[OQ]` / `TBD` items** (`BA-OQ-001`) and pass `check-ac`. `APPROVED.lock` hashes requirements, specs, and diagrams, and can only be signed by a human via `odoo-harness approve`. HITL nodes: `HITL-1:spec` -> `HITL-2:arch_design` -> `HITL-3:code_core` -> `HITL-4:acceptance` -> `HITL-5:release`.
5. **Never claim done without evidence**: Local development is only complete after `uv run odoo-harness verify <module>` (or `verify-changed`) and `uv run odoo-harness check-state` pass Stage 1 and write `.harness/evidence/latest-<module>.md`. Stage 2 Docker runtime runs on CI / the deploy server after Stage 1 passes.

## Mandatory Harness Commands

- Unified pre-merge gate (mirrors Stage 1 CI locally):
  `uv run odoo-harness premerge [--pr-base <ref>] [--json]`
- Check environment readiness (supports `--json`):
  `uv run odoo-harness doctor`
- Scaffold a new OCA 19.0 module (`--dry-run`, `--with-owl`, `--kind`):
  `uv run odoo-harness scaffold <name> --tier <apps|custom> --summary "<summary>" --depends base,... [--with-owl]`
- Search Odoo 19 core, modules, specs & ADRs via SQLite FTS5 / pack 1-shot context:
  `uv run odoo-harness search "<query>" [--scope all|base|modules|docs] [--limit 10]`
  `uv run odoo-harness context <module_name> [--json]`
- Validate BA, AC quality, risk tier, spec, memory & freeze guards:
  `uv run odoo-harness check-ba <name>` / `check-ac <name>` / `check-spec <name>` / `classify [<name>]` / `check-memory` / `guard-freeze`
- Human-only approval & hash lock signing (blocked for agents):
  `uv run odoo-harness approve <spec|architecture|design|adr|feature|task|harness> [<target>] [--by <github_user>]`
- Run Stage 1 lint, verify, LOC budget & Docker Stage 2 tests:
  `uv run odoo-harness lint 02_modules/<tier>/<name> [--fix]` / `verify <name>` / `verify-changed` / `check-loc --mode <commit|pr|feature>` / `test <name>`
- Project state, ADRs, index & safe consumer repo install/update:
  `uv run odoo-harness status` / `task next` / `check-state` / `render-status` / `adr new "<title>"` / `log "<summary>"` / `build-index` / `install <dir>` / `update <dir>`
- Multi-version standards sync & central multi-project management:
  `uv run odoo-harness detect-version [--target <dir>]` / `sync-standards [--version auto|19.0] [--offline] [--apply]` / `project list` / `project register <name> <path>` / `project sync [--all]`

## Autonomous Workflow & Ratchet

- Use `odoo-auto-develop` for greenfield modules (`Ground -> Scaffold -> Implement + Tests -> Verify Loop -> Cold Review -> Ratchet`).
- Judgment criteria live in [CODING_STANDARDS.md](CODING_STANDARDS.md); repeatable invariant encoding follows [docs/patterns/encoding-invariants.md](docs/patterns/encoding-invariants.md).
<!-- HARNESS:END -->
