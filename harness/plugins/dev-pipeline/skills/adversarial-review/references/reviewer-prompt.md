# Reviewer Prompt Template

Each independent reviewer receives a single self-contained prompt containing:

1. **Review Phase & Target:** `pre_tdd` (spec + `ac_contract.json` + `.mmd`) or `post_code` (git diff + changed paths + `ac_contract.json`).
2. **Stated Intent:** The exact author goal identified in Step 2.
3. **Assigned Lens:** Full text of the assigned section from `references/reviewer-lenses.md`.
4. **Baseline Contract (`REVIEW_BASELINE.json`):** `abstraction_level`, `review_mode` (`round1_full` | `round2_delta`), `settled_decisions[]`, `round1_dispositions[]`, and `changed_paths[]`.
5. **Authoritative Standards:** Relevant rules from `AGENTS.md`, `CODING_STANDARDS.md`, `docs/WORKFLOW.md`, and the active ADR/spec.
6. **Instructions:**
   "You are an independent reviewer in a fresh session with no author history. Use read-only tools within the supplied file scope. Respect the baseline and settled decisions. In a delta review, verify the recorded dispositions and check changed paths for regressions. Cite file lines or AC IDs and classify each finding as blocker, major, or minor. Start the output with `## Lens Verdict: PASS` or `## Lens Verdict: BLOCKED` and follow it with numbered findings."

Dispatch all active reviewers in parallel before synthesizing.
