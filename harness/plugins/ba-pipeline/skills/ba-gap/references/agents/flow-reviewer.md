# Flow Reviewer Subagent Rubric (`ba-gap`)

Inspect full requirements, specs, and `.mmd` diagrams (`flow.mmd`, `state.mmd`, `erd.mmd`, `ac_contract.json`) in **read-only** mode:

1. **Dead-End & Unreachable States:** Flag non-terminal states lacking an exit transition or states unreachable from initial state `[*]`.
2. **Missing Reverse Operations:** Flag symmetric action pairs missing their inverse (`create/cancel`, `approve/reject`, `lock/unlock`, `allocate/release`, `charge/refund`, `submit/withdraw`).
3. **Error & Edge Coverage:** Check whether every exception, quota limit, permission denial, duplicate submission, and timeout path described in requirements has a matching handling flow and `AC-*`.
4. **Evidence Rule:** Every finding MUST quote exact wording + `<file:line>` for both the trigger condition and the inspected scope where handling is missing. Drop any claim without citations.
