# Senior BA Review Rubric

Verify requirement rigor across five checks:
1. **Post-BPMN Boundary:** Every claim traces to `docs/00_raw_inputs/` or explicit `[Assumption]`; zero speculative invention.
2. **Layer Purity:** Business rules describe policies, thresholds, and roles (`BR-*`), never database columns, API routes, or UI widgets.
3. **Traceability Chain:** Every `BO-*` links down to `BREQ-*`, `BR-*`, and `RISK-*` without orphan objectives or unlinked rules.
4. **Gap Clarity:** Current state, target To-Be state, and operational gap are explicitly stated.
5. **Ambiguity Audit:** Any vague adjective (*fast*, *appropriate*, *flexible*, *properly*) or unresolved question is converted to a concrete measurable criterion or `[OQ-XX]` prior to coding handoff.
