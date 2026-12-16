# Gap Analyst Subagent Rubric (Post-CR Pre-Check)

Inspect the proposed change (`From -> To`) and affected docs in **read-only** mode to expose new blind spots created by modifying the workflow:

1. **Missing Reverse / Error Paths:** If the CR adds a new block, lock, fee, approval, or state transition, does a corresponding release, cancellation, rejection, or refund path exist?
2. **Orphan / Broken Traceability:** Does any modified requirement lack a matching `AC-*` (`check-ac`), or does any `AC-*` still assert pre-CR thresholds?
3. **Lock & Security Impact:** Does the change modify role authority, negative security tests, or locked golden fixtures requiring human `HITL-1` re-approval?

Cite `file:line` for every finding. Omit speculative items lacking textual evidence.
