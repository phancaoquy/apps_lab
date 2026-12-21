# Stage 3 Completeness and Open Work — 2026-12-21

This report records Stage 3 after the v33 M3 seal (`e10889cfcc8b`, approval sequence 44) and the human-opened v34 window. v34 remains `UNSEALED` for scoped S3-FLEET-01 timeout/cleanup and consumer-repo parity fixes. `T-026` remains closed and approved; the task registry ends at `T-026`, so neither `T-027` nor `T-019` has a task row. Fresh v34 M3 evidence has all three verifiers `PROVED` and passes its acceptance validator. The live `gm_community` fleet retry (`S3-FLEET-LIVE-20261221-R2`) completed in 501.40s with structured `FAIL` and clean teardown. See [Agentic System Completeness](AGENTIC_SYSTEM_COMPLETENESS.md) for system status.

Evidence links under `.harness/` resolve in this workspace. That directory is gitignored, so a fresh checkout needs the evidence bundle supplied separately.

## Quick glance: Stage 3 technical completion

**2/7 technically complete (28.57%); 2/7 partial (28.57%); 3/7 without an adapter (42.86%).** The seven current technical slices have equal weight in this reporting metric. A slice counts as complete only when its stated local execution and auth path are proved. Focused tests count as partial. The user excluded OpenCode from the remaining Stage 3 scope on 2026-12-21; its existing local proof remains below for history and is outside this denominator. This is a progress metric, not human acceptance or release readiness.

| Slice | Local evidence | Technical state | Human task acceptance |
| --- | --- | --- | --- |
| Codex OCI dispatch (`T-019`) | Edited peer and trusted scoped verification passed with host session auth. | Complete locally | `T-019` plan active; no task-registry entry. |
| Two-peer scheduler (`T-026`) | Live Codex peers overlapped for `135.24s`; both reached the human-only merge queue. | Complete locally | `task:T-026 v2` approved. |
| Fleet batch checks (`S3-FLEET-01`) | Project list is `IN_SYNC`; plan is `READY`; preview is a no-op. First live attempt (`S3-FLEET-LIVE-20261221`) failed checkout at 51.22s with Windows `Filename too long`; report status was `worktree_creation_failed`, exit 128, and cleanup completed. Retry `S3-FLEET-LIVE-20261221-R2` completed in 501.40s (`cli_exit: 0`, `status: FAIL`, 0 orphan worktrees) at `.harness/runs/s3-fleet/S3-FLEET-LIVE-20261221-R2/report.json` (78 unregistered addons + `.agents/` gitignored in consumer). | Partial: first attempt proved structured checkout failure and cleanup; retry result pending. The consumer has 80 unregistered legacy addons. | Contract draft; task row and human acceptance pending. |
| OpenCode OCI adapter (excluded) | Historical pinned image, read-only socket probe, and edited peer with trusted scoped verification `PASS`; host auth reads an OpenRouter API key. | Outside current scope; runtime disablement is covered by sealed v33. | [Disablement review](../04_plans/active/stage3-opencode-disablement-draft.md) records v33 and the current v34 window. The old receipt lists `__pycache__/*.pyc` changes. |
| Codex unattended renewal | Refresh hook tests cover locking and fail-closed checks. | Partial: no real expired-token renewal. | No approved renewal contract. |
| `agy` OCI adapter | No pinned image, credential path, or OCI proof. | Open | No adapter contract or task ID. |
| Claude OCI adapter | No pinned image, credential path, or OCI proof. | Open | No adapter contract or task ID. |
| `dsh` (DeepSeek Harness) OCI adapter | The user identified `dsh` as [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness). Its [headless profile](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/bundle/headless/README.md) emits JSON events, but its default profile disables stored account sign-in. No local `dsh` CLI, pinned image, or host-only auth proof exists. | Open | Select a version and a host-only account-auth path, then define and prove the OCI contract. |

The v31 figures and v32 OpenCode proofs below are historical. Harness v33 sealed at approval sequence 44 (`e10889cfcc8b`); v34 is open for fleet timeout/cleanup and consumer parity fixes. `check-state` and `check-memory` pass. Fresh M3 evidence has all three verifiers `PROVED`, and the acceptance validator passes. Final full `tests_harness` returned **486 passed, 11 skipped, 0 failed** (461.43s). Ruff `--select F` passes on the nine touched files and full Ruff passes on the new consumer tests; default Ruff has 360 baseline findings versus 366 at HEAD, with zero introduced findings. ADR-0013 v6 was approved at sequence 43 (`2cca0ecf37bd`) and remains unchanged.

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
| Harness seal after v33 | v33 is sealed; v34 is `UNSEALED`. Fresh M3 evidence proves all three verifiers and passes validation. | Review the live fleet result and report findings, then use the human-only v35 reseal command in the fleet contract draft. |
| Task registry (`S3-FLEET-01` / Codex refresh) | Code and tests are implemented; `tasks.json` still lists `32/32` done (ending at `T-026`). OpenCode is excluded from the remaining contract. | Human assigns permanent IDs for in-scope work and records completion/approval if tracked in `tasks.json`. |
| Fleet remote sync | Preview and human-only apply guards are implemented; no remote apply receipt is linked to this review. | Accept the fleet contract and authorize each remote action explicitly before execution. |
| Remaining coding agents | `codex` has pinned OCI execution proof; `agy`, `claude`, and `dsh` (DeepSeek Harness) have no pinned image, auth path, or OCI boundary proof. The v32 working tree blocks OpenCode, which is outside the remaining scope. | Define and prove each in-scope adapter in a separate task; review and reseal the OpenCode change. |
| Codex unattended renewal | Hook, lock, cooldown, and fail-closed guards are unit-tested; no `codex login refresh` CLI subcommand exists on host. | Wire a real renewing host command/process and prove refresh across an expired JWT. |
| ADR-0013 v6 | Approved in ledger sequence 43 (`2cca0ecf37bd`). | Keep unchanged during v34; no ADR approval is needed for this scoped fix. |
| Legacy `gm_account` baseline | Fails Stage 1 v27 rules (`12x ODOO19-SEC-002`, `XML-LAYOUT-010`, `DOCS-003`, `TEST-GAMING-001/003`, `CODE-COMMENT-001`, `CODE-HYG-002`); `workspace` circuit breaker remains `CIRCUIT_OPEN`. | Remediate in a dedicated task with human-approved waivers/contracts. |
| Stage 2 code validation | Remote CI/CD SSH runner connection remains unavailable; `stage2.enabled` remains `false`. | Restore SSH key/runner and complete Stage 2 evidence separately before promotion. |
| `T-019` record and document review | The T-019 plan remains active while absent from `tasks.json`; the [draft manifest](../../.harness/evidence/t019_accepted_gm_account_production/tech_spec.v1.json) records `pending_human`. Both drafts cite `AC-01` for `_is_integer`, although that AC covers exact allocation; the user guide says there is no workflow change. | Reconcile the task record. Decide whether `AC-01` is the right trace and whether the short user note meets the guide need before promoting either draft. |

Official CLI docs show candidate account sign-in paths: [Antigravity CLI cached sign-in for headless runs](https://antigravity.google/docs/cli/headless/), [Claude Code account sign-in and print mode](https://code.claude.com/docs/en/cli-reference), and [DeepSeek Harness account sign-in restored through a headless profile overlay](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/bundle/headless/README.md). Subscription eligibility is still unproved. These are contract inputs, not accepted OCI adapters. Each still needs a pinned CLI, host-only credential design, endpoint policy, and boundary proof.

S3-FLEET-01 is reporting-only. The `gm_community` consumer branch is committed at `5174f59383621a309fde7a35e25dec0b105774e8` (`chore/install-odoo-harness`); `main` remains at `18ce3176315ac3c50f623d9c0dbdaf9917593274`. The first live run failed at checkout with a structured failure and clean teardown; retry `S3-FLEET-LIVE-20261221-R2` completed in 501.40s with structured `FAIL` and clean worktree teardown. No run invokes `slp-fleet sync --apply`. The final result, task row, and human acceptance remain open. See [stage3-worktree-fleet-contracts-draft.md](../04_plans/active/stage3-worktree-fleet-contracts-draft.md) for the criteria and human commands.
