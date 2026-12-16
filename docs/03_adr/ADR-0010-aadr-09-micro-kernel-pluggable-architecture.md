# ADR-0010: AADR-09 Evolutionary Micro-Kernel & Pluggable Domain Architecture

## Status

Proposed (2026-12-10) — Phase B specification ready at [`docs/04_plans/active/aadr-09-micro-kernel-plugins.md`](../04_plans/active/aadr-09-micro-kernel-plugins.md).

## Context

- `AADR-01` through `AADR-08` establish a deterministic Odoo coding harness, yet stack-agnostic orchestration concerns (task/state SSOT, Thin FSM, hook enforcement, contract validation, evidence naming, `jq`-queryable JSON, Adversarial QA review) are currently co-located with Odoo-specific checks (`01_base/` design extraction, OCA manifest/XML/SCSS lint, Template DB, OCA release ledger).
- We want to generalize and kernelize the harness so the core engine can be reused across any software project and stack by toggling declarative plugins (`enabled_plugins` in `harness/config.yaml`), while preserving `apps_lab` canonical paths (`docs/00..06/`, `02_modules/`, `tests_harness/test_doc_contracts.py`) without breaking existing contracts.
- Multi-agent execution (`Paseo + SLP`) and downstream documentation (`doc-pipeline` -> Technical Docs & User Docs) also require loose coupling via canonical JSON contracts and standardized Playwright evidence paths.

## Decision

Adopt the stack-agnostic micro-kernel partition and plugin ABI specified in [`aadr-09 §1–§5`](../04_plans/active/aadr-09-micro-kernel-plugins.md):

1. **`harness/core/` (Stack-Agnostic Kernel, Zero `odoo` / `harness.plugins.*` Imports):** Owns `harness/config.yaml` `enabled_plugins` & `plugins.<id>` namespaces, tracked Core Skill SSOT (`harness/core/skills/`), canonical Core Cedar policies (`harness/core/policies/`), `target_unit`-keyed SSOT state (`features.json`, `tasks.json`, SQLite `StateStore`), modular Thin FSM (`harness/core/fsm/`), **12 Core Draft 2020-12 Schemas** (`harness/core/schemas/registry.json`, composed dynamically with enabled plugin `schemas[]`: `13` in `T-000`, `17` across full S1+S2 plugins, `+1` optional `odoo-i18n`), unified lifecycle hook dispatchers (`PLUG-001..005`, Core `pre_tool_guard/` Cedar FFI, `verify/`, `review/`, `validate_contract/`, `outer_fence.py`), Milestone Locks `M0`/`M1`/`M2`, and `--git-common-dir`-resolved `.harness/` runtime artifacts.
2. **Self-Contained Domain Plugins (`harness/plugins/<plugin_id>/`):** Isolate domain semantics cleanly across `ba-pipeline`, `dev-pipeline`, `odoo-stack`, optional `odoo-i18n`, `deploy-harden`, and Phase 0 `verifiers`, while keeping S3 multi-agent/docs plugins (`paseo-slp`, `doc-pipeline`) deferred (`T-019`).
3. **Staged Rollout & Path Continuity:** Introduce `T-000` / `T-020a` / `T-020b` Foundation slices ahead of `M0`/`M1`/`M2`, keep canonical `apps_lab` paths (`docs/00..06/`, `02_modules/`), and support stack-agnostic non-Odoo installation via `odoo-harness install --plugins ...`.

## Consequences

- `apps_lab` transitions cleanly from an Odoo-only harness into a reusable Micro-Kernel + Plugin Agentic Software Factory without invalidating `AADR-01..08` specs or `test_doc_contracts.py`.
- Both `doc-pipeline` (`tech_writer` + `user_writer`) and `paseo-slp` stay cleanly deferred to S3 (`T-019`) until S1+S2 freezes (`M2`), eliminating duplicate technical-doc engines and premature S3 coupling inside `T-009`.
