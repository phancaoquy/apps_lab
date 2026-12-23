# Encoding Invariants (Odoo Harness Ratchet)

Convert verified defects, security rules, or accepted architecture decisions into deterministic checks under `harness/checks/`, `.ruff.toml`, or `eslint.config.cjs`. Follow [`docs/WORKFLOW.md`](../WORKFLOW.md) authority rules before editing.

## 1. Establish Authority

- **Cite accepted source:** Reference `docs/02_specs/<module>.md`, `docs/03_adr/ADR-XXXX-*.md`, `CODING_STANDARDS.md`, or upstream `01_base/` behavior.
- **Reject weak authority:** Repeated conventions and configurable defaults do not authorize a new invariant.

## 2. Define The Boundary

| Field | Required Content |
| --- | --- |
| **Authority** | Accepted ADR, spec `AC-XX`, or Odoo / OCA standard |
| **Scope** | Exact surface (`02_modules/`, `docs/02_specs/`, file types) |
| **Allowed** | At least `1` conforming example |
| **Forbidden** | Exact AST, XML, ESLint, or structural pattern |
| **Exceptions** | Explicit waivers only (`# WAIVER(<kind>): DEC-YYYY-NNN`, `primitives/`) |
| **Diagnostic** | File:line, `rule_id`, broken rule, `[AGENT-FIX]` action |

## 3. Reuse Native Validation

- **Prefer built-in lints:** Use `.ruff.toml` or `eslint.config.cjs` when built-in rules express the check.
- **Use structural checkers:** Otherwise extend `harness/checks/odoo19_structural.py`, `code_org.py`, `ba_diagram_gate.py`, or `loc_budget.py`.
- **Emit actionable errors:** Include a concrete `[AGENT-FIX]` diagnostic instead of a generic failure string.

## 4. Prove Both Directions

Add unit tests in `tests_harness/`:

- **Positive proof:** Valid fixture passes `check_addons` / `lint` with `0` false positives.
- **Negative proof:** Violating fixture fails with the exact expected `rule_id`.

## 5. Discover And Report Enforcement

1. **Report all `4` levels separately:** List `Local validation`, `Optional hook`, `CI`, and `Branch protection` status.
2. **Record human sign-off:** Ask the reviewer to run `uv run odoo-harness approve harness` once finalized.
