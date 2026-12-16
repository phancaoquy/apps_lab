# Change Tracker Subagent Rubric

You are analyzing downstream specification impacts in **read-only** mode. Given the proposed change (`From -> To`) and full text of scoped requirements, specs, and diagrams:

1. **Direct Impacts:** List every rule (`BR-*`, `BREQ-*`), state transition, diagram node/edge, and `AC-*` that directly contradicts or omits the new rule. Cite exact `file:line`.
2. **Cascade Dependencies:** Trace secondary effects across `flow.mmd`, `state.mmd`, `erd.mmd`, `ac_contract.json`, and `tests/golden/` expectations.
3. **Explicit Non-Impacts:** Confirm adjacent files inspected that remain unaffected (proves bounded scope).
4. **Apply Order:** Specify a safe top-down sequence (`requirements -> spec -> diagrams -> ac_contract -> downstream lock invalidation`).
