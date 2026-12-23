# Repository Map: `apps_lab`

`apps_lab` is a deterministic, version-generic **Odoo (Community / Enterprise) Coding Agent Harness** and OCA module workspace. Active Odoo version is auto-detected from `01_base/`.

## Authoritative Sources

| Surface | Path | Ownership / Mutability |
| --- | --- | --- |
| Agent entrypoint | [`AGENTS.md`](../AGENTS.md) | Managed (`HARNESS:BEGIN/END`) |
| Workflow & authority | [`docs/WORKFLOW.md`](WORKFLOW.md) | Harness Core |
| Invariant encoding pattern | [`docs/patterns/encoding-invariants.md`](patterns/encoding-invariants.md) | Harness Core |
| Coding standards | [`CODING_STANDARDS.md`](../CODING_STANDARDS.md) | Harness Core |
| Harness foundation config | [`harness/config.yaml`](../harness/config.yaml) | Harness Core |
| Odoo Community core | `01_base/community/` | **READ-ONLY** (gitignored) |
| Odoo Enterprise core | `01_base/enterprise/` | **READ-ONLY** (gitignored, optional) |
| Reusable OCA addons | `02_modules/apps/` | Consumer workspace |
| Project customizations | `02_modules/custom/` | Consumer workspace |
| `00` Raw human inputs | [`docs/00_raw_inputs/`](00_raw_inputs/README.md) | **READ-ONLY** consumer input |
| `01` Requirements & BA | [`docs/01_requirements/`](01_requirements/README.md) | Consumer workspace |
| `02` Specs, diagrams & locks | [`docs/02_specs/`](02_specs/README.md) | Consumer (`templates/` Core) |
| `03` ADRs | [`docs/03_adr/`](03_adr/README.md) | Consumer workspace |
| `04` Execution plans | [`docs/04_plans/`](04_plans/README.md) | Consumer workspace |
| `05` Workflows & runbooks | [`docs/05_workflows/`](05_workflows/README.md) | Consumer workspace |
| `06` Project state & ledgers | [`docs/06_project/`](06_project/README.md) | State Engine |
| Doc patterns | [`docs/patterns/`](patterns/README.md) | Harness Core |
| Templates | [`docs/templates/`](templates/README.md) | Harness Core |
| Freeze audit (archived) | [`HARNESS_FREEZE_AUDIT_SPEC.md`](04_plans/completed/HARNESS_FREEZE_AUDIT_SPEC.md) | Harness Core |
| Domain glossary | [`docs/GLOSSARY.md`](GLOSSARY.md) | Consumer workspace |
| Harness CLI & tools | `harness/` (`cli.py`, `checks/`, `hooks/`, `standards/`, `projects.py`, `search_index.py`, `context_packer.py`, `installer.py`) | Harness Core |
| Installer & manifest | [`harness-install-files.txt`](../scripts/harness-install-files.txt), [`install-harness.ps1`](../scripts/install-harness.ps1), [`install-harness.sh`](../scripts/install-harness.sh) | Harness Core |
| CI workflows | [`ci-stage1.yml`](../.github/workflows/ci-stage1.yml), [`ci-stage2-runtime.yml`](../.github/workflows/ci-stage2-runtime.yml) | Harness Core |

## Key Validation Entrypoints

```powershell
uv run odoo-harness premerge                  # Unified local & CI Stage 1 gate
uv run odoo-harness doctor                    # Live toolchain readiness check
uv run odoo-harness build-index               # Build SQLite FTS5 search index
uv run odoo-harness search "<query>"          # Search core, modules, specs, ADRs
uv run odoo-harness context <module>          # Pack 1-shot module context brief
uv run odoo-harness verify <module>           # Run Stage 1 module verification
uv run odoo-harness verify-changed            # Verify changed modules only
uv run odoo-harness install <target>          # Install harness into consumer repo
uv run odoo-harness update <target>           # Update consumer repo safely
uv run odoo-harness detect-version            # Detect vendored Odoo/OWL series
uv run odoo-harness sync-standards --offline  # Refresh local standards profile
uv run odoo-harness project list              # List registered consumer repos
```
