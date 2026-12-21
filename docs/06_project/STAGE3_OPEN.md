# Stage 3 Open Work — 2026-12-21

This report records the Stage 3 state after closing `T-026` (commit `7265e74`, M3 v29 seal `a08fe65`) and implementing the Stage 3 Option B expansion under Harness unlock v30: multi-project fleet orchestration (`S3-FLEET-01`), the pinned OpenCode OCI adapter, and the host-only Codex session refresh hook. It does not seal the Harness, register new task IDs in `tasks.json`, or authorize remote merges/pushes.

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

## Stage 3 Option B expansion (under Harness unlock v30)

- **Multi-project fleet (`S3-FLEET-01`, `FLEET-AC-01`..`08`):**
  - `harness/plugins/paseo-slp/scripts/fleet.py`: deterministic `plan_fleet`, fail-closed target validation (missing, symlink, traversal name, inaccessible, non-Git, duplicate repo, dirty worktree, invalid revision, wrong Odoo series), detached per-project worktree execution (`run_fleet`) with bounded output and cleanup, and selective `retry_fleet` preserving passing results.
  - `harness/plugins/paseo-slp/scripts/fleet_sync.py`: read-only `preview_fleet_sync` with canonical `plan_sha256` receipt and human-only `apply_fleet_sync` (blocks `ODOO_HARNESS_AGENT=1`, disabled `outer_loop`, stale receipts, and conflicts).
  - `harness/plugins/paseo-slp/scripts/fleet_cli.py` & `plugin.json`: mounts `odoo-harness slp-fleet plan|run|retry|preview|sync --preview|--apply` without adding write subcommands to `allowed_commands` (fail-closed under Core Cedar).
  - `harness/hooks/pre_tool_guard/legacy_guard.py`: blocks `odoo-harness slp-fleet sync --apply` for agents even when Cedar is inactive.
- **OpenCode OCI adapter (`apps-lab-s3-opencode-worker:1.19.6`):**
  - `worker/Dockerfile.opencode`, `worker/bridge_opencode.py`, and `.paseo-slp/s3-opencode-manifest.json` (`node@sha256:7d44e113...`, `opencode-ai@1.19.6`, `worker_image_id: sha256:1bd44f99ae8350b677e0e376c707b855701e56659b13ab5c43c7058c977f2a66`, `USER 1000:1000`, `git` absent, `OPENCODE_DISABLE_MODELS_FETCH=true`, `/usr/local/bin/s3-code-search`).
  - `host_auth.py` (`OpenCodeAuth`), `host_proxy.py` (allowlists `https://openrouter.ai/api/v1/chat/completions`), `oci_runtime.py` (`SUPPORTED_ADAPTERS = {"codex", "opencode"}`, `OPENCODE_ENDPOINTS`), `run_peer.py` (`OpenCodeHostConfig`, `run_opencode_peer`, shared `_run_peer_common`), `scheduler.py` (`MultiAdapterScheduleHost`, `run_multi_adapter_schedule`), and `dispatch_cli.py` multi-adapter flags.
  - Live RO-socket probe (`.harness/evidence/t028_opencode_ro_socket_probe.json`): `llm.sock_reply="ok"`, `kernel.sock_reply="ok"`, both `unlink_errno=30` (`EROFS`), `s3_code_search_status=200` (`1762` bytes), `git_absent=true`, offline provider selection verified.
  - Live edited peer proof (`.harness/evidence/t028_opencode_live_peer.json`): task `T028-OPENCODE-LIVE` on disposable `anniversary_remind` (`base_commit: 225d8626693b10d7b82d52b27675be637b5ad203`, model `openrouter/free`, endpoint `https://openrouter.ai/api/v1/chat/completions`, `credentials_mounted: false`) returned `ACCEPTED` with `trusted_scoped_verify: "PASS"`. Note: container Python runs also created unit-scoped `__pycache__/*.pyc` files recorded in `changed_files` alongside `tests/test_reminder_dates_pure.py`.
- **Host-only Codex session refresh hook:**
  - `host_auth.py`: added `make_codex_cli_refresher`, lock-serialized single-flight refresh, cooldown guard, account-change fail-closed check, and still-expired fail-closed check; wired into `run_peer.py` and `dispatch_cli.py --enable-session-refresh`.
  - Limitation: the installed Codex CLI only exposes `codex login status` (no `refresh` subcommand), so unattended token renewal against a genuinely expiring JWT requires plugging in a renewing host command/process and remains unproved end-to-end.

## Open items

| Area | Current state | Next gate |
| --- | --- | --- |
| Harness seal (M3 v31) | Harness is `UNSEALED` from v30 with Option B changes ready for review and fresh M3 formal evidence. | Human reviews diff & evidence, runs `approve harness --m3-evidence <dir>/m3_evidence.json --by phancaoquy`, commits, and runs `guard-freeze --strict-lock`. |
| Task registry (`S3-FLEET-01` / OpenCode+refresh) | Code and tests are implemented; `tasks.json` still lists `32/32` done (ending at `T-026`). | Human assigns permanent IDs (e.g. `T-027`, `T-028`) and records completion/approval if tracked in `tasks.json`. |
| Remaining coding agents | `codex` and `opencode` are proved in pinned OCI images; `agy`, `claude`, and `dsh` have no pinned image, auth path, or OCI boundary proof. | Define and prove each remaining adapter in a separate task. |
| Codex unattended renewal | Hook, lock, cooldown, and fail-closed guards are unit-tested; no `codex login refresh` CLI subcommand exists on host. | Wire a real renewing host command/process and prove refresh across an expired JWT. |
| Legacy `gm_account` baseline | Fails Stage 1 v27 rules (`12x ODOO19-SEC-002`, `XML-LAYOUT-010`, `DOCS-003`, `TEST-GAMING-001/003`, `CODE-COMMENT-001`, `CODE-HYG-002`); `workspace` circuit breaker remains `CIRCUIT_OPEN`. | Remediate in a dedicated task with human-approved waivers/contracts. |
| Stage 2 code validation | Remote CI/CD SSH runner connection remains unavailable; `stage2.enabled` remains `false`. | Restore SSH key/runner and complete Stage 2 evidence separately before promotion. |
| `T-019` record and document review | The T-019 plan remains active while absent from `tasks.json`; two `doc-pipeline` drafts remain `pending_human`. | Reconcile the task record and review the drafts separately. |

No peer edit or remote fleet sync action was merged into or pushed from the main repository. See [stage3-worktree-fleet-contracts-draft.md](../04_plans/active/stage3-worktree-fleet-contracts-draft.md) for accepted `T-026` and draft `S3-FLEET-01` criteria.
