# ADR-0007: AADR-05 Two-Tier Verification Kernel, Hoot JS & Proof-State

## Status

Proposed (2026-12-09) — Phase B specification ready at [`docs/04_plans/active/aadr-05-verification-kernel-proof-state.md`](../04_plans/active/aadr-05-verification-kernel-proof-state.md).

## Context

- Running full PostgreSQL Template-DB clones, `odoo-bin --test-enable`, and Playwright on every minor edit slows inner-loop iteration unnecessarily.
- Meanwhile, stack-agnostic `harness/core/verify/` and `verify_evidence.py` require a unified `proof_state.v1.json` (`oneOf[ProvedPayload, FailDeltaPayload]`) binding `dep_manifest_sha256`, stripped-copy blackbox `golden_fixture` & AST-partitioned unit tests, stack-neutral `stack_unit`, `VerifyFull -> VerifyEvidence -> VerifyTeardown -> VerifyValidate` orchestration, Playwright UI probes driven by `ac_contract.ui_probe`, and 2x idempotency (`derandomize=True`).
## Decision

Adopt the two-tier `AADR-05` verification architecture defined in [`aadr-05 §1–§4`](../04_plans/active/aadr-05-verification-kernel-proof-state.md):

1. **Pure-AST Fast Tier & Read-Only Worker Verification:** Core static/pytest + registered `VerifyFast` plugin hooks run with zero Docker, DB, or heavy doc subprocesses (`<= 1.5s` target; Worker `verify --scoped` is strictly read-only) and short-circuit with compact `FailDeltaPayload` (`<= 900` chars).
2. **Full Tier, Redacted Blackbox Runners & Lifecycle Teardown (`VerifyFull -> VerifyEvidence finally: VerifyTeardown -> VerifyValidate`):** After `OuterFence` -> `EndOfTask` -> commit `W`, Core `full_tier.py` runs Hypothesis (`derandomize=True`), stripped-copy `golden_runner.py`, and AST-partitioned pure-Python tests, dispatches ordered `VerifyFull` / `VerifyEvidence` (`ui_probe_target` via `precheck.py` + Playwright; `owl_scss` enforces `axe-core`, CSS tokens, `CLS <= 0.1` as `ERROR` and scroll/pixel metrics as `WARN` telemetry; `xml_only` uses `smoke`; `none` skips) inside `try ... finally: VerifyTeardown`, runs `VerifyValidate` + post-`VerifyFull` TOCTOU tamper re-check + 2x idempotency proof (`run_diff_empty == true`, `orphaned_dbs == 0`), and escalates exhausted retries to `CIRCUIT_OPEN` (`exit 20`).

## Consequences

- Inner-loop feedback stays sub-2 seconds while final `PROVED` state guarantees full runtime, frontend Hoot, UI, and 2x idempotency evidence bound to `commit_sha`.
