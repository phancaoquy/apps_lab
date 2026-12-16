# Execution Plan & Spec: AADR-06 One-Way Report & Folded HITL-4/5 Acceptance + Release Sign-Off

- **Module / Target**: `harness/core/review/{render,decide}.py` (`<= 500 SLOC`/file, process branch `AADR-06`, dispatching `ReviewRender` / `ReviewValidate` plugin hooks cleanly per `PLUG-002`)
- **Risk Tier**: `T2` (`HITL-4/5:acceptance+release` gate and serialized merge back to `<default_branch>`)
- **Authoritative Spec / ADR**: [`docs/01_requirements/agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md), [`ADR-0008`](../../03_adr/ADR-0008-aadr-06-one-way-report-hitl-review.md)
- **Handoff Gate**: 0 Open Questions; Phase C begins once Human approves `ADR-0008` (`Accepted`) and this spec.

## Outcome

1. Render `REVIEW_REPORT.md` one-way 100% from `proof_state.json` (`status == "PROVED"`), registered `ReviewRender` plugin summaries (`docs diff --json` [`required_bump`, mandatory `security_changed: true` alert, `dynamic[]`], optional `i18n_report`), and `git diff --stat` matching `ac_contract.ui_probe.mode`.
2. Human executes Manual Test, inspects PNGs/diff, and records `review_decision.r<N>.json` (`HITL-4/5:acceptance+release`) bound to `approved_worktree_sha` (`W`), `proof_state_sha256`, and `qa_post_code_sha256`.
3. Handle `REJECTED` (capped per epoch via `review_epoch_rejections < 3`, reset ONLY on `HITL-3 fsm unlock` and never on `AADR05 -> AADR06`; monotonic disk-derived `r<N>` index `>= 1`, runs `git reset --soft B`, clears `W`, resets `ac_attempt=0` + `current_ac_id`, injects `rejection_feedback` back to `AADR-04`) and `APPROVED` (carrying folded `release_approved` & `approved_target_version` directly into atomic Merge-Train `AADR08_MERGE_RELEASE` guarded by OS primary-repo `.harness/merge_train.lock`).

## Scope & Non-Goals

- **In scope**: `review_decision.v1.json`, `review report` / `review decide` commands, direct `APPROVED -> AADR08_MERGE_RELEASE` handoff, and HITL-4/5 identity checks (local agent block + detached SSH signature `.sig` verification against `.github/allowed_signers`).
- **Non-goals**: Allowing LLMs to author or edit `REVIEW_REPORT.md`.

---

## 1. Data Contract `.harness/runs/<tid>/review_decision.r<N>.json` (`review_decision.v1.json`)

```json
{
  "schema_version": 1,
  "task_id": "T-101",
  "review_round": 1,
  "approved_worktree_sha": "abc1234",
  "proof_state_sha256": "sha256:...",
  "qa_post_code_sha256": "sha256:...",
  "release_approved": true,
  "approved_target_version": "19.0.1.1.0",
  "required_artifacts_present": true,
  "manual_test_completed": true,
  "decision": "APPROVED",
  "reviewed_by": "phancaoquy",
  "reviewed_at": "2026-12-09T11:00:00Z",
  "rejection_feedback": null,
  "stack_extensions": {
    "odoo_stack": {
      "security_changed_acknowledged": false
    }
  }
}
```
Strict enums, nullability, and invariants:
- `stack_extensions`: optional map (set to `"{}"` on non-Odoo Branch A when `odoo-stack` is disabled; `stack_extensions.odoo_stack` is **optional** in `review_decision.v1.json` [matching `ac_contract.v1.json` and `proof_state.v1.json`], required strictly when `odoo-stack` is enabled).
- `decision`: `"APPROVED" | "REJECTED"`. Conditional schema invariants (`allOf`):
  - When `decision == "APPROVED"`: `required_artifacts_present` MUST equal `true` and `manual_test_completed` MUST equal `true`.
  - When `decision == "REJECTED"`: `release_approved` MUST equal `false` and `rejection_feedback` MUST be a non-empty string (`minLength: 1`).
- **Core vs. Plugin `ReviewValidate` Split (`PLUG-002`):** `harness/core/review/{render,decide}.py` (`<= 500` SLOC/file) and `validate-contract --stage AADR-06` stay 100% stack-agnostic, resolving `ac_contract.ui_probe.mode` directly via contract lineage (`review_decision -> proof_state -> approval_lock -> ac_contract.json`), validating Core `review_decision.v1.json` fields, and invoking registered **`ReviewValidate`** plugin hooks (`review decide` invokes registered `"ReviewValidate"` hooks before signing `review_decision.r<N>.json`, and `"ReviewValidate"` failure on `validate-contract --stage AADR-06` emits `PAUSED_HITL` exit `10`; `odoo-stack` checks `docs_diff.security_changed => security_changed_acknowledged == true` when `APPROVED` and parity between `approved_target_version` and `docs diff` target version).
- `release_approved`: `boolean` (folded `HITL-4/5` sign-off directly from `REVIEW_REPORT.md`). Both acceptance and merge require `release_approved == true`: if `decision == "APPROVED" && release_approved == false`, FSM pauses cleanly (`PAUSED_HITL`, exit `10`, no deadlock). On Branch A (no `AADR-08` release handler) or Branch B with `required_bump == "none"` (`readme/`-only edit), `approved_target_version` MUST be `null` and `AADR08_MERGE_RELEASE` performs merge-only (`M`, `R = null`); on Branch B with a release bump (`initial|patch|minor|major`), `approved_target_version` MUST match target release version when `decision == "APPROVED"` (and `null` when `decision == "REJECTED"`).
- `qa_post_code_sha256`: `string | null` — **`null` permitted strictly when no `"QAReview"` hook is registered (`!has_hook("QAReview")`)**; whenever `has_hook("QAReview")`, mandatory non-null SHA-256 of `max(r<N>)` `.harness/runs/<tid>/qa_review.post_code.r<N>.json` (`status: "PASS"`, `blocking_count: 0`, matching `W` & `proof_state_sha256`; no `tinker` skip; `adversarial-review` scales deterministically by `work_kind`: 1-lens `Skeptic` when `work_kind == "tinker"`, and all 3 lenses otherwise).

## 2. Evidence Requirements by `ac_contract.ui_probe.mode` & Merge-Back Rules

| `ac_contract.ui_probe.mode` | Required Sections in `REVIEW_REPORT.md` (via Core + `ReviewRender` Plugin Hooks) |
| --- | --- |
| `single_ui` | Before/after PNGs (`.harness/evidence/<TID>/`) + CSS/WCAG `ERROR` table + scroll/pixel `WARN` telemetry (when `probe_profile == "full_design"`) + active `ReviewRender` plugin sections (e.g., `XML-LAYOUT` summary, `docs diff`, optional `i18n_report`) + `git diff --stat`. |
| `full_flow` | Step-by-step flow PNGs/WebM (`.harness/evidence/<TID>/`) + Unit/Hypothesis/`stack_unit` results + Golden Dataset table + CSS/WCAG/scroll/pixel sections (when `probe_profile == "full_design"`) + `ReviewRender` plugin sections + `git diff --stat`. |
| `backend_only` | Unit/Hypothesis results + Golden Dataset table + `ReviewRender` sections + `git diff --stat` (no PNGs required). |

- **Automatic Invalidation & Monotonic Latest-Round Binding:** `validate-contract --stage AADR-06` binds strictly to `max(r<N>)` across write-once `review_decision.r*.json` (and `qa_review.post_code.r*.json` when `has_hook("QAReview")`) files on disk (rejecting any earlier superseded `r1` if `r2` exists). If worktree `HEAD` differs from `review_decision.approved_worktree_sha` (`W`), `proof_state.json` hash differs from `proof_state_sha256`, or (`has_hook("QAReview")`) `max(r<N>)` `qa_review.post_code.r<N>.json` hash differs from `qa_post_code_sha256` → `AADR-06` gate returns `PAUSED_HITL` (`exit 10`).
- **HITL-4/5 Identity Enforcement:** Locally blocks `ODOO_HARNESS_AGENT=1` via `pre_tool_guard/`; **both local/self-hosted Stage 2 hosts AND CI `cd-deploy.yml`** run `validate-contract --stage AADR-06` and `--stage AADR-07` identically via the detached SSH signature `.harness/runs/<tid>/review_decision.r<N>.json.sig` (resolved via `--git-common-dir`, checked against `.github/allowed_signers` for identity `<reviewed_by>` with namespace `odoo-harness-review`). Serialized CI Merge-Train workflows upload `.harness/runs/<tid>/` (including `.sig` files) as a signed artifact bundle to `cd-deploy.yml` without committing `.harness/runs/` into worktrees (`HEAD == W`).
- **Direct Merge-Train Handoff (`AADR06_WAIT_REVIEW -> AADR08_MERGE_RELEASE`):** Because `REVIEW_REPORT.md` surfaces `docs diff` (`required_bump`, `security_changed`, `dynamic[]`), `HITL-4/5` signs both acceptance (`W`) and release (`release_approved: true`, `approved_target_version`) atomically in `review_decision.r<N>.json` (`review_round` schema constraint `minimum: 1`, derived monotonically from disk without reset on `fsm unlock`, while per-epoch rejections track `review_epoch_rejections < 3`), transitioning straight to `AADR08_MERGE_RELEASE` guarded by OS primary-repo `.harness/merge_train.lock` (with `pre_merge_main_sha` atomic rollback on conflict/drift -> `CIRCUIT_OPEN`, `exit 20`).

## 3. Acceptance Criteria

- [ ] **AC-01**: Given `proof_state.status != "PROVED"`, when running `review report`, then exit `1` refusing to generate report.
- [ ] **AC-02**: Given `PROVED` `proof_state.json` and `docs diff` with `security_changed == true`, when running `review report`, then `REVIEW_REPORT.md` renders deterministic security alert banner, `required_bump`, and `dynamic[]`.
- [ ] **AC-03**: Given `ac_contract.ui_probe.mode == "full_flow"` with missing PNG screenshots, when checking `required_artifacts_present`, then gate fails (`exit 1`).
- [ ] **AC-04**: Given agent runs `review decide` via shell, when `pre_tool_guard` intercepts, then decision is `deny`.
- [ ] **AC-05**: *(Schema/CLI validation in `T-007`; FSM `git reset --soft B` runtime transition proven in `T-008a`)* Given human sets `decision == "REJECTED"` (`review_epoch_rejections == 1 < 3`, monotonic `review_round == 1`, `release_approved == false`, non-empty `rejection_feedback`), then `review_decision.r1.json` (+ `.sig`) is recorded, FSM runs `git reset --soft <pre_exec_base_sha>`, clears `approved_worktree_sha = null`, resets `ac_attempt = 0` & `current_ac_id`, invalidates `proof_state`, and returns to `AADR-04` with `rejection_feedback` (and rejects `REJECTED` payloads where `release_approved == true` or `rejection_feedback` is empty, and rejects `APPROVED` payloads where `required_artifacts_present == false` or `manual_test_completed == false`).
- [ ] **AC-06**: *(Schema/pause validation in `T-007`; FSM `CIRCUIT_OPEN`/`RESUME_ROUTER` transition proven in `T-008b`)* Given `decision == "REJECTED"` reaching `review_epoch_rejections >= 3` (3rd rejection in epoch), then FSM transitions to `CIRCUIT_OPEN` (`exit 20`, resuming via `RESUME_ROUTER -> AADR04_EXEC_LOOP` on `HITL-3 fsm unlock` with strictly monotonic next `r<N+1>`); given `decision == "APPROVED" && release_approved == false`, FSM pauses at `AADR06_WAIT_REVIEW` (`PAUSED_HITL`, `exit 10`, zero deadlock).
- [ ] **AC-07**: Given 1-byte code edit after `APPROVED` or missing/forged `.sig`, when local `validate-contract --stage AADR-06` runs, then approval fails (`exit 10` / `1`).
- [ ] **AC-08**: (Implemented in `T-023` Merge-Train) Given `APPROVED` decision + `release_approved == true`, when `AADR08_MERGE_RELEASE` acquires OS `.harness/merge_train.lock`, verifies clean `<default_branch>`, saves `pre_merge_main_sha`, verifies clean `merge-base(<default_branch>, W)..<default_branch> -- <target_unit_path> docs/01_requirements/<unit>.md docs/02_specs/<unit>/** <dep_manifest.transitive_dep_paths>` diff (defaulting `transitive_dep_paths` to `[]` if `dep_manifest.json` is absent), and merges cleanly, then `<default_branch>` advances to `merged_main_sha` (`M`, `second_parent(M) == W`, empty `W..M` `<target_unit_path>` diff, `M^1..M` confined to unit code + unit BA/spec files incl. `decisions.jsonl` when `tasks.decisions_sha256 != null`) before Branch A/B completion; on conflict/drift/failure, FSM resets `<default_branch>` to `pre_merge_main_sha`, runs guarded untracked cleanup strictly if `release_allowlist_globs` is non-empty (plus `.harness/tmp/<tid>/` and `<allowlist>.tmp`), releases OS `merge_train.lock`, and opens `CIRCUIT_OPEN` (`exit 20`) with conflict rebase path (`merge_conflict_or_drift`) vs dirty-branch resume (`main_dirty_or_wrong_branch`).

## 4. Approach (Vertical Slices)

| # | Slice | AC |
| --- | --- | --- |
| S1 | `harness/core/schemas/review_decision.v1.json` (folded `release_approved` + `APPROVED` completeness + `stack_extensions`) + stack-agnostic one-way `review report` renderer (`ReviewRender`, reading `ac_contract.ui_probe.mode` via lineage) + `ReviewValidate` dispatcher (`T-007`) | AC-01..03 |
| S2 | `review decide` (`review_decision.r<N>.json` + unified detached SSH `.sig` verification) + `pre_tool_guard` lock + rejection payload invariants (`T-007`; `odoo-stack` `docs_pkg/review_hooks.py` `ReviewRender`/`ReviewValidate` in `T-021`; runtime FSM `git reset --soft B` in `T-008a` and `CIRCUIT_OPEN`/`RESUME_ROUTER` in `T-008b`) | AC-04, AC-07 (`T-008a`/`T-008b` AC-05/06) |
| S3 | Direct `AADR06_WAIT_REVIEW -> AADR08_MERGE_RELEASE` atomic merge-train bridge (implemented in `T-023` `aadr-07` FSM) | AC-08 |

## 5. Risks & Validation

- **Risk:** Two tasks completing simultaneously causing conflicts on `main` → serialized merge lock + clean pre-merge rollback before opening `CIRCUIT_OPEN`.
- **Validation:** `uv run pytest tests_harness/test_aadr06_review_and_merge.py -v`.
