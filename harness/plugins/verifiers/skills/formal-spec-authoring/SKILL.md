---
name: formal-spec-authoring
description: Concise modeling idioms, invariants, and sabotage-first traps for AADR-00 IVerifierPlugin engines (P-TLA TLA+/TLC, P-CEDAR Cedar policies, P-Z3 Z3 SMT, and P-LEAN Lean 4 kernel proofs). Use when authoring or debugging formal specs under harness/plugins/verifiers/ or tier formal/formal_math Odoo ACs.
metadata:
  owner_layer: verifiers
  portability: generic+agy
  language: en
---

# Formal Spec Authoring (`AADR-00` `IVerifierPlugin` Guide)

Runtime execution, timeouts, sabotage verification, and `<= 900`-char `--format=goal` reporting are handled deterministically (`P = 1.0`) by `harness/plugins/verifiers/<id>/run.py` (`P-TLA`, `P-CEDAR`, `P-Z3`, `P-LEAN`). Use this guide solely for writing sound specs and avoiding vacuous proofs.

## 1. Cross-Engine Sabotage-First Discipline

Every formal spec is **untrusted until caught failing on a broken mutation**:
- Never weaken an invariant, relax a bound to skip a reachable bad state, or add ungrounded assumptions (`sorry`, custom axioms, extra `permit` exceptions) just to turn `exit 1` into `exit 0`.
- Keep identifiers identical to canonical contract keys (`stage2_fsm.py` states, `ac_contract.json` `AC-XX` IDs, `schema.cedarschema.json` principals/actions).

## 2. Engine-Specific Modeling Traps

### `P-TLA` (`tla_tlc` — Temporal FSM & Concurrency)
- **Scope:** Finite-state orchestration (`stage2_fsm.py` mutual exclusion, zero HITL/proof bypass, tamper abort containment, bounded-retry termination) and multi-model Odoo document state machines.
- **Traps to avoid:**
  - Use weak fairness (`WF_vars(Next)`) or explicit step bounds (`max_retries <= 3`) when checking temporal liveness (`<> (state \in TerminalStates)`); without fairness, stuttering causes false liveness counterexamples.
  - Ensure **bidirectional trace parity**: `fsm_trace.jsonl` transition names and state tuples must match `.tla` action parameters verbatim so TLC trace validation validates the real Python execution rather than a hand-imagined abstraction.
  - **Sabotage proof:** Allowing `B4_EXEC_LOOP -> B7_DEPLOY` (skipping `B5`/`B6`) or removing `max_retries` MUST yield a minimal counterexample trace.

### `P-CEDAR` (`cedar_policy` — Access Control & Tool Boundaries)
- **Scope:** Strict `schema.cedarschema.json` + `.cedar` policies enforcing `PreToolUse` boundaries (`READ-AST-001` `forbid Action::"RawRead"`, `SKILL-GOV-001` `LoadSkill`, `write_scope` `target_addon`, human-only `SignB1`/`DecideB6`).
- **Traps to avoid:**
  - Validate every policy against strict entity schemas via `cedar validate` (typos in action/entity attributes silently fail open without schema validation).
  - Rely on Cedar's **`forbid`-wins** semantics: express security invariants as explicit `forbid` rules paired with minimal `permit` rules—never rely on rule ordering.
  - **Sabotage proof:** Adding a broad `permit(principal == Agent::"worker", action == Action::"Write", resource);` alongside locked `forbid` rules MUST still return `DENY`.

### `P-Z3` (`z3_smt` — Static Rules, DAGs & Conflict Proofs)
- **Scope:** Push-button proofs over production JSON/YAML/manifest configs (`ac_contract.json` DAG acyclicity, pipeline branch completeness, Cedar/settings privilege escalation `UNSAT`, `#Harden` CIDR conflicts, `__manifest__.py` cycles).
- **Traps to avoid:**
  - Always fix determinism (`smt.random_seed=0`, bounded finite `timeout=5000ms`) and parse exact production config files directly—never ask an LLM to translate rules manually.
  - Guard against **vacuous `UNSAT`**: assert at least one valid reachable configuration exists (`sat` sanity check) before negating your safety property (`Not(safety)` -> `UNSAT`).

### `P-LEAN` (`lean4_kernel` — Pure Algorithmic Kernel Proofs)
- **Scope:** **Explicitly deferred during Architecture Phase.** Use only when a downstream Odoo `domain/` engine declares `tier: "formal_math"` (e.g., exact multi-currency rounding conservation, FIFO/AVCO invariants, statutory tax tiers).
- **Traps to avoid:** Zero `sorry`, zero unauthorized `axiom` declarations (enforced by `lake check`), compile proven pure core directly to native `.so` consumed via deterministic FFI (`ctypes`/`cffi`)—never re-port proven Lean math back into handwritten Python.
