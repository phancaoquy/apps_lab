# Stage 3 Worktree Contract and Fleet Draft

## Status

The human accepted WT-AC-01..08 for the worktree scheduler on 2026-12-18. The scheduler is task `T-026` in the project registry. This accepts the contract for implementation; it does not enable `outer_loop` or authorize a merge. The fleet section remains a review draft without a task ID.

The archived Stage 3 criteria call for isolated per-slice Git worktrees, parallel agent dispatch, verification collection, a clean merge queue, and cross-project batch `premerge` / `verify` status aggregation with PR sync. Existing foundations include `runner.py` worktree-aware `_tool_root()`, `harness/projects.py` registration and sync, and `outer_loop` defaults with `enabled: false` and `isolation_mode: "git-worktree"`.

## Proposed order and dependencies

| Proposed ID | Contract | Depends on |
| --- | --- | --- |
| `T-026` (formerly `S3-WT-01`) | Local per-task worktree scheduling and result collection | T-019 combined trusted dispatch, handback acceptance, and scoped verification |
| `S3-FLEET-01` (draft) | Registered-project batch verification and sync reporting | `T-026`; existing project registry behavior reviewed before local fleet activation |

The fleet label still needs a task ID and scope decision before it enters `docs/06_project/tasks.json`. Codex is the first supported worker adapter under T-019. The requested later adapters are `agy`, `opencode`, `claude`, and `dsh`; each needs its own pinned CLI, subscription auth path, and isolation proof before support. An API key is optional.

## `T-026` — Per-task worktree scheduler

### Accepted acceptance criteria

The first release may run at most **two Codex peers concurrently on the local host**. This cap is for the scheduler and must be enforced even if a broader Harness default is higher. A trusted host may add only verified handbacks to the merge queue. **Only the human reviewer may perform a merge**. Local live scheduling requires an explicit `outer_loop.enabled` opt-in and the local T-019 OCI, handback, and scoped-verification gates. Stage 2 tests code in the CI/CD path and does not host or gate local multi-agent execution. The main profile keeps `outer_loop.enabled` false during this work.

| ID | Acceptance criterion |
| --- | --- |
| WT-AC-01 | Given the same task set, dependency graph, scopes, base revision, and scheduler policy, repeated planning returns byte-identical assignments and hold reasons. |
| WT-AC-02 | The scheduler never assigns overlapping writable paths, including equal paths and parent/child path overlaps. It records a stable rejection reason. |
| WT-AC-03 | The scheduler respects task dependencies, occupied scopes, configured `max_parallel_agents`, and the selected worker adapter's supported capabilities. It holds work that cannot safely start. |
| WT-AC-04 | Each dispatched task uses a separate Git worktree pinned to the declared base revision. The worker cannot write outside its assigned unit or access sibling worktrees, host credentials, `01_base/`, or trusted harness state. |
| WT-AC-05 | A failed, stale, malformed, wrong-task, wrong-scope, or unverified handback cannot enter the merge queue. A passing scoped verification records the task, base revision, changed paths, proof result, and worker image/adapter identity. |
| WT-AC-06 | A worker failure or scheduler restart leaves already accepted work and unrelated worktrees unchanged. Cleanup only removes worktrees created for the failed run, after recording their state. |
| WT-AC-07 | Preview mode starts no workers, creates no worktrees, acquires no locks, and writes no task or proof state. |
| WT-AC-08 | With Stage 3 disabled, existing Stage 1–2 plugin inventory, task state, and command behavior remain unchanged. |

### Evidence required

- Deterministic planner tests for dependency ordering, peer limits, occupied scopes, and path overlap.
- Disposable Git integration evidence showing isolated worktrees, pinned bases, rejected out-of-scope changes, stale handback rejection, and safe cleanup after worker failure.
- A live Codex container run through the approved T-019 host session broker, with zero skipped Unix-socket and OCI boundary tests.
- Stage 1 results, local OCI and trusted handback proof, and a reviewable merge-queue report before local live scheduling is enabled. Stage 2 CI/CD runtime results remain a separate code-promotion gate. Do not merge worker changes as part of scheduling.

## `S3-FLEET-01` — Multi-project batch checks and sync report

### Proposed acceptance criteria

| ID | Acceptance criterion |
| --- | --- |
| FLEET-AC-01 | Given a fixed registered-project set and requested task, fleet planning returns a stable project order and an explicit result for every selected project. |
| FLEET-AC-02 | Before running checks, the fleet runner validates each registered path, repository identity, branch/revision, and configured Odoo series. Invalid or duplicate repository targets fail closed without starting workers. |
| FLEET-AC-03 | Each project runs the declared `premerge` or scoped `verify` command in its own worktree at a recorded revision. One project's files, Git index, or proof state cannot change another project's checkout. |
| FLEET-AC-04 | The fleet report records each project revision, command, exit status, bounded output summary, and evidence path. A failed or skipped project cannot be reported as passing. |
| FLEET-AC-05 | Sync preview lists proposed branch/PR actions and conflicts without modifying remotes, branches, pull requests, or registrations. |
| FLEET-AC-06 | Executing remote sync requires an explicit human action for that run. It does not push, open, update, or close a PR from background scheduling. |
| FLEET-AC-07 | Partial failure preserves completed project results and marks remaining projects as not run. A retry only reruns selected failed or not-run projects. |
| FLEET-AC-08 | With Stage 3 disabled, current `harness/projects.py` registration, list, and sync behavior remains unchanged. |

### Evidence required

- Disposable multi-repository tests for valid, missing, duplicate, wrong-series, dirty, and inaccessible registrations.
- Repeatability evidence for project ordering and reports.
- Failure-injection evidence showing one project's check failure does not mutate or hide another project's result.
- Preview-only evidence for proposed Git and PR sync actions; a human-reviewed execution receipt is required before any remote sync feature is enabled.

## Decisions and remaining gates

1. Accepted for `T-026`: WT-AC-01..08, at most two concurrent Codex peers, and human-only merge.
2. Open for fleet: assign a permanent task ID and define registered repositories in scope and whether the contract covers status reporting only or remote PR operations.
3. Open for normal local activation: review the local Stage 1, OCI, and trusted handback results before enabling `outer_loop` or any fleet worker. Remote Stage 2 code validation remains deferred until server connectivity returns; it is separate from local multi-agent execution.

Accepting `T-026` changes the task registry only. It does not change `harness/config.yaml`, project registrations, branches, or remotes. The two S3 plugins are already enabled under the human-approved S3-before-S2 exception; the parallel scheduler remains disabled.

## T-026 implementation status (2026-12-18)

`slp-schedule` now provides a read-only JSON preview. The trusted runner creates at most two separate worktrees at one pinned commit. It holds dependencies, occupied or overlapping scopes, and unsupported adapters. A repository lock prevents two scheduler batches from claiming the same scopes at once. The T-019 Codex host path can publish an accepted, scoped-verified diff to its scheduler worktree. The report queues that worktree for human review and never merges it. Failed or unverified handbacks cannot enter the queue. Interrupted runs preserve worktrees and mark unknown results for manual review.

Focused tests passed 24 with one Windows skip, and 15/15 scheduler tests passed on WSL before the local-only gate correction. A disposable Git probe confirmed that T-019 can stage from a linked worktree. A one-time disposable run started two pinned Codex OCI peers with overlapping execution. The host accepted one scoped-verified docstring edit from each into separate human-only merge queue entries; see `.harness/evidence/t026-live-two-peers.json`. The larger Linux suite cannot collect because this WSL Python lacks native `rpds` and `lxml` packages. Remote Stage 2 code validation remains open but does not gate the local scheduler. The main profile keeps `stage2.enabled` false and has no `outer_loop` override, so normal live dispatch remains blocked by the default local opt-in. T-026 stays `in_progress`; the fleet contract remains a draft.
