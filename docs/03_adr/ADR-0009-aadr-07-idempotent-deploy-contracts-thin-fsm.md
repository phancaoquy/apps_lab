# ADR-0009: AADR-07 Contract Validator, Thin FSM, Adapters & Idempotent Deploy

## Status

Proposed (2026-12-09) — Phase B specification ready at [`docs/04_plans/active/aadr-07-idempotent-deploy-contracts-thin-fsm.md`](../04_plans/active/aadr-07-idempotent-deploy-contracts-thin-fsm.md).

## Context

- Stage 1+2 (`apps_lab` Odoo Deterministic Harness) must serve as a self-contained, production-ready seed foundation before enabling Stage 3 Multi-Agent orchestration (`Paseo + SLP`).
- Currently, stage contracts lack a unified Draft 2020-12 validator, FSM state transitions live in prose/ad-hoc calls rather than a declarative contract + SQLite `StateStore`, and `CIRCUIT_OPEN`/`TAMPER_ABORT` states need clean scope-lock recovery commands.

## Decision

Adopt the Core Thin FSM, schema contract validator, adapter, and deploy architecture specified in [`aadr-07 §1–§4`](../04_plans/active/aadr-07-idempotent-deploy-contracts-thin-fsm.md):

1. **Dynamic Schema Registry & Dual-SHA Bridge (`validate-contract`):** Validate the **12 Core Draft 2020-12 schemas** (`harness/core/schemas/registry.json`) composed dynamically with enabled plugins' `schemas[]`, plus `harness/aadr_pipeline_contracts.yaml` (`03_orchestrator_fsm.mmd` 1-to-1 parity). Enforce SHA-256 contract lineage and Branch A/B Dual-SHA Bridge (`validate-contract --stage AADR-07-bridge` pre-deploy vs `--stage AADR-07 --target-env <env>` post-deploy reading immutable `git show` objects, always calling `"ReleaseValidate"` when `AADR-08` is registered and emitting Core Branch A `deploy_receipt.<target_env>.json` when `AADR-07` is unregistered).
2. **Thin FSM, SQLite `StateStore` & OS Merge-Train (`harness/core/fsm/`):** Implement the 14-state machine keyed by `target_unit` (`--git-common-dir` `.harness/`, `WAL`, `BEGIN IMMEDIATE`, OS `.harness/merge_train.lock`, crash-safe ancestry-checked `pre_merge_main_sha` rollback, monotonic write-once `r<N>`, bounded counters & stage-aware `fsm unlock` / `fsm abort`, preserving `(debug_gate_state == "OPEN") => (state == "AADR04_DEBUG_GATE")` and `"READY_TO_FIX"` through `AADR07_DEPLOY`, external `worktree_root` with stage-projected `.agents/skills/`, and `P-TLA` `fsm_trace.jsonl` conformance).
3. **Fail-Closed `ICodeSearch` Adapter & Direct `decisions_store.py`:** Strip Python/XML/JS/SCSS comments and docstrings cleanly (failing closed on malformed syntax, excluding `**/tests/{golden,ac}/**` & `.harness/**`) behind FTS5 + `context_packer.py`, and provide direct Human `decisions read|append|deprecate <target_unit>` over per-unit `docs/02_specs/<unit>/decisions.jsonl`.
4. **Idempotent Deploy & Target-Env Rollback:** Emit monotonic `receipt_seq` `.harness/runs/<tid>/deploy_receipt.<target_env>.json` (`DEPLOYED | ROLLED_BACK | ROLLBACK_FAILED`), resolving rollback `prev_version | null` strictly from target-env pre-deploy state / latest `(target_unit, target_env)` receipt **excluding `task_id == current_task_id`** (never falling back to append-only `module_releases.jsonl`, and failing closed on `ROLLBACK_FAILED` unless explicitly overridden).

## Consequences

- S1+S2 operates end-to-end as a deterministic, recoverable single-agent state machine with zero LLM routing authority, ready to plug into S3 (`Paseo + SLP`) without rewriting kernel gates.
