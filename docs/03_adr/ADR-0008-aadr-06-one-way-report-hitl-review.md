# ADR-0008: AADR-06 One-Way Report & Folded HITL-4/5 Acceptance + Release Sign-Off

## Status

Proposed (2026-12-09) — Phase B specification ready at [`docs/04_plans/active/aadr-06-one-way-report-hitl-review.md`](../04_plans/active/aadr-06-one-way-report-hitl-review.md).

## Context

- Letting an LLM summarize its own verification results invites hallucinated green reports, and approving without cryptographic `commit_sha` binding allows post-approval edits to ship unreviewed.
- Furthermore, parallel or isolated worktrees in `AADR-04` require atomic release sign-off and an atomic Merge-Train (`AADR08_MERGE_RELEASE` holding OS primary-repo `.harness/merge_train.lock`) before `main` advances or `module_releases.jsonl` is appended, without forcing a redundant double-pause on identical worktree commit `W`.

## Decision

1. **Deterministic One-Way Report (`REVIEW_REPORT.md`):** Generated 100% programmatically from `proof_state.json` (`status == "PROVED"`), registered `ReviewRender` plugin summaries (`docs diff --json` [`required_bump`, mandatory `security_changed: true` banner, `dynamic[]`], optional `i18n_report.json`), and `git diff --stat`, tailored to `ac_contract.ui_probe.mode ∈ {"single_ui", "full_flow", "backend_only"}` (with CSS/WCAG/scroll/pixel telemetry scoped strictly to `owl_scss`, and `XML-LAYOUT-001..010` summary surfaced for `xml_only`).
2. **Signed Folded Acceptance + Release Gate (`HITL-4/5`):** Human inspects evidence and `docs diff`, signing `review_decision.r<N>.json` + detached SSH `.sig` (`--git-common-dir`, `.github/allowed_signers`, namespace `odoo-harness-review`) bound to `approved_worktree_sha` (`W`), `proof_state_sha256`, `qa_post_code_sha256` (`null` strictly when `!has_hook("QAReview")`), folded `release_approved`, monotonic `review_round` (`>= 1`), conditional completeness invariants, and registered `"ReviewValidate"` plugin hooks (enforcing `odoo-stack` `security_changed_acknowledged` and target version parity per [`aadr-06 §1`](../04_plans/active/aadr-06-one-way-report-hitl-review.md)).
3. **Bounded Rejection Loop & Direct Merge-Train Handoff (`AADR06_WAIT_REVIEW -> AADR08_MERGE_RELEASE`):**
   - `REJECTED` with `review_epoch_rejections < 3` (reset ONLY on `HITL-3 fsm unlock`, never on `AADR05 -> AADR06`) invalidates prior decision, runs `git reset --soft <pre_exec_base_sha>`, clears `approved_worktree_sha = null`, resets `ac_attempt = 0` & `current_ac_id`, clears stale `proof_state.json`, injects `rejection_feedback`, and returns to `AADR-04`; `review_epoch_rejections >= 3` opens `CIRCUIT_OPEN` (`exit 20`, resuming via `RESUME_ROUTER -> AADR04_EXEC_LOOP` on `fsm unlock` with monotonic `r<N+1>`); `(APPROVED & release_approved == false)` pauses cleanly (`PAUSED_HITL`, `exit 10`, zero deadlock).
   - `APPROVED` + `release_approved == true` binds `approved_worktree_sha = W` and transitions straight to `AADR08_MERGE_RELEASE` under OS `.harness/merge_train.lock` (saving `pre_merge_main_sha` rollback anchor, verifying `merge-base(main,W)..main` drift, executing Branch A merge-only OR Branch B `docs release` + `aggregate`, clearing `pre_merge_main_sha = null` on clean exit, and restoring `pre_merge_main_sha` atomically on conflict/drift/failure).

## Consequences

- Human reviewers inspect only proved, reproducible evidence artifacts; any 1-byte code change invalidates prior acceptance automatically.
- `main` is never mutated before folded `HITL-4/5` approval, and atomic `AADR08_MERGE_RELEASE` guarantees release-only `module_releases.jsonl` never collides on `prev_entry_hash` or fails partially on `main`.
