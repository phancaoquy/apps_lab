# ADR-0001: Deterministic OCA 19.0 Coding Agent Harness

## Status

Accepted (2026-12-07)

## Context

Autonomous coding agents degrade over multi-session runs when architectural rules, module compliance, and progress memory live only in prose instructions. We need a deterministic infrastructure for greenfield Odoo 19.0 Community modules following OCA standards.

## Decision

1. Keep `01_base/` (Odoo 19.0 Community) gitignored and read-only, backed by a compressed reference index (`harness/data/odoo19_core_index.json.gz`).
2. Enforce OCA 19.0 formatting, manifest, security, XML `<list>`/`t-out`, and Python AST checks deterministically in Stage 1 (`uv run odoo-harness verify <module>`), while running Docker Odoo 19 runtime tests (`--with-runtime`) in Stage 2 CI / deploy server.
3. Track long-horizon project state deterministically in Git via `project/features.json`, `project/tasks.json`, `project/timeline.jsonl`, and `docs/adr/`, verified by `uv run odoo-harness check-state` and injected at `SessionStart`.

## Consequences

- Agents cannot mark a module feature verified or a module task `done` without passing Stage 1 deterministic checks.
- Cross-session memory survives context resets without relying on LLM prose summaries.
- Every repeatable defect discovered in review or Stage 2 is ratcheted into `harness/checks/odoo19_structural.py`.
