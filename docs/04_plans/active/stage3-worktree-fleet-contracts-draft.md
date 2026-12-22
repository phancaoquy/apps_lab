# Stage 3 Worktree Contract and Fleet Draft

## Status

The human accepted WT-AC-01..08 for the worktree scheduler on 2026-12-18. The scheduler is task `T-026` in the project registry. This accepts the contract for implementation; it does not enable `outer_loop` or authorize a merge. The fleet contract remains reporting-only. Task `T-027` is `done` and HITL-approved (`task:T-027 v1`, `94e3e1aa0ba8`); `gm_community` consumer baseline remediation remains a separate repo effort.

Scope update, 2026-12-21: Harness v36 is unsealed after human approval of ADR-0014 v1 (`27484ab8eb06`). Fresh v36 M3 evidence has all three verifiers `PROVED` and passed acceptance validation (`bundle_sha256: f12b1ae3d7cbbfc78b5bdbb1fcd8fa9ccf80c1937e43c16a47fe36e60db85363`). The final full suite passed **515 tests, 11 skipped, 0 failed** (`455.56s`), and both live `AGY-AC-03` (`10/10` cases) and `AGY-AC-05` (`anniversary_remind`, `0` remaining goals) passed with `0` orphan worktrees. The Windows fleet fix uses process-only `core.longpaths=true`. The live fleet retry `S3-FLEET-LIVE-20261221-R2` completed with `status: FAIL` and 0 orphan worktrees. It found 78 unregistered addons and ignored `.agents/`. Keep this as consumer baseline debt; do not bulk-register addons or weaken `check-state`. ADR-0013 v6 remains unchanged.

Scope update, 2026-12-22: `ADR-0016 v1` (`d8339bcbf702`) and Harness v43 (`a2d6238`, `e27e319673d4`) sealed `@deepseek-ai/dsh@0.3.0-rc.4` (`sha256:e5c8211d5289b26a6321e026ecec9c0d024b20de2084f7f191fc701f3aea05ce`) with live [DSH-AC-06](../../../.harness/evidence/s3_dsh_ro_socket_probe.json) (`12/12` socket checks, matching `manifest_sha256`) and [DSH-AC-07](../../../.harness/evidence/s3_dsh_live_peer.json) (`ACCEPTED`, trusted verify `PASS`, `0` remaining goals, one human-owned queue entry, `0` orphans) receipts; ADR-0015 v1 (seq 52) stays unmodified. Harness v45 (`2da5cd0`, `1ee613474445`, fresh M3 `3/3 PROVED` `bundle_sha256: 854b5384275c9620b29ebd9a84def36b37cda8079fa0c5efc22e1ddb46df8f74`, full Windows `539 passed, 14 skipped, 0 failed`, live `AGY-AC-03` `10/10` with `coordinator_tool: deny` and `subagent_spawn: deny`) sealed the interactive Agy subagent, non-frozen doc, and non-approve CLI guardrails while keeping worker/FSM Core Cedar and human-only gates strict. Stage 3 remains **4/6 locally proved (66.67%)**, **1/6 closed by accepted constraint (16.67%)**, **1/6 partial (16.67%)**, and **0/6 open**. OpenCode is disabled and sealed; Claude is excluded. `T-027` (fleet) is `done` and HITL-approved (`task:T-027 v1`, `94e3e1aa0ba8`) as reporting-only while `gm_community` consumer baseline remediation remains separate.

The archived Stage 3 criteria call for isolated per-slice Git worktrees, parallel agent dispatch, verification collection, a clean merge queue, and cross-project batch `premerge` / `verify` status aggregation with PR sync. Existing foundations include `runner.py` worktree-aware `_tool_root()`, `harness/projects.py` registration and sync, and `outer_loop` defaults with `enabled: false` and `isolation_mode: "git-worktree"`.

## Proposed order and dependencies

| Proposed ID | Contract | Depends on |
| --- | --- | --- |
| `T-026` (formerly `S3-WT-01`) | Local per-task worktree scheduling and result collection | T-019 combined trusted dispatch, handback acceptance, and scoped verification |
| `T-027` (`S3-FLEET-01`) | Registered-project batch verification and sync reporting | `T-026`; `done` and HITL-approved (`task:T-027 v1`, `94e3e1aa0ba8`, reporting-only) |

Task `T-027` is `done` and HITL-approved (`task:T-027 v1`, `94e3e1aa0ba8`) as reporting-only; `gm_community` onboarding remains separate. Scope is reporting-only `plan`, `preview`, and `run`; do not use `slp-fleet sync --apply`. The human excluded OpenCode and Claude from active Stage 3 scope. ADR-0014 v1 and ADR-0015 v1 are approved; `S3-AGY-01` and `S3-DSH-01` have local implementation and live proof. Codex unattended renewal is closed as accepted fail-closed behavior.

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
2. Completed and approved as `T-027` (`task:T-027 v1`, `94e3e1aa0ba8`): reporting-only fleet verification (`gm_community` baseline remediation kept separate). Keep remote sync reporting-only.
3. Original local activation gate: review the local Stage 1, OCI, and trusted handback results before enabling `outer_loop`. The local Codex scheduler now meets this gate and is enabled. Fleet worker activation remains separate. Remote Stage 2 code validation remains deferred until server connectivity returns; it is separate from local multi-agent execution.

## Human review commands and reconciliation

Task `T-027` is `done` and HITL-approved (`task:T-027 v1`, `94e3e1aa0ba8`) as reporting-only. Keep S3-FLEET-01 reporting-only; do not run `slp-fleet sync --apply`. `gm_community` baseline remediation (78 unregistered addons and ignored `.agents/`) stays a separate consumer-repo task.

`T-019` has no task row and no auto-approval command. The technical draft says `_is_integer` accepts integers but excludes `bool`, and the live peer added only a docstring. The user-guide draft explains why `true` and `false` are excluded and says the workflow does not change. Both are `pending_human` smoke artifacts. The human can choose to accept the drafts as review artifacts, request edits to either, or decline them. If task tracking is needed, first define the T-019 ACs and title, then run `uv run odoo-harness task add` with those human-approved values and check the generated ID. Only a real row can be started, marked done, and approved. `doc-draft` creates `pending_human` drafts; the module `docs release` command is unrelated.

Harness v45 is sealed at `2da5cd0` (`1ee613474445`). Stage 2, production release, and remote sync remain separate gates. `T-027` acceptance covers reporting-only verification, not a consumer `premerge` `PASS`.

At the original T-026 acceptance, the task-registry change did not change `harness/config.yaml`, project registrations, branches, or remotes. The two S3 plugins were already enabled under the human-approved S3-before-S2 exception. The parallel scheduler remained disabled at that point; the implementation status below records its later activation.

## T-026 implementation status (2026-12-21)

`slp-schedule` provides a read-only JSON preview, and `slp-dispatch` provides trusted `run|recover|status` host execution over the two-peer scheduler (`max_parallel_agents: 2`, `outer_loop.enabled: true` in `harness/config.yaml` with `stage2.enabled: false`). `plugin.json` adds read-only `allowed_commands` for `slp plan` and `slp-schedule`; `.paseo-slp/slp-routing.json` aligns `max_parallel_peers: 2`, `adapter: "codex"`, and `pinned_image_manifest: ".paseo-slp/s3-image-manifest.json"`.

On 2026-12-21 the runtime was hardened with configurable `ProxyLimits` (default `64` requests / `32 MB`), `docker wait` timeout (`DEFAULT_WORKER_TIMEOUT_SECONDS = 600`), single-lookup DNS pinning with global IP failover, in-container `s3-code-search` over `kernel.sock`, and `S3_CANDIDATE_TMPDIR` hybrid WSL/Windows candidate verification. The worker image was rebuilt from `node@sha256:7d44e113...` and `@openai/codex@0.155.1` (`sha256:cdd73125cf72611cf535a29f73631ed3d25511cda97ff609ea4612db6b9fb4fd`). The read-only socket probe passed (`EROFS` errno 30, `s3_code_search_status: 200`). Disposable run `T026-LIVE-ANNIV-20261221` dispatched two overlapping Codex OCI peers (`gpt-6.2-sol`, `135.24s` overlap) on disjoint `anniversary_remind` files; both passed trusted scoped verification into human-only merge queue entries (`.harness/evidence/t026-live-two-peers.json`).

Verification passed: Windows `tests_harness` **444 passed, 0 failed, 10 skipped** (`test_t019_candidate.py` re-run **11 passed**); WSL Linux socket/scheduler suite **131 passed, 0 failed, 0 skipped**; `verify-arch --verifier all --milestone M3` **PROVED** across `tla_tlc`, `cedar_policy`, and `z3_smt` (`.harness/runs/stage3-oci-hardening-m3/m3_evidence.json`). `T-026` was closed and HITL-approved (`task:T-026 v2`, `e20ed8ad0e8c`, commit `7265e74`) under M3 seal v29 (`a08fe65`).

## Option B expansion status (2026-12-21, Harness unlock v30)

- **`S3-FLEET-01` implementation (`FLEET-AC-01`..`08`):** implemented `fleet.py`, `fleet_sync.py`, and `fleet_cli.py`, mounted `odoo-harness slp-fleet plan|run|retry|preview|sync --preview|--apply` (without adding mutating subcommands to `allowed_commands`), and added `legacy_guard.py` protection against agent invocation of `slp-fleet sync --apply`. Unit tests live in `tests_harness/test_t027_fleet.py` (including traversal project-name rejection). Permanent task ID assignment in `tasks.json` remains a human registry step.
- **OpenCode OCI adapter (`apps-lab-s3-opencode-worker:1.19.6`):** implemented `Dockerfile.opencode`, `bridge_opencode.py`, `.paseo-slp/s3-opencode-manifest.json` (`sha256:1bd44f99ae8350b677e0e376c707b855701e56659b13ab5c43c7058c977f2a66`), `OpenCodeAuth`, OpenRouter allowlisting, `OPENCODE_ENDPOINTS`, `run_opencode_peer`, and `run_multi_adapter_schedule`. Proved via `.harness/evidence/t028_opencode_ro_socket_probe.json` (`EROFS` errno 30, `s3_code_search_status: 200`, `git_absent: true`) and `.harness/evidence/t028_opencode_live_peer.json` (`T028-OPENCODE-LIVE`, model `openrouter/free`, `ACCEPTED`, `trusted_scoped_verify: "PASS"`, `credentials_mounted: false`). This paragraph records the historical v30 state; OpenCode is now disabled and sealed, AGY and DSH have separate local proofs, and Claude remains excluded.
- **Host-only Codex session refresh hook:** added `make_codex_cli_refresher`, lock-serialized single-flight refresh, cooldown, and account-change/expiry fail-closed checks in `host_auth.py` wired via `dispatch_cli.py --enable-session-refresh`. Unit tests live in `tests_harness/test_t028_opencode_and_refresh.py`; because the installed CLI only provides `codex login status` (no `refresh` subcommand), unattended JWT renewal remains unproved end-to-end.

## T-019 document reconciliation

The evidence directory `.harness/evidence/t019_accepted_gm_account_production/` contains two generated drafts: `docs/technical/gm_account.md` and `docs/user-guide/gm_account.md`. Both are marked `pending_human`; they are smoke artifacts, not released docs. The `draft.py` path was audited and is sound. The human should inspect both drafts, choose whether to accept or revise each, then reconcile the task registry. Do not approve `T-019` until a real row exists.

The technical draft describes the generated `gm_account` technical contract. The user guide draft describes the user-facing behavior and says the workflow does not change. Keep the two draft outcomes separate in the human review. Exact registry commands must be taken from the current Harness CLI help and task-add output; this draft does not assign a task row or approval.
