# Repository Map — `apps_lab`

`apps_lab` is a deterministic, version-generic **Odoo (Community / Enterprise) Coding Agent Harness** and OCA module workspace (active version auto-detected from `01_base/`).

## Authoritative Sources

| Surface | Path | Ownership / Mutability |
| --- | --- | --- |
| Agent entrypoint | [`AGENTS.md`](../AGENTS.md) | Managed (`<!-- HARNESS:BEGIN/END -->`) |
| Workflow, authority & enforcement levels | [`docs/WORKFLOW.md`](WORKFLOW.md) | Harness Core |
| Invariant encoding (Ratchet) pattern | [`docs/patterns/encoding-invariants.md`](patterns/encoding-invariants.md) | Harness Core |
| Coding & architectural standards | [`CODING_STANDARDS.md`](../CODING_STANDARDS.md) | Harness Core |
| Harness foundation & gate configuration | [`harness/config.yaml`](../harness/config.yaml) | Harness Core |
| Upstream Odoo Community core | `01_base/community/` | **READ-ONLY** (gitignored; version detected from `release.py`) |
| Optional Odoo Enterprise core | `01_base/enterprise/` | **READ-ONLY** (gitignored) |
| Reusable OCA product addons | `02_modules/apps/` | Consumer workspace |
| Project-specific customizations | `02_modules/custom/` | Consumer workspace |
| `00` Raw human requirement inputs | [`docs/00_raw_inputs/`](00_raw_inputs/README.md) | **READ-ONLY** consumer input |
| `01` Requirements & BA analysis | [`docs/01_requirements/`](01_requirements/README.md) | Consumer workspace |
| `02` Module specs, diagrams & BA locks | [`docs/02_specs/`](02_specs/README.md) (`templates/` Harness Core) | Consumer workspace |
| `03` Architecture Decision Records | [`docs/03_adr/`](03_adr/README.md) | Consumer workspace |
| `04` Active & completed execution plans | [`docs/04_plans/`](04_plans/README.md) | Consumer workspace |
| `05` Workflows & operational runbooks | [`docs/05_workflows/`](05_workflows/README.md) | Consumer workspace |
| `06` Project state, tasks & approval ledger | [`docs/06_project/`](06_project/README.md) (`features.json`, `tasks.json`, `timeline.jsonl`, `approvals.jsonl`) | State Engine |
| Reusable documentation patterns | [`docs/patterns/`](patterns/README.md) | Harness Core |
| Plan & experiment templates | [`docs/templates/`](templates/README.md) | Harness Core |
| Harness freeze audit spec & ledger (archived) | [`docs/04_plans/completed/HARNESS_FREEZE_AUDIT_SPEC.md`](04_plans/completed/HARNESS_FREEZE_AUDIT_SPEC.md) | Harness Core |
| Domain glossary | [`docs/GLOSSARY.md`](GLOSSARY.md) | Consumer workspace |
| Harness static/runtime tools & CLI | `harness/` (`cli.py`, `checks/`, `hooks/`, `standards/`, `projects.py`, `search_index.py`, `context_packer.py`, `installer.py`) | Harness Core |
| Safe installer & manifest | [`scripts/harness-install-files.txt`](../scripts/harness-install-files.txt), [`scripts/install-harness.ps1`](../scripts/install-harness.ps1), [`scripts/install-harness.sh`](../scripts/install-harness.sh) | Harness Core |
| Stage 1 & Stage 2 CI workflows | [`.github/workflows/ci-stage1.yml`](../.github/workflows/ci-stage1.yml), [`.github/workflows/ci-stage2-runtime.yml`](../.github/workflows/ci-stage2-runtime.yml) | Harness Core |

## Key Validation Entrypoints

- Unified local & CI Stage 1 check: `uv run odoo-harness premerge`
- Environment check: `uv run odoo-harness doctor`
- Core + SQLite FTS5 search index: `uv run odoo-harness build-index` / `uv run odoo-harness search "<query>"`
- Module 1-shot context brief: `uv run odoo-harness context <module>`
- Stage 1 module verification: `uv run odoo-harness verify <module>` / `uv run odoo-harness verify-changed`
- Installer / updater & multi-project sync: `uv run odoo-harness install <target>` / `uv run odoo-harness update <target>` / `uv run odoo-harness detect-version` / `uv run odoo-harness sync-standards --offline` / `uv run odoo-harness project list`
