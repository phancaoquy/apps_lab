# Project Harness Progress & Stage 1 → Stage 2 → Stage 3 Review

- **Updated:** 2026-12-08
- **Target:** Closure review for **Stage 1** before transitioning to **Stage 2 (Runtime & Harden)** and **Stage 3 (Multi-Agent / Paseo Orchestration)**
- **Authority References:** [`docs/README.md`](../../README.md), [`docs/WORKFLOW.md`](../../WORKFLOW.md), [`docs/HARNESS_FREEZE_AUDIT_SPEC.md`](../../HARNESS_FREEZE_AUDIT_SPEC.md), [`harness/config.yaml`](../../../harness/config.yaml)

---

## 1. Executive Summary by Stage

| Stage | Scope | Code / Config Readiness | Live Closure Status | Key Blockers Remaining |
|---|---|---|---|---|
| **Stage 1** | Static Analysis, Multi-Version Standards Hub, BA/Spec/Memory Governance, Multi-Project CLI & Docs `00..06` | **Complete (Code & 77 unit/contract tests PASS)** | **Pending Human Closure** | 1) Remove 3 temp test addons in `02_modules/` (or register)<br>2) Human sign-off: `approve adr ADR-0001` + `approve harness` |
| **Stage 2** | Docker Runtime (`-i` / `--test-enable` / `-u`), Playwright Acceptance Evidence, Streams `T4` & `T5` (`#Harden`), Deploy/Rollback | **Scaffolded** (`docker/`, `ci-stage2-runtime.yml`, `cd-deploy.yml`, `harness/runner.py`, `config.yaml`) | **Pending Execution** | Requires Linux Docker host (`odoo-stage2` runner) & sandbox VM for Streams `T4.1–T4.4`, `T5.1–T5.4`, then `HARNESS_LOCK.sha256` |
| **Stage 3** | Outer-Loop Multi-Agent Orchestration (Paseo / `git-worktree` fleet, automated cross-project batch runs) | **Foundation Ready** (`outer_loop` config stub, `harness/projects.py` registry/sync, `search_index.py`, `context_packer.py`) | **Planned (`enabled: false`)** | Paseo host/workspace adapter, worktree scheduler (`max_parallel_agents`), and CI/Stage-2 gate before Stage 3 activation |

---

## 2. Stage 1 Criteria Checklist (Pre-Closure Review)

### A. Architecture, Workspace & Documentation Pipeline (`00..06`)
- [x] **Unified `01_base/{community,enterprise}`**: Read-only upstream reference with `ODOO_EDITION` / `config.yaml` switching and `ODOO19-ED-001` Enterprise leak block ([`harness/config.py`](../../../harness/config.py)).
- [x] **Two-Tier Addon Isolation**: `02_modules/apps/` vs `02_modules/custom/` with cross-tier dependency ban (`ODOO19-ARCH-001`) and raw SQL boundary (`ODOO19-ARCH-002`).
- [x] **Unified `docs/` Input → Output Pipeline (`00..06`)**:
  - `docs/00_raw_inputs/` (enforced read-only) → `docs/01_requirements/` → `docs/02_specs/` → `docs/03_adr/` → `docs/04_plans/` → `docs/05_workflows/` → `docs/06_project/`
  - Path resolvers in `harness/config.py` support canonical paths plus legacy fallback (`specs/`, `project/`, `docs/adr/`, `docs/plans/`, `docs/04_workflows/`).

### B. Multi-Version Standards & Automated Sync
- [x] **Additive Multi-Version Profiles**: Pre-created `harness/standards/versions/{16.0,17.0,18.0,19.0,20.0}/` (`profile.yaml`, `sources.yaml`, `references/`) — adding new versions never deletes older ones ([`harness/standards/`](../../../harness/standards/README.md)).
- [x] **Auto-Detection (`detect-version`)**: Detects Odoo version (`19.0`), OWL version (`2.8.4`), JS test runner (`hoot`), and edition from `01_base`, Compose, manifests, and config ([`detector.py`](../../../harness/standards/detector.py)).
- [x] **Reference Crawler & Probe (`sync-standards`)**: Crawls official Odoo docs + OCA standards and probes `01_base` core APIs (`odoo/orm/*.py`, `odoo/http.py`, `ir_cron.py`, `res_users.py`, `addons/web/`) to update deterministic profiles, `config.yaml`, and `.pylintrc-mandatory` ([`sync.py`](../../../harness/standards/sync.py)).

### C. Deterministic Static Gates (`verify`, `lint`, `check-loc`, `premerge`)
- [x] **Toolchains**: Ruff (complexity `<=10`, args `<=4`, branches `<=10`, statements `<=35`, `TID251`, `S`), `pylint-odoo` (`.pylintrc-mandatory`), `oca-checks-odoo-module`, `oca-checks-po`, Prettier, ESLint v9 (version-aware via `ODOO_VERSION`, `@odoo/hoot` + `odoo-module` tag).
- [x] **43+ Structural Rules (`odoo19_structural.py`) + 18 Code Org/LOC Rules (`code_org.py`, `loc_budget.py`)**:
  - Security & Multi-Company: `ODOO19-SEC-001..005`, `ODOO19-MC-001..003`.
  - XML / Views / QWeb / OWL: `ODOO19-XML-001..011` (`<tree>`, `view_mode=tree`, `numbercall`, XML `groups_id`, `t-esc`, `t-raw`, `attrs`/`states`, cross-module XML IDs), `ODOO19-OWL-001` (`t-key` required in `t-foreach`), `ODOO19-ASSET-001` (`web.assets_qunit`).
  - Python / ORM / Performance: `ODOO19-PY-001..011` (`_sql_constraints`, Python `groups_id`, `name_get`, `_cr`, `cr.commit`, `odoo.osv`, `read_group`, `type="json"`, `check_access_rights`, raw x2many tuples, `@api.model_create_multi`), `ODOO19-PERF-001` (N+1 warning in `for ... in self:`).
  - JS / OWL Organization: `CODE-ORG-JS-001..007` (1 Component/file, `static template`, pure `static/src/domain/`, thin `components/`/`views/`, no `odoo.define()`, no `QUnit` on Odoo ≥18).
  - Tiered LOC Budgets & Test Ratio (`Test/Source >= 0.8`).

### D. Search, Context & Multi-Project Portability
- [x] **SQLite FTS5 Search Index + Context Packer**: `odoo-harness build-index` (19,977 base files / 53,909 symbols), `search`, and `context <module>` ([`search_index.py`](../../../harness/search_index.py), [`context_packer.py`](../../../harness/context_packer.py)).
- [x] **3-Way Safe Installer & Multi-Project Manager**: `install` / `update` (auto-detects consumer repo Odoo version), plus central `project {register,remove,list,sync}` tracking multiple Odoo repos ([`installer.py`](../../../harness/installer.py), [`projects.py`](../../../harness/projects.py)).

### E. Governance, Hooks & Audit (`T1`–`T3`)
- [x] **BA & AC Quality Gates**: `BA-OQ-001` (`0` unresolved `[OQ]`/`TBD`), work-kind diagram tiering (`BA-DIAG-001/002`), `AC-LINT-001..005`, `SPEC-SCHEMA-001/002`, `SPEC-TRACE-001`.
- [x] **Memory Integrity & Human HITL Locks**: Hash-chained `docs/06_project/approvals.jsonl` & `timeline.jsonl`, human-only `odoo-harness approve` blocked from agents by `.agents/hooks.json` (`pre_tool_guard.py`), `classify` T0–T3 risk router.
- [x] **Freeze Audit Streams `T1`–`T3` (`T1.1–T3.4`)**: Marked `READY_FOR_REVIEW` in `docs/HARNESS_FREEZE_AUDIT_SPEC.md`; pending human sign-off.

### F. Stage 1 Closure Blockers (Action Required Before Closing Stage 1)
- [ ] **Clean temporary test addons in `02_modules/`** (`base_account_budget`, `base_accounting_kit`, `gm_account`) — or register them in `docs/06_project/features.json` if keeping them (`STATE-FEAT-002`).
- [ ] **Human re-approval for moved `ADR-0001` (`docs/adr/` → `docs/03_adr/`) and updated harness files:**
  ```powershell
  uv run odoo-harness approve adr ADR-0001 --force
  uv run odoo-harness approve harness
  ```
- [ ] **Final green confirmation after approval:**
  ```powershell
  uv run odoo-harness check-state
  uv run odoo-harness premerge
  ```
- [ ] **GitHub Branch Protection**: Confirm required status check (`stage1` from `.github/workflows/ci-stage1.yml`) is enabled in GitHub repository settings (cannot be verified from local repo files).

---

## 3. Stage 2 Criteria (Docker Runtime, Acceptance & Infrastructure Hardening)

| Criterion | Current Asset | Remaining Work for Stage 2 Closure |
|---|---|---|
| **Docker Dev/Test + Enterprise Overlay** | [`docker/docker-compose.yml`](../../../docker/docker-compose.yml), [`docker-compose.enterprise.yml`](../../../docker/docker-compose.enterprise.yml), [`harness/runner.py`](../../../harness/runner.py) (`--with-runtime`) | Verify `docker compose` runtime test execution (`-i`, `--test-enable`, `-u`) on active Linux/Windows Docker daemon (`stage2.enabled` currently `false` in `config.yaml`) |
| **CI Stage 2 Workflow (`T4`)** | [`.github/workflows/ci-stage2-runtime.yml`](../../../.github/workflows/ci-stage2-runtime.yml) | Provision `self-hosted` / `odoo-stage2` runner if used, execute Stream `T4.1`–`T4.4` (DB teardown, run idempotency diff, golden-fixture sabotage, Playwright Feature Map screenshots/video) |
| **Production Hardening (`T5` & CD)** | [`.github/workflows/cd-deploy.yml`](../../../.github/workflows/cd-deploy.yml), [`docker/docker-compose.prod.yml`](../../../docker/docker-compose.prod.yml) | Create sandbox VM/container and execute `T5.1`–`T5.4` (policy bundle review, dead-man's switch `<30s`, convergence idempotency, external port probes) + configure CD environment secrets |
| **Cryptographic Freeze Lock (`LOCK`)** | [`harness/checks/freeze_lock.py`](../../../harness/checks/freeze_lock.py) | Generate `HARNESS_LOCK.sha256` after human sign-off of `T1.1`–`T5.4` and verify `odoo-harness guard-freeze --strict-lock` |

---

## 4. Stage 3 Criteria (Multi-Agent Orchestration / Paseo Outer Loop)

| Criterion | Current Foundation | Planned Deliverables for Stage 3 |
|---|---|---|
| **Outer-Loop Policy Config** | `harness/config.yaml` (`outer_loop.enabled: false`, `isolation_mode: "git-worktree"`, `max_parallel_agents: 10`) | Enable outer-loop orchestration only after Stage 1 + Stage 2 determinism are signed off |
| **Isolated Agent Worktrees** | `runner.py` worktree-aware `_tool_root()` | Automate parallel per-slice worktree creation, agent dispatch (via Paseo / workflow runner), verification collection, and clean merge queue |
| **Multi-Project Fleet Orchestration** | `harness/projects.py` (`register`, `list`, `sync` across Odoo `16.0..20.0+` repos) | Add cross-project batch `premerge` / `verify` status aggregation & automated PR sync across registered consumer repos |
| **Stage 1 Closure Gate Met** | 77 tests passing (unit/contract); pending human `approve` + temp addon cleanup | Transition once `premerge` exits `0` on clean working tree |
