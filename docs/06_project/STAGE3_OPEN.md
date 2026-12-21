# Stage 3 Completeness and Open Work — 2026-12-21

This report records Stage 3 in the 2026-12-21 working tree based on commit `09b7b17`. `T-026` is closed and approved. The human opened Harness v32 to disable the OpenCode runtime. The v31 M3 seal is historical; v32 is `UNSEALED` and awaits human review and reseal. The task registry still ends at `T-026`; the fleet contract remains a draft. See [Agentic System Completeness](AGENTIC_SYSTEM_COMPLETENESS.md) for the wider system status.

Evidence links under `.harness/` resolve in this workspace. That directory is gitignored, so a fresh checkout needs the evidence bundle supplied separately.

## Quick glance: Stage 3 technical completion

**2/7 technically complete (28.57%); 2/7 partial (28.57%); 3/7 without an adapter (42.86%).** The seven current technical slices have equal weight in this reporting metric. A slice counts as complete only when its stated local execution and auth path are proved. Focused tests count as partial. The user excluded OpenCode from the remaining Stage 3 scope on 2026-12-21; its existing local proof remains below for history and is outside this denominator. This is a progress metric, not human acceptance or release readiness.

| Slice | Local evidence | Technical state | Human task acceptance |
| --- | --- | --- | --- |
| Codex OCI dispatch (`T-019`) | Edited peer and trusted scoped verification passed with host session auth. | Complete locally | `T-019` plan active; no task-registry entry. |
| Two-peer scheduler (`T-026`) | Live Codex peers overlapped for `135.24s`; both reached the human-only merge queue. | Complete locally | `task:T-026 v2` approved. |
| Fleet batch checks (`S3-FLEET-01`) | Fleet code and focused `FLEET-AC-01..08` tests exist in the v31 sealed tree. | Partial: no registered-project run receipt. | Contract draft; no task ID. |
| OpenCode OCI adapter (excluded) | Historical pinned image, read-only socket probe, and edited peer with trusted scoped verification `PASS`; host auth reads an OpenRouter API key. | Outside the current seven-slice scope. The v32 working tree blocks schedule, dispatch, and direct peer entry points. | [Disablement review](../04_plans/active/stage3-opencode-disablement-draft.md) awaits human review and M3 reseal. The old receipt lists `__pycache__/*.pyc` changes. |
| Codex unattended renewal | Refresh hook tests cover locking and fail-closed checks. | Partial: no real expired-token renewal. | No approved renewal contract. |
| `agy` OCI adapter | No pinned image, credential path, or OCI proof. | Open | No adapter contract or task ID. |
| Claude OCI adapter | No pinned image, credential path, or OCI proof. | Open | No adapter contract or task ID. |
| `dsh` (DeepSeek Harness) OCI adapter | The user identified `dsh` as [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness). Its [headless profile](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/bundle/headless/README.md) emits JSON events, but its default profile disables stored account sign-in. No local `dsh` CLI, pinned image, or host-only auth proof exists. | Open | Select a version and a host-only account-auth path, then define and prove the OCI contract. |

The M3 v31 approval (`approvals.jsonl` seq 41) cites [historical formal evidence](../../.harness/runs/stage3-optionb-m3/m3_evidence.json) with TLA, Cedar, and Z3 all `PROVED`. Before the v32 unlock, a direct LF-normalized check matched **315/315** locked files, and the full Windows `tests_harness` run returned **458 passed, 11 skipped**. These are v31 baseline figures. The current v32 tree has [fresh formal evidence](../../.harness/runs/stage3-opencode-disablement-m3/m3_evidence.json) with all three verifiers `PROVED`; its read-only acceptance validator passed. The OpenCode disablement focused tests returned **43 passed, 1 skipped**; the final full `tests_harness` run returned **467 passed, 11 skipped, 0 failed**. Positive Codex tests use mocked dispatch; no post-change live Codex OCI run is recorded. The proposed ADR-0013 v6 hash causes `MEM-HASH-001` in `check-state` and `check-memory` until human approval. `guard-freeze` reports frozen-file changes while v32 is unsealed; strict lock proof follows human reseal.

## Completed baseline (`T-026`, closed & sealed at M3 v29)

- **`T-026` (`WT-AC-01`..`WT-AC-08`):** `done` and HITL-approved (`task:T-026 v2`, `e20ed8ad0e8c`, commit `7265e74`).
- **Hardened `paseo-slp` Codex runtime (commit `7371d42`):**
  - `oci_runtime.py`: `DEFAULT_WORKER_TIMEOUT_SECONDS = 600`, validated positive integer timeout, `docker wait` timeout, and `_validate_dispatch_inputs`.
  - `run_peer.py`: default `ProxyLimits(64, 262_144, 1_048_576, 32_000_000)` and configurable `worker_timeout_seconds`.
  - `host_proxy.py`: single DNS lookup with `_connect_pinned` global IP failover.
  - `worker/bridge.py` & `worker/Dockerfile`: `/usr/local/bin/s3-code-search` over `kernel.sock` in pinned image `sha256:cdd73125cf72611cf535a29f73631ed3d25511cda97ff609ea4612db6b9fb4fd` (`node@sha256:7d44e113...`, `@openai/codex@0.155.1`, no `git`).
  - `candidate.py` & `dispatch_cli.py`: `S3_CANDIDATE_TMPDIR` hybrid WSL/Windows verification and `slp-dispatch run|recover|status`.
  - `harness/config.yaml`: `outer_loop.enabled: true`, `isolation_mode: "git-worktree"`, `max_parallel_agents: 2`; `stage2.enabled` remains `false`.
- **Live Codex proof:** `.harness/evidence/t019_ro_socket_probe.json` (`EROFS` errno 30, `s3_code_search_status=200`) and `.harness/evidence/t026-live-two-peers.json` (disposable run `T026-LIVE-ANNIV-20261221`, `gpt-6.2-sol`, `overlap_observed=true`, `135.24s` overlap, both peers `ACCEPTED` into human-only `merge_queue`).

## Stage 3 Option B expansion (implemented under unlock v30; sealed at M3 v31)

- **Multi-project fleet (`S3-FLEET-01`, `FLEET-AC-01`..`08`):**
  - `harness/plugins/paseo-slp/scripts/fleet.py`: deterministic `plan_fleet`, fail-closed target validation (missing, symlink, traversal name, inaccessible, non-Git, duplicate repo, dirty worktree, invalid revision, wrong Odoo series), detached per-project worktree execution (`run_fleet`) with bounded output and cleanup, and selective `retry_fleet` preserving passing results.
  - `harness/plugins/paseo-slp/scripts/fleet_sync.py`: read-only `preview_fleet_sync` with canonical `plan_sha256` receipt and human-only `apply_fleet_sync` (blocks `ODOO_HARNESS_AGENT=1`, disabled `outer_loop`, stale receipts, and conflicts).
  - `harness/plugins/paseo-slp/scripts/fleet_cli.py` & `plugin.json`: mounts `odoo-harness slp-fleet plan|run|retry|preview|sync --preview|--apply` without adding write subcommands to `allowed_commands` (fail-closed under Core Cedar).
  - `harness/hooks/pre_tool_guard/legacy_guard.py`: blocks `odoo-harness slp-fleet sync --apply` for agents even when Cedar is inactive.
- **OpenCode OCI adapter (`apps-lab-s3-opencode-worker:1.19.6`):**
  - `worker/Dockerfile.opencode`, `worker/bridge_opencode.py`, and `.paseo-slp/s3-opencode-manifest.json` (`node@sha256:7d44e113...`, `opencode-ai@1.19.6`, `worker_image_id: sha256:1bd44f99ae8350b677e0e376c707b855701e56659b13ab5c43c7058c977f2a66`, `USER 1000:1000`, `git` absent, `OPENCODE_DISABLE_MODELS_FETCH=true`, `/usr/local/bin/s3-code-search`).
  - Historical v31 code included `host_auth.py` (`OpenCodeAuth`), `host_proxy.py` (allowlists `https://openrouter.ai/api/v1/chat/completions`), `oci_runtime.py` (`OPENCODE_ENDPOINTS`), `run_peer.py` (`OpenCodeHostConfig`, `run_opencode_peer`, shared `_run_peer_common`), `scheduler.py` (`MultiAdapterScheduleHost`, `run_multi_adapter_schedule`), and `dispatch_cli.py` multi-adapter flags. The v32 working tree retains these audit records but blocks OpenCode at runtime.
  - Live RO-socket probe (`.harness/evidence/t028_opencode_ro_socket_probe.json`): `llm.sock_reply="ok"`, `kernel.sock_reply="ok"`, both `unlink_errno=30` (`EROFS`), `s3_code_search_status=200` (`1762` bytes), `git_absent=true`, offline provider selection verified.
  - Live edited peer proof (`.harness/evidence/t028_opencode_live_peer.json`): task `T028-OPENCODE-LIVE` on disposable `anniversary_remind` (`base_commit: 225d8626693b10d7b82d52b27675be637b5ad203`, model `openrouter/free`, endpoint `https://openrouter.ai/api/v1/chat/completions`, `credentials_mounted: false`) returned `ACCEPTED` with `trusted_scoped_verify: "PASS"`. Note: container Python runs also created unit-scoped `__pycache__/*.pyc` files recorded in `changed_files` alongside `tests/test_reminder_dates_pure.py`.
  - Scope note: `OpenCodeAuth` reads an OpenRouter `type: "api"` key from the host. No subscription auth path was proved. The user excluded OpenCode from the remaining Stage 3 adapter contract on 2026-12-21; this implementation and proof remain historical evidence. The v32 working tree rejects OpenCode requests before reading that key.
- **Host-only Codex session refresh hook:**
  - `host_auth.py`: added `make_codex_cli_refresher`, lock-serialized single-flight refresh, cooldown guard, account-change fail-closed check, and still-expired fail-closed check; wired into `run_peer.py` and `dispatch_cli.py --enable-session-refresh`.
  - Limitation: the installed Codex CLI only exposes `codex login status` (no `refresh` subcommand), so unattended token renewal against a genuinely expiring JWT requires plugging in a renewing host command/process and remains unproved end-to-end.

## Open items

| Area | Current state | Next gate |
| --- | --- | --- |
| Harness seal after v32 unlock | Human unlock v32 is `UNSEALED`; `HARNESS_LOCK.sha256` is absent. Fresh TLA, Cedar, and Z3 evidence reports `PROVED`. The v31 lock and its 315/315 hash check are historical. | Human approves the updated ADR-0013 hash, reviews the scoped diff and proof, then runs the next human-only M3 seal (expected v33). |
| Task registry (`S3-FLEET-01` / Codex refresh) | Code and tests are implemented; `tasks.json` still lists `32/32` done (ending at `T-026`). OpenCode is excluded from the remaining contract. | Human assigns permanent IDs for in-scope work and records completion/approval if tracked in `tasks.json`. |
| Fleet remote sync | Preview and human-only apply guards are implemented; no remote apply receipt is linked to this review. | Accept the fleet contract and authorize each remote action explicitly before execution. |
| Remaining coding agents | `codex` has pinned OCI execution proof; `agy`, `claude`, and `dsh` (DeepSeek Harness) have no pinned image, auth path, or OCI boundary proof. The v32 working tree blocks OpenCode, which is outside the remaining scope. | Define and prove each in-scope adapter in a separate task; review and reseal the OpenCode change. |
| Codex unattended renewal | Hook, lock, cooldown, and fail-closed guards are unit-tested; no `codex login refresh` CLI subcommand exists on host. | Wire a real renewing host command/process and prove refresh across an expired JWT. |
| ADR-0013 v6 | The updated ADR records v32 OpenCode disablement and the current Codex pin. It remains proposed; the ledger covers the prior v5 hash. | Human approves this exact ADR hash before the next M3 seal. |
| Legacy `gm_account` baseline | Fails Stage 1 v27 rules (`12x ODOO19-SEC-002`, `XML-LAYOUT-010`, `DOCS-003`, `TEST-GAMING-001/003`, `CODE-COMMENT-001`, `CODE-HYG-002`); `workspace` circuit breaker remains `CIRCUIT_OPEN`. | Remediate in a dedicated task with human-approved waivers/contracts. |
| Stage 2 code validation | Remote CI/CD SSH runner connection remains unavailable; `stage2.enabled` remains `false`. | Restore SSH key/runner and complete Stage 2 evidence separately before promotion. |
| `T-019` record and document review | The T-019 plan remains active while absent from `tasks.json`; the [draft manifest](../../.harness/evidence/t019_accepted_gm_account_production/tech_spec.v1.json) records `pending_human`. Both drafts cite `AC-01` for `_is_integer`, although that AC covers exact allocation; the user guide says there is no workflow change. | Reconcile the task record. Decide whether `AC-01` is the right trace and whether the short user note meets the guide need before promoting either draft. |

Official CLI docs show candidate account sign-in paths: [Antigravity CLI cached sign-in for headless runs](https://antigravity.google/docs/cli/headless/), [Claude Code account sign-in and print mode](https://code.claude.com/docs/en/cli-reference), and [DeepSeek Harness account sign-in restored through a headless profile overlay](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/bundle/headless/README.md). Subscription eligibility is still unproved. These are contract inputs, not accepted OCI adapters. Each still needs a pinned CLI, host-only credential design, endpoint policy, and boundary proof.

No human merge or remote sync execution receipt is linked here. See [stage3-worktree-fleet-contracts-draft.md](../04_plans/active/stage3-worktree-fleet-contracts-draft.md) for accepted `T-026` and draft `S3-FLEET-01` criteria. Its original acceptance state precedes the current `outer_loop.enabled: true` setting.
