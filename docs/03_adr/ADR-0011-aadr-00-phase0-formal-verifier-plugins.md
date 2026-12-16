# ADR-0011: Phase 0 Isolated Formal Verifier Plugin Layer (AADR-00 / IVerifierPlugin)

## Status

Proposed (2026-12-10) — Phase 0 / Phase B specification ready at [`docs/04_plans/active/aadr-00-phase0-formal-verifier-plugins.md`](../04_plans/active/aadr-00-phase0-formal-verifier-plugins.md).

## Context

- Implementing `AADR-01` through `AADR-09` (Phase C) directly in code without formal Meta-Verification risks subtle state-machine deadlocks, HITL bypasses, privilege-escalation gaps in `PreToolUse` / Access Matrix rules, or contradictory branch routing combinations in `harness/aadr_pipeline_contracts.yaml`.
- Under `ADR-0010` (Evolutionary Micro-Kernel Architecture), external formal tools (`TLA+ / TLC`, `AWS Cedar`, `Z3 SMT`, `Lean 4`) must be isolated as swappable, zero-LLM-token verifier plugins (`IVerifierPlugin`) rather than coupled inside `harness/core/fsm.py` or the untrusted worker loop.
- Ordering Foundation (`T-000`/`T-020a`/`T-020b`) -> Phase 0 (`AADR-00` `T-011..T-013` + Milestone Lock `M0`, with `P-LEAN` deferred off critical path) ahead of `T-016` (`M1`) and Phase C (`T-001a..T-009`, `M2`) eliminates the transform gap by giving `P-TLA`/`P-Z3` real `harness/aadr_pipeline_contracts.yaml` (SSOT validated 1-to-1 against `03_orchestrator_fsm.mmd` & generating `fsm.tla` skeleton), `registry.json` (`12` Core + enabled plugin schemas), Core runtime primitives (`validate_contract/`), `.agents/hooks.json`, and `harness/core/policies/` `.cedar`/`.cedarschema.json` files to verify directly before downstream runtime modules are authored.

## Decision

1. **Execute `AADR-00` as Phase 0 (`T-000 -> T-020a -> T-020b -> T-011 -> T-012 -> T-012b -> T-013` -> Lock `M0`):**
   - Formalize the three active Phase 0 verifier plugins (`P-TLA`, `P-CEDAR`, `P-Z3`) right after Foundation and seal `harness/core/policies/` + `harness/plugins/verifiers/{schemas/**,tla_tlc/**,cedar_policy/**,z3_smt/**}` under **Milestone Lock `M0`** (full 17-schema re-proof runs in `T-009` prior to `M2` `HARNESS_LOCK.sha256`; detailed rules live in `aadr-00-phase0-formal-verifier-plugins.md`). Keep `P-LEAN` and task-level `--mode task` deferred to `formal_math`.

2. **Canonical `apps_lab` Micro-Kernel Path Mapping (`ADR-0010` Aligned):**
   - **Verifier Plugins & Core Policies (Immutable / Locked):** `harness/core/policies/{core.cedar,core.cedarschema.json}` (authored in `T-012`) + `harness/plugins/verifiers/` (`plugin.json` `kind: "verifier"` registering `verifiers[]`, `schemas/plugin_result.v1.json`, `{tla_tlc,cedar_policy,z3_smt}/` + deferred `lean4_kernel/`).
    - **Strict Draft 2020-12 Schema (`additionalProperties: false`):** `harness/plugins/verifiers/schemas/plugin_result.v1.json` (incl. `task_id` matching `AADR00_PLUGIN_RESULT` PK).
   - **Runtime Artifacts & Logs (Kernel-Only Write):** `.harness/runs/<tid>/plugins/<plugin_id>.log` and `.harness/runs/<tid>/plugins/<plugin_id>.result.json`.
   - **Canonical Target Translations from Draft Terminology:** `core/` -> `01_base/{community,enterprise}/`, `addons_custom/<mod>` -> `02_modules/{apps,custom}/<mod>`, `specs/<tid>/` -> `docs/02_specs/<unit>/`, `B1..B7` / `stage2_fsm.py` -> `AADR-01..10` / `harness/core/fsm/` (`target_unit`), `SignB1` / `DecideB6` -> `HITL-1:spec` / folded `HITL-4/5:acceptance+release`, `has_ui` -> `stack_extensions.odoo_stack.ui_tier` (`owl_scss` | `xml_only` | `none`) + `ac_contract.ui_probe` + `work_kind` + `lifecycle_mode`, and terminal/merge/release states -> `AADR08_MERGE_RELEASE` (atomic OS `.harness/merge_train.lock` Merge-Train with `pre_merge_main_sha` rollback), `RESUME_ROUTER`, `ABORTED`, Branch A/B Dual-SHA Bridge (`W -> M [-> R]`), and Outer Tree-Diff Fence.

3. **Unified `IVerifierPlugin` CLI, Exit Codes, Delta & Sabotage Gate:**
   - **CLI:** `uv run python harness/plugins/verifiers/<plugin_id>/run.py --mode arch --input <path> --output <json_path> --format goal` (executed via `sys.executable`).
   - **Binary Exit Codes:** `0` (`PROVED`), `1` (`FAIL`, emitting single `active_goal` JSON `<= 900` chars / `< 250` tokens to stdout), `2` (`CONTRACT_ERROR`), `20` (`TIMEOUT` -> `CIRCUIT_OPEN`), `30` (`TAMPER_DETECTED` -> `TAMPER_ABORT`).
   - **Activation Scope (`--mode arch`):** In active S1+S2, verifiers validate architecture/policy/contract artifacts via `--mode arch`, `P-TLA` `fsm_trace.jsonl` conformance, and in-process `P-CEDAR` `PreToolUse` evaluation; downstream task-level `--mode task` formal verification stays deferred with `T-014` (`formal_math`).
   - **Mandatory `0%` False-Negative Sabotage Gate:** No verifier plugin may be frozen into `HARNESS_LOCK.sha256` (`locked_prefixes[]` across `M0`/`M1`/`M2`) until deliberately injected violations (FSM bypass, `forbid` override attempt, DAG cycle, YAML branch overlap) trigger `exit 1` with a valid counterexample.

4. **Cost-Ordered 3-Step Phase 0 Execution Sequence (+ Deferred `T-014`):**
   - **Step 1 (`T-011`, `P-TLA` / `tla_tlc`):** Model-check `03_orchestrator_fsm.mmd` and `harness/aadr_pipeline_contracts.yaml` against safety/liveness invariants (`Inv_ScopeLockMutualExclusion`, `Inv_ZeroBypassToDeploy`, `Inv_TamperContainment`, `Inv_MainCleanPreHitl4`, `Liveness_BoundedTermination`) and bidirectional `fsm_trace.jsonl` conformance as specified in [`aadr-00`](../04_plans/active/aadr-00-phase0-formal-verifier-plugins.md#L104-L118).
   - **Step 2 (`T-012` / `T-012b`, `P-CEDAR` / `cedar_policy`):** Verify `core.{cedar,cedarschema.json}` + additive `cedar_schemas[]` overlays, interactive `!context.fsm_active` rules, `RawRead` / `LoadSkill` / flag-allowlisted `RunCommand` gates, and `AC-05a`/`AC-05b` polarity tests (`PreToolUse` `cedarpy` FFI wired in `T-012b`; Odoo overlays added in `T-024b`) per [`aadr-00`](../04_plans/active/aadr-00-phase0-formal-verifier-plugins.md#L120-L188).
   - **Step 3 (`T-013`, `P-Z3` / `z3_smt`):** Parse `aadr_pipeline_contracts.yaml`, `registry.json` (`12 Core + enabled`), `harness/config.yaml`, `.agents/hooks.json`, and plugin `arch_constraints[]` to prove branch completeness, Dual-SHA Bridge soundness, command/skill `UNSAT`, and sabotage gates before sealing `M0` (`17`-schema re-proof in `T-009` prior to `M2`) per [`aadr-00`](../04_plans/active/aadr-00-phase0-formal-verifier-plugins.md#L195-L242).

## Consequences

- `T-015 [done] -> T-000 -> T-020a -> T-020b -> T-011 -> T-012 -> T-012b -> T-013 (M0)` gate `T-016 (M1)` and `T-001a..T-009 (M2)` in `docs/06_project/tasks.json`, eliminating unverified architecture coding without blocking S1+S2 on deferred `P-LEAN`.
- Active S1+S2 `odoo-harness doctor` checks availability of `java`/`tla2tools.jar`, `cedar`, and `z3` (while `lake` is deferred backlog with `T-014` `formal_math`).
- `.harness/runs/<tid>/plugins/` stores full solver traces so stdout feedback stays under `< 250` tokens without LLM summarization or transform-gap hallucinations.
