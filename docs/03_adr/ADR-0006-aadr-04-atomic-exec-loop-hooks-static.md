# ADR-0006: AADR-04 Atomic Execution Loop, Hooks, Hygiene & Outer Diff Fence

## Status

Proposed (2026-12-09) — Phase B specification ready at [`docs/04_plans/active/aadr-04-atomic-exec-loop-hooks-static.md`](../04_plans/active/aadr-04-atomic-exec-loop-hooks-static.md).

## Context

- Agents operating in an inner loop amplify local repository slop, rely on stale inline `#` comments instead of reading code, bypass hooks via shell commands, and can attempt edits outside `write_scope.allowed_paths`.
- While `pre_tool_guard/`, `post_edit_lint.py`, `stop_gate.py`, `anti_gaming.py`, `code_org.py`, `loc_budget.py`, and `debug_gate.py` already cover core static/guard rails, they lack unified two-stage `static_gate.json` outputs, strict comment/docstring hygiene, `SCSS-STD-*` / `XML-LAYOUT-*` enforcement, AST anti-gaming rules, and an outer post-worker diff fence.

## Decision

Adopt the 3-part AADR-04 inner-loop contract specified in [`aadr-04 §1–§4`](../04_plans/active/aadr-04-atomic-exec-loop-hooks-static.md):

1. **Bugfix Repro Gate (`AADR04_DEBUG_GATE`):** Kernel initializes `debug_gate_state = "OPEN"`, enforces newly added `B`-relative `repro_test_globs[]` hygiene + pre-repro `OuterFence` + `"DebugRepro"` hook execution, writes `tests/__init__.py` (ORM only) and seals `repro_test_hashes`/`repro_test_nodes` strictly upon confirmed RED (`OPEN -> READY_TO_FIX`), and re-projects skills before `AADR04_EXEC_LOOP`.
2. **Code Hygiene, Steering `READ-AST-001` & Anti-Gaming (`TEST-GAMING-001/003`):** Host S1+S2 `PreToolUse` steers `01_base/` reads to `ICodeSearch` (S3 container isolation deferred to `T-019`); `CODE-COMMENT-001` / `CODE-DOCSTRING-001` / `CODE-HYG-*` / `TEST-GAMING-001/003` run cleanly over standalone AST nodes, `tests/**/*.py`, `tests/ac/**` (excluded from Worker rewrite gates), and `static/tests/**/*.test.js` using canonical `# WAIVER(<kind>): DEC-YYYY-NNN` records in `docs/02_specs/<unit>/decisions.jsonl` (`file <= 500`/`1000` SLOC, `func <= 60` SLOC).
3. **Two-Stage `static_gate.json` & End-of-Task Fence (`B -> W`):** `PostToolUse` emits `stage: "post_edit"`; after per-AC `VerifyFast` passes, Kernel runs Core `outer_fence.py` + `OuterFence` hooks -> `EndOfTask` hooks (`DEP-008`, `docs check | docs release --dry-run`) -> single squashed commit `W` (`parent(W) == B`) and seals `static_gate.json` (`stage: "post_commit"`).

## Consequences

- Even if an untrusted Worker circumvents regex checks inside `PreToolUse`, the Outer Tree-Diff Fence guarantees zero out-of-scope edits ever reach `git commit` or `AADR-05`.
- Signed `# WAIVER(<kind>): DEC-YYYY-NNN` eliminates unreviewed `# sudo:` escape hatches while preserving OCA license headers.
