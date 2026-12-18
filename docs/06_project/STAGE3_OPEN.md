# Stage 3 Open Work — 2026-12-18

This report records the open Stage 3 work after the T-026 scheduler commit `5af4b61`. It does not close T-026 or authorize a merge, activation, or Harness seal.

## Current proof

- T-019 proved one edited Codex handback through the pinned OCI worker and trusted scoped verification. ADR-0013 v5 approved that boundary. `paseo-slp` and `doc-pipeline` are enabled under the approved S3-before-S2 exception. See [T-019 plan](../04_plans/active/t-019-s3-first.md).
- T-026 committed a deterministic two-peer worktree scheduler, trusted result collection, and a human-only merge queue. A disposable run started two Codex peers at base `38926d23b240d75864421321e9b935653ef12db4`. Their execution overlapped for 116.7 seconds. Each changed one distinct `gm_account` file; both host verifications passed. The local receipt is `.harness/evidence/t026-live-two-peers.json` and the review queue is `.harness/tmp/t026-live-source/.harness/runs/T026-LIVE-2/report.json`.
- Focused checks: 24 passed and one skipped on Windows; 15 scheduler tests passed on WSL. The three tests that previously failed from stale Harness hashes passed after the human unlock. The full Windows suite has not been rerun since that unlock.

## Open items

| Area | Current state | Next gate |
| --- | --- | --- |
| `T-026` Stage 2 proof | Remote Stage 2 server connection is unavailable. The disposable two-peer run used a local test profile; it is not Stage 2 acceptance. The WSL Python environment also lacks native `rpds` and `lxml` for the full Linux suite. | Restore the supported Linux runner, run the Stage 2 suite and full Linux checks, then review the evidence against WT-AC-01..08. Keep T-026 `in_progress` until acceptance. |
| Normal scheduler activation | The main profile sets `stage2.enabled: false` and has no `outer_loop` override, so its default remains disabled. `slp-schedule` is a read-only preview; trusted live dispatch is available through `run_codex_schedule`. | Review Stage 1 and Stage 2 results before enabling normal live scheduling. Keep the two-peer cap and human-only merge rule. |
| Harness seal | The human unlocked Harness v26 for the T-026 commit. Harness is `UNSEALED`; the old M3 evidence does not cover the new scheduler. | Build and review fresh M3 evidence, then let the human reviewer run the seal command and `guard-freeze --strict-lock`. |
| Fleet across projects | `S3-FLEET-01` has draft ACs but no accepted task ID or implementation. | Approve its task ID, project scope, and whether remote PR operations are in scope before implementation. |
| Later coding agents | `agy`, `opencode`, `claude`, and `dsh` have no pinned adapter, subscription auth proof, or OCI boundary proof. | Define and prove each adapter in a separate accepted task. Codex remains the first supported adapter. |
| Codex session renewal | The host broker rereads its session file but does not initiate token renewal. It fails closed if the token expires before a trusted host process refreshes it. | Prove the renewal path before claiming unattended long-running sessions. |
| `T-019` record and document review | The T-019 plan remains active, but T-019 is absent from `tasks.json`. Two `doc-pipeline` drafts remain `pending_human`. | Reconcile the task record and review the drafts separately from the multi-agent scheduler acceptance. |

The two accepted edits in the disposable T-026 queue are proof fixtures. No peer edit was merged into the main repository. The [accepted worktree contract](../04_plans/active/stage3-worktree-fleet-contracts-draft.md) remains the source for WT-AC-01..08 and fleet draft criteria.
