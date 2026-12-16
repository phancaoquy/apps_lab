---
name: encode-invariant
description: Explicit-only meta-skill. Convert a verified Odoo or harness defect into a deterministic rule under harness/checks/, .ruff.toml, or eslint.config.cjs with positive/negative proof. Only invoke when the user explicitly requests encoding an invariant or ratcheting a rule.
metadata:
  owner_layer: agentic-core
  portability: generic+agy
  language: en
---

# Encode Invariant

Convert one accepted architecture, Odoo / OCA API, security, or quality rule into repository-native deterministic validation following [`docs/patterns/encoding-invariants.md`](../../../docs/patterns/encoding-invariants.md).

## Steps

1. **Establish Authority** (`docs/WORKFLOW.md`): Confirm an accepted source (`CODING_STANDARDS.md`, ADR, or spec). Stop if authority is ambiguous.
2. **Define Boundary**: State Scope, Allowed example, Forbidden pattern, Explicit Exceptions, and `[AGENT-FIX]` diagnostic.
3. **Implement at Lowest Deterministic Layer**: Prefer existing `.ruff.toml`, `eslint.config.cjs`, `harness/checks/odoo19_structural.py`, or `harness/checks/code_org.py` over prose or new external tools.
4. **Prove Both Directions**: Add positive (valid case passes) and negative (violating case fails with exact `rule_id`) tests in `tests_harness/`.
5. **Run Native Validation & Report**: Execute `uv run pytest -v` and `uv run odoo-harness premerge`, and report all 4 enforcement levels separately (`Local validation`, `Optional hook`, `CI`, `Branch protection`). Once finalized, ask the human reviewer to run `uv run odoo-harness approve harness`.
