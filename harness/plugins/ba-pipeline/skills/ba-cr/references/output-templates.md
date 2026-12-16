# `ba-cr` Output & Interaction Templates

## Unit Match — Single High-Confidence Target
> Matched target unit `<unit>` from docs under `docs/02_specs/<unit>/`. Proceeding with intake check and impact analysis.

## Unit Match — Multiple Candidates
> Multiple target units match your change description:
> 1. `<unit_a>` (`docs/02_specs/<unit_a>/`)
> 2. `<unit_b>` (`docs/02_specs/<unit_b>/`)
> Which unit should this Change Request target?

## Cross-Unit Scan Alert
> Keyword/ID sweep found shared references in `<other_unit>` (`<file:line>`). Should we expand this CR to update both units consistently?

## HARD STOP After Writing CR Report (`impact-assessed`)
> Wrote self-contained Change Request `docs/04_plans/active/cr-<id>.md` with `status: impact-assessed` and verdict `<direct-edit-ok | cr-needed>`.
> Zero requirement or spec files were modified. Review the Impact Matrix, Detailed Impact, Baseline Hashes, and Rollback Plan, then reply `apply` (or `ba-cr apply cr-<id>`) to proceed—or `cancel` / `reject`.

## Baseline Hash Drift HARD STOP
> Baseline hash mismatch detected since report creation:
> - `<file>`: recorded `<sha_old>`, current `<sha_new>`
> Choose how to proceed: `re-assess` (re-run impact analysis) | `apply-anyway` (log override) | `cancel`.

## Applied Changes Entry Format
```markdown
### `<file_path>`
- **Status:** `✅ done` (`⏮ skipped (<reason>)` if skipped)
- **Before:**
  > <5–10 lines of original context>
- **After:**
  > <5–10 lines of updated text>
```
