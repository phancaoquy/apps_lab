# Stage 3 Completeness and Open Work — 2026-12-21

This report records Stage 3 after Harness v35 was sealed at `c27f6cb09c43` on 2026-12-21 at 12:02:43Z, after commits `6ccc8de` and `8cc8f73`. The suite result was 486 passed, 11 skipped, and 0 failed; M3 evidence is 3/3 `PROVED`. `T-026` remains closed and approved; the task registry ends at `T-026`, so neither `T-027` nor `T-019` has a task row. The live `gm_community` fleet retry (`S3-FLEET-LIVE-20261221-R2`) completed in 501.40s with structured `FAIL` and clean teardown. See [Agentic System Completeness](AGENTIC_SYSTEM_COMPLETENESS.md) for system status.

Evidence links under `.harness/` resolve in this workspace. That directory is gitignored, so a fresh checkout needs the evidence bundle supplied separately.

## Quick glance: Stage 3 technical completion

**2/6 technically complete (33.33%); 2/6 partial (33.33%); 2/6 open (33.33%).** The six active technical slices have equal weight in this reporting metric. A slice counts as complete only when its stated local execution and auth path are proved. Focused tests count as partial. The human excluded OpenCode and Claude from active Stage 3 scope on 2026-12-21. OpenCode's old implementation and sealed runtime disablement remain below as history; Claude exclusion is not an implemented runtime disablement. This is a progress metric, not human acceptance or release readiness.

| Slice | Local evidence | Technical state | Human task acceptance |
| --- | --- | --- | --- |
| Codex OCI dispatch (`T-019`) | Edited peer and trusted scoped verification passed with host session auth. | Complete locally | `T-019` plan active; no task-registry entry. |
| Two-peer scheduler (`T-026`) | Live Codex peers overlapped for `135.24s`; both reached the human-only merge queue. | Complete locally | `task:T-026 v2` approved. |
| Fleet batch checks (`S3-FLEET-01`) | Project list is `IN_SYNC`; plan is `READY`; preview is a no-op. First live attempt (`S3-FLEET-LIVE-20261221`) failed checkout at 51.22s with Windows `Filename too long`; report status was `worktree_creation_failed`, exit 128, and cleanup completed. Retry `S3-FLEET-LIVE-20261221-R2` completed in 501.40s (`cli_exit: 0`, `status: FAIL`, 0 orphan worktrees) at `.harness/runs/s3-fleet/S3-FLEET-LIVE-20261221-R2/report.json`; the consumer run found 78 unregistered addons and ignored `.agents/`. | Partial: checkout/cleanup works, while the consumer's registered-addon baseline causes the structured failure. Do not bulk-register or weaken `check-state`. | Contract draft; task row and human acceptance pending. |
| OpenCode OCI adapter (excluded) | Historical pinned image, read-only socket probe, and edited peer with trusted scoped verification `PASS`; host auth reads an OpenRouter API key. | Outside current scope; runtime disablement is included in sealed v35. | [Disablement review](../04_plans/active/stage3-opencode-disablement-draft.md) retains the audit record. The old receipt lists `__pycache__/*.pyc` changes. |
| Codex unattended renewal | Refresh hook tests cover locking and fail-closed checks. | Partial: no real expired-token renewal. | Proposed human choice: accept fail-closed behavior and close this item, or approve a separate real renewal contract. |
| `agy` adapter | Proposed [S3-AGY-01](../04_plans/active/s3-agy-01-adapter-draft.md) uses Host-Worktree, hash-verified `.agents/hooks.json` / Core Cedar `PreToolUse`, and trusted lead handback. The [headless probe](../../.harness/evidence/s3_agy_headless_hook_probe.json) found a fail-open hook command: forbidden read and write calls succeeded by default. | Open: `AGY-AC-03` failed; implementation and a passing live rerun remain gates. | ADR-0014 is proposed; human approval and v36 unlock are required before implementation. |
| `dsh` (DeepSeek Harness) adapter | The [headless profile](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/bundle/headless/README.md) emits JSON events, but headless mode requires `DEEPSEEK_API_KEY`; it does not use subscription sign-in. | Open | Defer or cut unless a human selects API-key OCI mode and its trust contract. |
| Claude | Excluded from active Stage 3 scope by the human on 2026-12-21. | Excluded | This is a scope decision; no runtime disablement is claimed. |

Historical v31 figures and v32 OpenCode proofs follow. Harness v35 is sealed at `c27f6cb09c43` (2026-12-21T12:02:43Z; commits `6ccc8de` + `8cc8f73`). M3 evidence is 3/3 `PROVED`; `tests_harness` returned **486 passed, 11 skipped, 0 failed** (461.43s). Ruff `--select F` passed on the nine touched files and full Ruff passed on the new consumer tests; default Ruff had 360 baseline findings versus 366 at HEAD, with zero introduced findings. ADR-0013 v6 was approved at sequence 43 (`2cca0ecf37bd`) and remains unchanged.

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
| Harness seal | v35 is `SEALED` at `c27f6cb09c43`; M3 evidence is 3/3 `PROVED`. | No reseal action remains for v35. |
| Task registry (`S3-FLEET-01` / Codex refresh) | Code and tests are implemented; `tasks.json` still lists `32/32` done (ending at `T-026`). OpenCode is excluded from the remaining contract. | Human assigns permanent IDs for in-scope work and records completion/approval if tracked in `tasks.json`. |
| Fleet remote sync | Preview and human-only apply guards are implemented; no remote apply receipt is linked to this review. | Accept the fleet contract and authorize each remote action explicitly before execution. |
| Remaining coding agents | `codex` has pinned OCI execution proof; `agy` is planned under ADR-0014, but its default headless hook probe failed; `dsh` headless mode requires `DEEPSEEK_API_KEY`. Claude and OpenCode are excluded from active scope. | Review the `agy` probe and ADR-0014; defer or cut `dsh` unless a human selects API-key OCI mode. |
| Codex unattended renewal | Hook, lock, cooldown, and fail-closed guards are unit-tested; no real expired-token renewal proof exists. | Human choice: accept fail-closed behavior and close this item, or approve a separate renewal contract. |
| ADR-0013 v6 | Approved in ledger sequence 43 (`2cca0ecf37bd`). | Keep unchanged. |
| Legacy `gm_account` baseline | Fails Stage 1 v27 rules (`12x ODOO19-SEC-002`, `XML-LAYOUT-010`, `DOCS-003`, `TEST-GAMING-001/003`, `CODE-COMMENT-001`, `CODE-HYG-002`); `workspace` circuit breaker remains `CIRCUIT_OPEN`. | Remediate in a dedicated task with human-approved waivers/contracts. |
| Stage 2 code validation | Remote CI/CD SSH runner connection remains unavailable; `stage2.enabled` remains `false`. | Restore SSH key/runner and complete Stage 2 evidence separately before promotion. |
| `T-019` record and document review | The technical and user-guide drafts under `.harness/evidence/t019_accepted_gm_account_production/docs/` are `pending_human` smoke artifacts. The `draft.py` path was audited and is sound. | Human reviews each draft, chooses accept or revise, and reconciles the task registry. Do not treat the generated drafts as released docs. |

The prior account-auth research remains historical. It does not override the later scope decision: Claude is excluded, `dsh` headless mode requires an API key, and `agy` has a proposed Host-Worktree contract. These are not accepted adapters until their stated human and proof gates pass.

S3-FLEET-01 is reporting-only. The `gm_community` consumer branch is committed at `5174f59383621a309fde7a35e25dec0b105774e8` (`chore/install-odoo-harness`); `main` remains at `18ce3176315ac3c50f623d9c0dbdaf9917593274`. Retry `S3-FLEET-LIVE-20261221-R2` completed in 501.40s (`cli_exit: 0`, `status: FAIL`) with clean worktree teardown and 0 orphan worktrees. The live consumer report lists 78 unregistered addons and ignored `.agents/`. No run invokes `slp-fleet sync --apply`. Task registration and human acceptance remain open. See [stage3-worktree-fleet-contracts-draft.md](../04_plans/active/stage3-worktree-fleet-contracts-draft.md) for the criteria and T-027 registration commands.
