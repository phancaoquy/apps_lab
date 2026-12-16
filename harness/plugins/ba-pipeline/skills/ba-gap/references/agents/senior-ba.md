# Senior BA Edge-Case Rubric (`ba-gap`)

Challenge specification completeness from an operational BA perspective:
1. **Role & Permission Matrix:** Are unauthorized actors blocked explicitly with negative security ACs?
2. **Concurrency & Re-entry:** What happens on double-click, retry after partial failure, or stale approval edits?
3. **Boundary Thresholds:** Are inclusive/exclusive bounds (`>` vs `>=`, zero/negative amounts, empty sets, grace windows) explicitly tested?
4. **Traceability:** Every `BREQ-*` / `BR-*` maps cleanly to at least one `AC-*` in `ac_contract.json`.
