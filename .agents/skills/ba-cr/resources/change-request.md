# Change Request Record: `CR-<YYYYMMDD>-<NNN>`

- **CR ID:** `CR-<YYYYMMDD>-<NNN>`
- **Target Unit(s):** `<unit>`
- **Status:** `impact-assessed` (`proposed | impact-assessed | partially-applied | applied | closed | rejected`)
- **Verdict:** `direct-edit-ok | cr-needed`
- **Severity:** `low | medium | high | critical`
- **Source / Driver:** `<Decision, defect, regulatory rule, or stakeholder sign-off>`

## 1. Change Summary (`From -> To`)

- **Requested Change:** `<Exact rule, state, field, or behavior changing>`
- **Current State (`From`):** `<Existing documented rule/behavior + file:line>`
- **Target State (`To`):** `<Proposed rule/behavior>`
- **Boundary & Exclusions:** `<Scope limits, exemptions, effective trigger>`

## 2. Six-Dimensional Impact Matrix

| Dimension | Level | Affected Scope & Notes |
| --- | --- | --- |
| Scope & Functional Fit | Low / Med / High | ... |
| Stakeholders & Roles | Low / Med / High | ... |
| Authoring Effort | Low / Med / High | ... |
| Schedule / Milestones | Low / Med / High | ... |
| Compliance / Operational Risk | Low / Med / High | ... |
| Cross-Unit / Spec Dependencies | Low / Med / High | ... |

## 3. Impacted Documents & Baseline Hashes

| # | Document Path | Change Action | Baseline Hash (`git hash-object` / SHA-256) | Explicit Non-Impacts Checked | Apply Status |
| --- | --- | --- | --- | --- | --- |
| 1 | `docs/01_requirements/<unit>.md` | Update `BR-*` | `<sha>` | `RISK-*` unchanged | `⬜ pending` |
| 2 | `docs/02_specs/<unit>/<unit>.md` | Update `AC-*` | `<sha>` | — | `⬜ pending` |

## 4. Detailed Impact Assessment *(Required when verdict = `cr-needed`)*

- **Requirement / Rule Deltas:** `<BR-*/BREQ-* diffs>`
- **Acceptance Criteria & Diagrams:** `<AC-* / flow.mmd / state.mmd / erd.mmd / ac_contract.json impact>`
- **Lock Invalidation:** `<Whether APPROVED.lock / approval_lock.json must be re-signed at HITL-1>`

## 5. Rollback Plan

Revert each applied document via targeted reverse edit using the recorded Before/After snippets in Section 7 (never run `git checkout -- <file>` over uncommitted work).

## 6. Open Questions

- None remaining (or `[ ] [OQ-XX] <Blocking question owner>`).

## 7. Applied Changes *(Populated during `apply`)*

- Pending human `apply` confirmation.

## 8. Artifacts to Rebuild *(Populated during `apply`)*

| Artifact | Action | Status |
| --- | --- | --- |
| `docs/02_specs/<unit>/*.mmd` / `ac_contract.json` | Re-validate `check-ba` & re-sign `HITL-1` | `⏳ pending` |

## 9. Decision Log

| Date | Decision | Actor | Rationale |
| --- | --- | --- | --- |
| `<YYYY-MM-DD>` | Created `impact-assessed` CR | BA Agent | Initial impact assessment |
