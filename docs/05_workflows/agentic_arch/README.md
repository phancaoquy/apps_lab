# Agentic Harness Overall Architecture (`docs/05_workflows/agentic_arch/`)

Canonical target architecture diagrams (`01..06` plus strict-subset splits). Status: `READY_FOR_PHASE_0_AND_PHASE_B_FREEZE` (`12` Core + dynamic plugin schema registry; see [`ADVERSARIAL_REVIEW_CHANGELOG.md`](../../06_project/ADVERSARIAL_REVIEW_CHANGELOG.md)).

- **Root requirements (`AADR-00..AADR-10`):** [`agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md)
- **Extensions (`AADR-00`, `AADR-08`):** [`ADR-0011`](../../03_adr/ADR-0011-aadr-00-phase0-formal-verifier-plugins.md) | [`Spec AADR-00`](../../04_plans/active/aadr-00-phase0-formal-verifier-plugins.md) | [`AADR-08 Req`](../../01_requirements/aadr-08-module-technical-docs.md) | [`ADR-0002`](../../03_adr/ADR-0002-aadr-08-module-technical-docs.md)
- **Additional ADRs (`AADR-09`, `AADR-10`):** [`ADR-0010`](../../03_adr/ADR-0010-aadr-09-micro-kernel-pluggable-architecture.md) | [`Spec AADR-09`](../../04_plans/active/aadr-09-micro-kernel-plugins.md) | [`ADR-0012`](../../03_adr/ADR-0012-aadr-10-skill-governance-portability-and-odoo-i18n.md) | [`Spec AADR-10`](../../04_plans/active/aadr-10-skill-governance-and-odoo-i18n.md)
- **Auto-synced pre-`T-000` snapshots:** [`requirement-to-deploy-cicd-flow.mmd`](../requirement-to-deploy-cicd-flow.mmd) | [`harness-architecture-flow.mmd`](../harness-architecture-flow.mmd) (target design is exclusively `01..06` below).

## 0. Complete Diagrams and Strict-Subset Splits

Every topic keeps `1` canonical Complete `.mmd` (`Role: complete`). Diagrams exceeding `12` nodes or `20` edges provide focused Split views (`split ⊆ complete`) without duplicating edges; detailed rules live in the linked SSOT docs.

| Topic | Complete Diagram | Focused Split Views (`split ⊆ complete`) | Authoritative SSOT |
| --- | --- | --- | --- |
| `01` System Architecture (`L0`) | [`01_system_architecture.mmd`](01_system_architecture.mmd) | Access Matrix below | [`agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md) |
| `02` End-to-End Pipeline (`L1`) | [`02_end_to_end_pipeline.mmd`](02_end_to_end_pipeline.mmd) | Compact (`11` nodes / `15` edges) | [`agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md) |
| `03` Orchestrator FSM (`L1`/`L2`) | [`03_orchestrator_fsm.mmd`](03_orchestrator_fsm.mmd) | [`03a`](03a_fsm_main_lifecycle.mmd), [`03b`](03b_fsm_recovery_and_abort.mmd), [`03c`](03c_fsm_tamper_containment.mmd) | [`aadr-07`](../../04_plans/active/aadr-07-idempotent-deploy-contracts-thin-fsm.md) |
| `04` Inner Loop Sequence (`L1`/`L2`) | [`04_inner_loop_sequence.mmd`](04_inner_loop_sequence.mmd) | [`04a`](04a_setup_and_fast_loop.mmd), [`04b`](04b_tool_guard_sequence.mmd), [`04c`](04c_inner_loop_verification.mmd) | [`aadr-04`](../../04_plans/active/aadr-04-atomic-exec-loop-hooks-static.md), [`aadr-05`](../../04_plans/active/aadr-05-verification-kernel-proof-state.md) |
| `05` Contract Lineage ERD (`L1`/`L2`) | [`05_contract_lineage_erd.mmd`](05_contract_lineage_erd.mmd) | [`05a`](05a_contract_core_erd.mmd), [`05b`](05b_contract_extensions_erd.mmd) | [`agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md) |
| `06` Micro-Kernel & Plugins (`L2`) | [`06_microkernel_plugins.mmd`](06_microkernel_plugins.mmd) | Compact (`8` nodes / `8` edges) | [`aadr-09`](../../04_plans/active/aadr-09-micro-kernel-plugins.md) |

### Repository Access Matrix

| Zone / Path | Human | FSM + Kernel (Trusted) | Worker (Isolated Worktree) |
| --- | --- | --- | --- |
| `01_base/` (Upstream Odoo RO) | Read-only | Read-only (`:ro` extract / test) | `ICodeSearch` only (`READ-AST-001`) |
| Trust anchors (`harness/`, `.agents/`, `.github/`, `docs/01-03`, `scripts/`) | Approves & seals `HARNESS_LOCK.sha256` | Reads & verifies (`guard-freeze`) | Denied (`P-CEDAR` `forbid`) |
| `02_modules/` (Target addons) | Merge & release sign-off | Outer diff fence & static checks | Read-write in unit `scope_lock` |
| `.harness/` (Runs, evidence, SQLite, locks) | Inspects report & evidence | Writes state, locks, `proof_state.json` | Denied (`< 250` tok deltas only) |
| `docs/06_project/` (Releases, index, history) | Triggers `docs release` (`HITL-4/5`) | Writes snapshots, ledger, tags | Denied (`newsfragments/` only) |

## 1. Standard Reading Order (`6` Diagrams)

Read sequentially alongside [`agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md) §5-6:

1. **System architecture (`01`):** [`01_system_architecture.mmd`](01_system_architecture.mmd) maps `HITL-1..4/5`, Thin FSM, `12` Core + plugin schemas, Core `pre_tool_guard` (`T-012b`), Worker, and `.harness/`/`01_base` zones.
2. **End-to-end pipeline (`02`):** [`02_end_to_end_pipeline.mmd`](02_end_to_end_pipeline.mmd) traces Foundation (`T-000..T-020b`) -> `M0` -> `M1` -> `AADR-01..08` -> `AADR-07` -> `M2` and pruning loop.
3. **Orchestrator FSM (`03`):** [`03_orchestrator_fsm.mmd`](03_orchestrator_fsm.mmd) (`03a`, `03b`, `03c`) covers `14` states, OS `merge_train.lock`, rollback, and `TAMPER_ABORT`/`ABORTED` edges.
4. **Inner loop sequence (`04`):** [`04_inner_loop_sequence.mmd`](04_inner_loop_sequence.mmd) (`04a`, `04b`, `04c`) covers `QAReview`, `AADR04_DEBUG_GATE`, `PreToolUse`, `VerifyFast`, `OuterFence`, commit `W`, and Full Proof.
5. **Contract lineage ERD (`05`):** [`05_contract_lineage_erd.mmd`](05_contract_lineage_erd.mmd) (`05a`, `05b`) covers `17` active + `1` optional schemas, `AADR00_PLUGIN_RESULT`, SQLite, and plugin extensions.
6. **Micro-kernel and plugins (`06`):** [`06_microkernel_plugins.mmd`](06_microkernel_plugins.mmd) separates stack-agnostic `harness/core/` from `verifiers`, pipeline plugins, optional `odoo-i18n`, and S3 plugins.

## 2. 1-to-1 Traceability Matrix

| Branch | Diagrams | Phase B ADR & SSOT Spec | Owning Tasks |
| --- | --- | --- | --- |
| **AADR-00 (`Phase 0`)** | `01..06` | [`ADR-0011`](../../03_adr/ADR-0011-aadr-00-phase0-formal-verifier-plugins.md), [`Spec`](../../04_plans/active/aadr-00-phase0-formal-verifier-plugins.md) | `T-011`, `T-012`, `T-012b`, `T-013` (`M0`), `T-014` (deferred) |
| **AADR-01 (`ba-pipeline`)** | `01`, `02`, `05`, `06` | [`ADR-0003`](../../03_adr/ADR-0003-aadr-01-ba-post-bpmn-ac-contract.md), [`Spec`](../../04_plans/active/aadr-01-ba-post-bpmn-ac-contract.md) | `T-003`, `T-004b` |
| **AADR-02** | `01`, `02`, `05` | [`ADR-0004`](../../03_adr/ADR-0004-aadr-02-tiered-ui-design-gate.md), [`Spec`](../../04_plans/active/aadr-02-design-extractor.md) | `T-002` (`owl_scss` only) |
| **AADR-03** | `01`, `02`, `05` | [`ADR-0005`](../../03_adr/ADR-0005-aadr-03-core-boundary-dep-dag.md), [`Spec`](../../04_plans/active/aadr-03-core-boundary-dep-dag.md) | `T-004a`, `T-004b` |
| **AADR-04** | `01`, `02`, `04`, `05` | [`ADR-0006`](../../03_adr/ADR-0006-aadr-04-atomic-exec-loop-hooks-static.md), [`Spec`](../../04_plans/active/aadr-04-atomic-exec-loop-hooks-static.md) | `T-022a`, `T-022b`, `T-005`, `T-024a`, `T-024b` |
| **AADR-05** | `01`, `02`, `04`, `05` | [`ADR-0007`](../../03_adr/ADR-0007-aadr-05-verification-kernel-proof-state.md), [`Spec`](../../04_plans/active/aadr-05-verification-kernel-proof-state.md) | `T-006`, `T-025a`, `T-025b` |
| **AADR-06** | `01`, `02`, `05` | [`ADR-0008`](../../03_adr/ADR-0008-aadr-06-one-way-report-hitl-review.md), [`Spec`](../../04_plans/active/aadr-06-one-way-report-hitl-review.md) | `T-007` |
| **AADR-08** | `01..05` | [`ADR-0002`](../../03_adr/ADR-0002-aadr-08-module-technical-docs.md), [`Spec`](../../04_plans/active/aadr-08-module-technical-docs.md) | `T-001a`, `T-001b`, `T-021` |
| **AADR-07** | `01..05` | [`ADR-0009`](../../03_adr/ADR-0009-aadr-07-idempotent-deploy-contracts-thin-fsm.md), [`Spec`](../../04_plans/active/aadr-07-idempotent-deploy-contracts-thin-fsm.md) | `T-000`, `T-020a`, `T-020b`, `T-008a`, `T-008b`, `T-023` |
| **AADR-09** | `01..06` | [`ADR-0010`](../../03_adr/ADR-0010-aadr-09-micro-kernel-pluggable-architecture.md), [`Spec`](../../04_plans/active/aadr-09-micro-kernel-plugins.md) | `T-000`, `T-009` (`M2`), `T-019` (deferred S3) |
| **AADR-10** | `01`, `02`, `04`, `05`, `06` | [`ADR-0012`](../../03_adr/ADR-0012-aadr-10-skill-governance-portability-and-odoo-i18n.md), [`Spec`](../../04_plans/active/aadr-10-skill-governance-and-odoo-i18n.md) | `T-015`, `T-016` (`M1`), `T-018`, `T-017` |
