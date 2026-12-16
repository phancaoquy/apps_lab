# Encoding Invariants (Odoo Harness Ratchet)

Use this pattern to convert a verified defect, security requirement, or accepted architecture rule into a deterministic check under `harness/checks/` (or `.ruff.toml` / `eslint.config.cjs`). Follow the authority boundary in [`docs/WORKFLOW.md`](../WORKFLOW.md) before editing.

## 1. Establish Authority

Locate an accepted source (`docs/02_specs/<module>.md`, `docs/03_adr/ADR-XXXX-*.md`, `CODING_STANDARDS.md`, or upstream `01_base/` behavior). Repeated code conventions or configurable defaults do not authorize a new invariant.

## 2. Define The Boundary

| Field | Required content |
| --- | --- |
| **Authority** | Accepted ADR, spec `AC-XX`, or Odoo / OCA standard |
| **Scope** | Exact Python/XML/JS/CSV/Manifest surface (`02_modules/`, `docs/02_specs/`, etc.) |
| **Allowed** | At least one conforming example |
| **Forbidden** | Exact AST, XML, ESLint, or structural pattern to reject |
| **Exceptions** | Explicit exceptions only (e.g. `# WAIVER(<kind>): DEC-YYYY-NNN`, `primitives/`) |
| **Diagnostic** | File:line, `rule_id`, broken rule, `[AGENT-FIX]` action |

## 3. Reuse Native Validation

Place the check at the lowest deterministic layer:
- Ruff `.ruff.toml` or ESLint `eslint.config.cjs` when built-in rules express it cleanly.
- `harness/checks/odoo19_structural.py`, `code_org.py`, `ba_diagram_gate.py`, or `loc_budget.py` for Odoo / OCA AST & cross-module invariants.
- Include an actionable `[AGENT-FIX]` diagnostic rather than a generic failure message.

## 4. Prove Both Directions

Add unit tests in `tests_harness/`:
- **Positive proof:** valid sample fixture passes `check_addons` / `lint` without false positives.
- **Negative proof:** targeted violating fixture fails with the exact expected `rule_id`.

## 5. Discover And Report Enforcement

State separately what was verified at each of the four levels (`Local validation`, `Optional hook`, `CI`, `Branch protection`) and record human approval via `uv run odoo-harness approve harness` once finalized.
