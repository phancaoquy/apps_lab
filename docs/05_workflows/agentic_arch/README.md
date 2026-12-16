# Agentic Harness Overall Architecture (`docs/05_workflows/agentic_arch/`)

- **Root Requirements (`AADR-00` → `AADR-10`):** [`docs/01_requirements/agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md)
- **Extensions (Phase 0 / Docs / Micro-Kernel / Skills):** [`ADR-0011 (AADR-00)`](../../03_adr/ADR-0011-aadr-00-phase0-formal-verifier-plugins.md) · [`Spec AADR-00`](../../04_plans/active/aadr-00-phase0-formal-verifier-plugins.md) · [`AADR-08 Req`](../../01_requirements/aadr-08-module-technical-docs.md) · [`ADR-0002`](../../03_adr/ADR-0002-aadr-08-module-technical-docs.md)
- **Additional ADRs & Specs:** [`ADR-0010 (AADR-09)`](../../03_adr/ADR-0010-aadr-09-micro-kernel-pluggable-architecture.md) · [`Spec AADR-09`](../../04_plans/active/aadr-09-micro-kernel-plugins.md) · [`ADR-0012 (AADR-10)`](../../03_adr/ADR-0012-aadr-10-skill-governance-portability-and-odoo-i18n.md) · [`Spec AADR-10`](../../04_plans/active/aadr-10-skill-governance-and-odoo-i18n.md)
- **Pre-`T-000` Current-Codebase Auto-Synced Snapshots:** [`requirement-to-deploy-cicd-flow.mmd`](../requirement-to-deploy-cicd-flow.mmd) | [`harness-architecture-flow.mmd`](../harness-architecture-flow.mmd) *(auto-regenerated from current code by `scripts/sync_harness_diagrams.py`; canonical target architecture is exclusively diagrams `01`–`06` below)*
- **Status:** `READY_FOR_PHASE_0_AND_PHASE_B_FREEZE` (Includes Phase 0 `AADR-00`, `AADR-10` Skill Governance + optional `odoo-i18n`, Micro-Kernel `AADR-09`, **12 Core + Dynamic Plugin Schema Registry**, and 6 canonical diagrams; see [`ADVERSARIAL_REVIEW_CHANGELOG.md`](../../06_project/ADVERSARIAL_REVIEW_CHANGELOG.md))

## 0. Complete Diagrams and Strict-Subset Splits

Every topic maintains **one canonical Complete `.mmd` diagram** (`Role: complete`). Where a complete diagram exceeds compact view limits (`> 12` nodes or `> 20` edges), focused **Split views** (`Role: split`) present strict subsets (`split ⊆ complete`) without duplicating edges across splits. Detailed guard expressions, schemas, and hook specs live directly in the linked SSOT requirements and AADR plans (no separate `*_details.md` prose caches).

| Topic | Complete Diagram | Focused Split Views (`split ⊆ complete`) | Authoritative SSOT |
| --- | --- | --- | --- |
| `01` System Architecture (`L0`) | [`01_system_architecture.mmd`](01_system_architecture.mmd) | Repository Access Matrix table below | [`agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md) |
| `02` End-to-End Pipeline (`L1`) | [`02_end_to_end_pipeline.mmd`](02_end_to_end_pipeline.mmd) | *(already compact at 11 nodes / 15 edges)* | [`agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md) |
| `03` Orchestrator FSM (`L1`/`L2`) | [`03_orchestrator_fsm.mmd`](03_orchestrator_fsm.mmd) | [`03a`](03a_fsm_main_lifecycle.mmd) · [`03b`](03b_fsm_recovery_and_abort.mmd) · [`03c`](03c_fsm_tamper_containment.mmd) | [`aadr-07`](../../04_plans/active/aadr-07-idempotent-deploy-contracts-thin-fsm.md) |
| `04` Inner Loop Sequence (`L1`/`L2`) | [`04_inner_loop_sequence.mmd`](04_inner_loop_sequence.mmd) | [`04a_setup_and_fast_loop.mmd`](04a_setup_and_fast_loop.mmd) · [`04b_tool_guard_sequence.mmd`](04b_tool_guard_sequence.mmd) · [`04c_inner_loop_verification.mmd`](04c_inner_loop_verification.mmd) | [`aadr-04`](../../04_plans/active/aadr-04-atomic-exec-loop-hooks-static.md) · [`aadr-05`](../../04_plans/active/aadr-05-verification-kernel-proof-state.md) |
| `05` Contract Lineage ERD (`L1`/`L2`) | [`05_contract_lineage_erd.mmd`](05_contract_lineage_erd.mmd) | [`05a_contract_core_erd.mmd`](05a_contract_core_erd.mmd) · [`05b_contract_extensions_erd.mmd`](05b_contract_extensions_erd.mmd) | [`agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md) |
| `06` Micro-Kernel & Plugins (`L2`) | [`06_microkernel_plugins.mmd`](06_microkernel_plugins.mmd) | *(already compact at 8 nodes / 8 edges)* | [`aadr-09`](../../04_plans/active/aadr-09-micro-kernel-plugins.md) |

### Repository Access Matrix (Scope & Medium Table)

| Zone / Path | Human | FSM + Kernel (Trusted) | Worker (Isolated Worktree) |
| --- | --- | --- | --- |
| `01_base/` (Upstream Odoo RO) | Read-only | Read-only (`:ro` extract / test) | Read-only via `ICodeSearch` (`READ-AST-001`) |
| Locked trust anchors (`harness/`, `.agents/`, `.github/`, `docs/01-03`, `scripts/`) | Approves & seals `HARNESS_LOCK.sha256` | Reads & verifies (`guard-freeze`) | Denied (`P-CEDAR` `forbid`) |
| `02_modules/` (Target addons) | Merge & release sign-off | Outer diff fence & static checks | Read-write strictly under unit `scope_lock` |
| `.harness/` (Runs, evidence, SQLite, locks) | Inspects `REVIEW_REPORT.md` & evidence | Writes state, locks, `proof_state.json`, artifacts | Denied (receives `< 250` tok deltas only) |
| `docs/06_project/` (Releases, index, history) | Triggers `docs release` (`HITL-4/5`) | Writes snapshots, ledger & git tags on `main` | Denied (writes `newsfragments/` in unit only) |

## 1. Standard Reading Order (6 Diagrams)

Read in order ([`agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md) §5–6 for full contract tables):

1. [`01_system_architecture.mmd`](01_system_architecture.mmd) — **L0 System Architecture & Trust Boundaries:** Human Control Plane (`HITL-1..4/5`), Thin FSM, Layer 1 Micro-Kernel & Plugins (`12 Core + Dynamic Plugin` schemas, Core `pre_tool_guard` in `T-012b`), untrusted Worker, and `.harness/` + `01_base` zones (`agentic-harness-requirements.md` §3–5).
2. [`02_end_to_end_pipeline.mmd`](02_end_to_end_pipeline.mmd) — **L1 End-to-End Pipeline:** Foundation (`T-000`–`T-020b`) → Phase 0 (`M0`) → Skill SSOT (`M1`) → Stages `AADR-01..08` → `AADR-07` Deploy/Rollback → `M2` + post-M2 trajectory evals & "Bets Expire" pruning feedback loop (`agentic-harness-requirements.md` §5, `aadr-09`).
3. [`03_orchestrator_fsm.mmd`](03_orchestrator_fsm.mmd) — **L1/L2 Thin FSM (14 States):** Split views [`03a`](03a_fsm_main_lifecycle.mmd), [`03b`](03b_fsm_recovery_and_abort.mmd), and [`03c`](03c_fsm_tamper_containment.mmd) (`split ⊆ complete`), OS `merge_train.lock`, guarded rollback, and `TAMPER_ABORT`/`ABORTED` edges (`aadr-07`, `aadr-00`).
4. [`04_inner_loop_sequence.mmd`](04_inner_loop_sequence.mmd) — **L1/L2 Inner Loop Hook Sequence:** Split views [`04a`](04a_setup_and_fast_loop.mmd), [`04b`](04b_tool_guard_sequence.mmd), and [`04c`](04c_inner_loop_verification.mmd) covering `QAReview`, `AADR04_DEBUG_GATE` (`READY_TO_FIX`), `PreToolUse`, `VerifyFast`, `OuterFence`, commit `W`, and Full Proof (`aadr-04`, `aadr-05`).
5. [`05_contract_lineage_erd.mmd`](05_contract_lineage_erd.mmd) — **L1/L2 Contract Lineage ERD (`17` Active + `1` Optional Schemas):** Split views [`05a`](05a_contract_core_erd.mmd) and [`05b`](05b_contract_extensions_erd.mmd) covering `AADR00_PLUGIN_RESULT`, SQLite tables, Core #1–#12 schemas, and plugin extensions (`agentic-harness-requirements.md` §6).
6. [`06_microkernel_plugins.mmd`](06_microkernel_plugins.mmd) — **L2 Micro-Kernel & Plugins:** Stack-agnostic `harness/core/` vs `verifiers`, pipeline plugins (`ba`, `dev`, `odoo-stack`, `deploy-harden`), optional `odoo-i18n`, and deferred S3 (`doc-pipeline`, `paseo-slp`) (`aadr-09`).

## 2. 1-to-1 Traceability Matrix (`Diagram ↔ AADR ↔ Phase B ADR & Spec`)

| Branch | Diagrams | Phase B ADR & SSOT Spec | Owning Tasks |
| --- | --- | --- | --- |
| **AADR-00 (`Phase 0`)** | `01`–`06` | [`ADR-0011`](../../03_adr/ADR-0011-aadr-00-phase0-formal-verifier-plugins.md) · [`Spec`](../../04_plans/active/aadr-00-phase0-formal-verifier-plugins.md) | `T-011`, `T-012`, `T-012b`, `T-013` (`M0`), `T-014` *(deferred)* |
| **AADR-01 (`ba-pipeline`)** | `01`, `02`, `05`, `06` | [`ADR-0003`](../../03_adr/ADR-0003-aadr-01-ba-post-bpmn-ac-contract.md) · [`Spec`](../../04_plans/active/aadr-01-ba-post-bpmn-ac-contract.md) | `T-003` (`ba-pipeline`), `T-004b` (`odoo-stack` hooks) |
| **AADR-02** | `01`, `02`, `05` | [`ADR-0004`](../../03_adr/ADR-0004-aadr-02-tiered-ui-design-gate.md) · [`Spec`](../../04_plans/active/aadr-02-design-extractor.md) | `T-002` (`owl_scss` only; `xml_only`/`none` skip) |
| **AADR-03** | `01`, `02`, `05` | [`ADR-0005`](../../03_adr/ADR-0005-aadr-03-core-boundary-dep-dag.md) · [`Spec`](../../04_plans/active/aadr-03-core-boundary-dep-dag.md) | `T-004a` (`dep_pkg/*`), `T-004b` (`scripts/*`) |
| **AADR-04** | `01`, `02`, `04`, `05` | [`ADR-0006`](../../03_adr/ADR-0006-aadr-04-atomic-exec-loop-hooks-static.md) · [`Spec`](../../04_plans/active/aadr-04-atomic-exec-loop-hooks-static.md) | `T-022a`, `T-022b`, `T-005`, `T-024a`, `T-024b` |
| **AADR-05** | `01`, `02`, `04`, `05` | [`ADR-0007`](../../03_adr/ADR-0007-aadr-05-verification-kernel-proof-state.md) · [`Spec`](../../04_plans/active/aadr-05-verification-kernel-proof-state.md) | `T-006`, `T-025a` (`dev-pipeline`), `T-025b` (`odoo-stack`) |
| **AADR-06** | `01`, `02`, `05` | [`ADR-0008`](../../03_adr/ADR-0008-aadr-06-one-way-report-hitl-review.md) · [`Spec`](../../04_plans/active/aadr-06-one-way-report-hitl-review.md) | `T-007` (`review/{render,decide}.py` + SSH `.sig`) |
| **AADR-08** | `01`–`05` | [`ADR-0002`](../../03_adr/ADR-0002-aadr-08-module-technical-docs.md) · [`Spec`](../../04_plans/active/aadr-08-module-technical-docs.md) | `T-001a`, `T-001b`, `T-021` (`release`, `ReleaseValidate`, `S8`) |
| **AADR-07** | `01`–`05` | [`ADR-0009`](../../03_adr/ADR-0009-aadr-07-idempotent-deploy-contracts-thin-fsm.md) · [`Spec`](../../04_plans/active/aadr-07-idempotent-deploy-contracts-thin-fsm.md) | `T-000`, `T-020a`, `T-020b`, `T-008a`, `T-008b`, `T-023` |
| **AADR-09** | `01`–`06` | [`ADR-0010`](../../03_adr/ADR-0010-aadr-09-micro-kernel-pluggable-architecture.md) · [`Spec`](../../04_plans/active/aadr-09-micro-kernel-plugins.md) | `T-000`, `T-009` (`M2`), `T-019` *(deferred S3)* |
| **AADR-10** | `01`, `02`, `04`, `05`, `06` | [`ADR-0012`](../../03_adr/ADR-0012-aadr-10-skill-governance-portability-and-odoo-i18n.md) · [`Spec`](../../04_plans/active/aadr-10-skill-governance-and-odoo-i18n.md) | `T-015` [done], `T-016` (`M1`), `T-018`, `T-017` |
