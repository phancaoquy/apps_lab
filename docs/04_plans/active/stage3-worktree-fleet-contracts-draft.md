# Stage 3 Worktree Contract and Fleet Draft

## Status

The human accepted WT-AC-01..08 for the worktree scheduler on 2026-12-18. The scheduler is task `T-026` in the project registry. This accepts the contract for implementation; it does not enable `outer_loop` or authorize a merge. The fleet section remains a review draft without a task ID.

Scope update, 2026-12-21: the human excluded OpenCode from the remaining Stage 3 adapter contract, then opened Harness v32 for a scoped runtime disablement. [OpenCode disablement review](stage3-opencode-disablement-draft.md) records the working-tree change and remaining seal gate. The earlier OpenCode implementation and proof below remain historical.

The archived Stage 3 criteria call for isolated per-slice Git worktrees, parallel agent dispatch, verification collection, a clean merge queue, and cross-project batch `premerge` / `verify` status aggregation with PR sync. Existing foundations include `runner.py` worktree-aware `_tool_root()`, `harness/projects.py` registration and sync, and `outer_loop` defaults with `enabled: false` and `isolation_mode: "git-worktree"`.

## Proposed order and dependencies

| Proposed ID | Contract | Depends on |
| --- | --- | --- |
| `T-026` (formerly `S3-WT-01`) | Local per-task worktree scheduling and result collection | T-019 combined trusted dispatch, handback acceptance, and scoped verification |
| `S3-FLEET-01` (draft) | Registered-project batch verification and sync reporting | `T-026`; existing project registry behavior reviewed before local fleet activation |

The fleet label still needs a task ID and scope decision before it enters `docs/06_project/tasks.json`. Codex is the first supported worker adapter under T-019. The remaining requested adapters are `agy`, `claude`, and `dsh` (DeepSeek Harness); each needs its own pinned CLI, subscription auth path, and isolation proof before support. An API key is optional. OpenCode is excluded from the remaining scope; the v32 working tree blocks its runtime entry points pending human reseal.

## `T-026` — Per-task worktree scheduler

### Accepted acceptance criteria

The first release may run at most **two Codex peers concurrently on the local host**. This cap is for the scheduler and must be enforced even if a broader Harness default is higher. A trusted host may add only verified handbacks to the merge queue. **Only the human reviewer may perform a merge**. Local live scheduling requires an explicit `outer_loop.enabled` opt-in and the local T-019 OCI, handback, and scoped-verification gates. Stage 2 tests code in the CI/CD path and does not host or gate local multi-agent execution. At the original T-026 acceptance, the main profile kept `outer_loop.enabled` false. The implementation status below records its later activation.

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
3. Original local activation gate: review the local Stage 1, OCI, and trusted handback results before enabling `outer_loop`. The local Codex scheduler now meets this gate and is enabled. Fleet worker activation remains separate. Remote Stage 2 code validation remains deferred until server connectivity returns; it is separate from local multi-agent execution.

At the original T-026 acceptance, the task-registry change did not change `harness/config.yaml`, project registrations, branches, or remotes. The two S3 plugins were already enabled under the human-approved S3-before-S2 exception. The parallel scheduler remained disabled at that point; the implementation status below records its later activation.

## T-026 implementation status (2026-12-21)

`slp-schedule` provides a read-only JSON preview, and `slp-dispatch` provides trusted `run|recover|status` host execution over the two-peer scheduler (`max_parallel_agents: 2`, `outer_loop.enabled: true` in `harness/config.yaml` with `stage2.enabled: false`). `plugin.json` adds read-only `allowed_commands` for `slp plan` and `slp-schedule`; `.paseo-slp/slp-routing.json` aligns `max_parallel_peers: 2`, `adapter: "codex"`, and `pinned_image_manifest: ".paseo-slp/s3-image-manifest.json"`.

On 2026-12-21 the runtime was hardened with configurable `ProxyLimits` (default `64` requests / `32 MB`), `docker wait` timeout (`DEFAULT_WORKER_TIMEOUT_SECONDS = 600`), single-lookup DNS pinning with global IP failover, in-container `s3-code-search` over `kernel.sock`, and `S3_CANDIDATE_TMPDIR` hybrid WSL/Windows candidate verification. The worker image was rebuilt from `node@sha256:7d44e113...` and `@openai/codex@0.155.1` (`sha256:cdd73125cf72611cf535a29f73631ed3d25511cda97ff609ea4612db6b9fb4fd`). The read-only socket probe passed (`EROFS` errno 30, `s3_code_search_status: 200`). Disposable run `T026-LIVE-ANNIV-20261221` dispatched two overlapping Codex OCI peers (`gpt-6.2-sol`, `135.24s` overlap) on disjoint `anniversary_remind` files; both passed trusted scoped verification into human-only merge queue entries (`.harness/evidence/t026-live-two-peers.json`).

Verification passed: Windows `tests_harness` **444 passed, 0 failed, 10 skipped** (`test_t019_candidate.py` re-run **11 passed**); WSL Linux socket/scheduler suite **131 passed, 0 failed, 0 skipped**; `verify-arch --verifier all --milestone M3` **PROVED** across `tla_tlc`, `cedar_policy`, and `z3_smt` (`.harness/runs/stage3-oci-hardening-m3/m3_evidence.json`). `T-026` was closed and HITL-approved (`task:T-026 v2`, `e20ed8ad0e8c`, commit `7265e74`) under M3 seal v29 (`a08fe65`).

## Option B expansion status (2026-12-21, Harness unlock v30)

- **`S3-FLEET-01` implementation (`FLEET-AC-01`..`08`):** implemented `fleet.py`, `fleet_sync.py`, and `fleet_cli.py`, mounted `odoo-harness slp-fleet plan|run|retry|preview|sync --preview|--apply` (without adding mutating subcommands to `allowed_commands`), and added `legacy_guard.py` protection against agent invocation of `slp-fleet sync --apply`. Unit tests live in `tests_harness/test_t027_fleet.py` (including traversal project-name rejection). Permanent task ID assignment in `tasks.json` remains a human registry step.
- **OpenCode OCI adapter (`apps-lab-s3-opencode-worker:1.19.6`):** implemented `Dockerfile.opencode`, `bridge_opencode.py`, `.paseo-slp/s3-opencode-manifest.json` (`sha256:1bd44f99ae8350b677e0e376c707b855701e56659b13ab5c43c7058c977f2a66`), `OpenCodeAuth`, OpenRouter allowlisting, `OPENCODE_ENDPOINTS`, `run_opencode_peer`, and `run_multi_adapter_schedule`. Proved via `.harness/evidence/t028_opencode_ro_socket_probe.json` (`EROFS` errno 30, `s3_code_search_status: 200`, `git_absent: true`) and `.harness/evidence/t028_opencode_live_peer.json` (`T028-OPENCODE-LIVE`, model `openrouter/free`, `ACCEPTED`, `trusted_scoped_verify: "PASS"`, `credentials_mounted: false`). `agy`, `claude`, and `dsh` remain unimplemented.
- **Host-only Codex session refresh hook:** added `make_codex_cli_refresher`, lock-serialized single-flight refresh, cooldown, and account-change/expiry fail-closed checks in `host_auth.py` wired via `dispatch_cli.py --enable-session-refresh`. Unit tests live in `tests_harness/test_t028_opencode_and_refresh.py`; because the installed CLI only provides `codex login status` (no `refresh` subcommand), unattended JWT renewal remains unproved end-to-end.
