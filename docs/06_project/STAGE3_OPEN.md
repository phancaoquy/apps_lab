# Stage 3 Completeness and Open Work — 2026-12-22

Harness v40 is unsealed at `2740f95` after human approval of ADR-0015 v1 (ledger sequence 52). The DSH OCI adapter passed its separate live read-only socket and edited-peer probes. Fresh M3 formal evidence has all three verifiers `PROVED` and passed acceptance validation (`bundle_sha256: 1445b4a5b9514cdc0e31c47c61ac90e346ace98af21aea9b1b52cf5a2af90b1f`); its runtime receipt fields cover the Codex baseline, not DSH. The WSL socket/OCI suite returned `92 passed, 0 failed, 0 skipped`; the full Windows harness suite returned `537 passed, 14 skipped, 0 failed`. Harness v41 reseal is pending human review. `T-027` remains registered but not accepted or closed. See [Agentic System Completeness](AGENTIC_SYSTEM_COMPLETENESS.md) for current scope.

Evidence links under `.harness/` resolve in this workspace. That directory is gitignored, so a fresh checkout needs the evidence bundle supplied separately.

## Quick glance: Stage 3 technical completion

**4/6 locally proved (66.67%); 1/6 closed by accepted constraint (16.67%); 1/6 partial (16.67%); 0/6 open.** The six active technical slices have equal weight in this reporting metric. Codex OCI, the two-peer scheduler, `agy 1.6.1` Host-Worktree+Cedar, and `@deepseek-ai/dsh@0.2.2-rc.5` OCI have local execution and auth proofs. Fleet remains partial, and Codex unattended renewal is closed as accepted fail-closed behavior. The human excluded OpenCode (disabled and sealed) and Claude from active Stage 3 scope. This is a progress metric, not human acceptance or release readiness.

| Slice | Local evidence | Technical state | Human task acceptance |
| --- | --- | --- | --- |
| Codex OCI dispatch (`T-019`) | Edited peer and trusted scoped verification passed with host session auth. | Complete locally | `T-019` plan active; no task-registry entry. |
| Two-peer scheduler (`T-026`) | Live Codex peers overlapped for `135.24s`; both reached the human-only merge queue. | Complete locally | `task:T-026 v2` approved. |
| Fleet batch checks (`S3-FLEET-01`) | Project list is `IN_SYNC`; plan is `READY`; preview is a no-op. First live attempt failed checkout with Windows `Filename too long`. Retry `S3-FLEET-LIVE-20261221-R2` completed with `status: FAIL`, 0 orphan worktrees, 78 unregistered addons, and ignored `.agents/`. | Partial: checkout/cleanup works; the consumer baseline causes the structured failure. Do not bulk-register or weaken `check-state`. | `T-027` registered; human acceptance remains pending. |
| OpenCode OCI adapter (excluded) | Historical pinned image, read-only socket probe, and edited peer with trusted scoped verification `PASS`; host auth reads an OpenRouter API key. | Outside current scope; runtime disablement is included in sealed v35. | [Disablement review](../04_plans/active/stage3-opencode-disablement-draft.md) retains the audit record. The old receipt lists `__pycache__/*.pyc` changes. |
| Codex unattended renewal | Single-use refresh tokens make concurrent host refresh unsafe for active Codex sessions. | Closed: the human accepted existing fail-closed behavior; no unattended renewal is claimed. | Reopen only under a separate human-approved renewal contract. |
| `agy` adapter | [AC-03 live receipt](../../.harness/evidence/s3_agy_live_ac03_probe.json) (`PASS`, `10/10` cases, Windows `docs/README.md` allowed, read+write denied under `--dangerously-skip-permissions`, `hook_crash_rejects_run`, `0` orphans) and [AC-05 live receipt](../../.harness/evidence/s3_agy_live_ac05_peer.json) (`PASS`, `out_of_assignment_write: deny`, `anniversary_remind` verified `PASS`, `0` remaining goals, human-owned merge queue, `0` orphans). | Complete locally | ADR-0014 v1 is approved; its earlier proof remains valid. |
| `dsh` (DeepSeek Harness) OCI adapter | [AC-06 socket receipt](../../.harness/evidence/s3_dsh_ro_socket_probe.json): `PASS`, 12/12 checks, matching final manifest hash. [AC-07 peer receipt](../../.harness/evidence/s3_dsh_live_peer.json): `PASS`, exact assigned edit, `ACCEPTED`, trusted verify `PASS`, `0` remaining goals, one human-owned `dsh` merge-queue entry, `0` orphans. Pinned `@deepseek-ai/dsh@0.2.2-rc.5` image: `sha256:fd5148d86738432b402aef27bcddfda8386711a1ba070100e4e0cb0d54090441`. | Complete locally under approved ADR-0015 v1; Harness v40 remains unsealed. | Review [S3-DSH-01 OCI plan](../04_plans/active/s3-dsh-01-adapter-draft.md) and proof for human v41 reseal. Paseo ACP setup remains separate. |
| Claude | Excluded from active Stage 3 scope by the human on 2026-12-21. | Excluded | This is a scope decision; no runtime disablement is claimed. |

Historical v31 figures and v32 OpenCode proofs follow. Harness v35 is sealed at `c27f6cb09c43` (2026-12-21T12:02:43Z; commits `6ccc8de` + `8cc8f73`). Its M3 evidence is 3/3 `PROVED`; its full suite returned 486 passed, 11 skipped, 0 failed. Current v36 M3 evidence has 3/3 `PROVED` and passed acceptance validation (`bundle_sha256: f12b1ae3d7cbbfc78b5bdbb1fcd8fa9ccf80c1937e43c16a47fe36e60db85363`). The final v36 full suite returned **515 passed, 11 skipped, 0 failed** (`455.56s`), and Ruff passed cleanly on all six new files. ADR-0013 v6 was approved at sequence 43 (`2cca0ecf37bd`) and remains unchanged.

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
| Harness seal | v40 is unsealed at `2740f95`. Fresh DSH M3 evidence is 3/3 `PROVED` and acceptance validated. | Human reviews the v40 diff and evidence before v41 reseal. Keep approved ADRs and Core Cedar files unchanged. |
| Task registry (`S3-FLEET-01` / Codex renewal) | `T-027` is registered and open. Codex renewal is closed as accepted fail-closed behavior. | Review the live fleet failure before accepting or closing `T-027`. |
| Fleet remote sync | Preview and human-only apply guards are implemented; no remote apply receipt is linked to this review. | Accept the fleet contract and authorize each remote action explicitly before execution. |
| Coding agents | `codex` (OCI), `agy` (Host-Worktree+Cedar), and `dsh` (OCI) have local live execution proofs. ADR-0015 v1 is approved. Claude and OpenCode remain excluded from active scope. | Review the [DSH plan](../04_plans/active/s3-dsh-01-adapter-draft.md) and v41 reseal evidence. |
| Codex unattended renewal | No real expired-token renewal proof exists. Single-use refresh tokens make concurrent host refresh unsafe for active Codex sessions. | Closed by human decision as accepted fail-closed behavior. |
| ADR-0013 v6 | Approved in ledger sequence 43 (`2cca0ecf37bd`). | Keep unchanged. |
| Legacy `gm_account` baseline | Fails Stage 1 v27 rules (`12x ODOO19-SEC-002`, `XML-LAYOUT-010`, `DOCS-003`, `TEST-GAMING-001/003`, `CODE-COMMENT-001`, `CODE-HYG-002`); `workspace` circuit breaker remains `CIRCUIT_OPEN`. | Remediate in a dedicated task with human-approved waivers/contracts. |
| Stage 2 code validation | Remote CI/CD SSH runner connection remains unavailable; `stage2.enabled` remains `false`. | Restore SSH key/runner and complete Stage 2 evidence separately before promotion. |
| `T-019` record and document review | The technical and user-guide drafts under `.harness/evidence/t019_accepted_gm_account_production/docs/` are `pending_human` smoke artifacts. The `draft.py` path was audited and is sound. | Human reviews each draft, chooses accept or revise, and reconciles the task registry. Do not treat the generated drafts as released docs. |

ADR-0014 v1 and ADR-0015 v1 are approved. The `agy` and `dsh` adapters have local implementation and live proof. DSH remains pending human v41 Harness reseal, Stage 2 validation, and release acceptance. Codex unattended renewal is closed as accepted fail-closed behavior because single-use refresh tokens make concurrent host refresh unsafe for active sessions.

S3-FLEET-01 remains reporting-only. Task `T-027` is registered; human acceptance and closure remain pending review of its live `FAIL` report. The previous run found 78 unregistered addons and ignored `.agents/`. No run invokes `slp-fleet sync --apply`. See [stage3-worktree-fleet-contracts-draft.md](../04_plans/active/stage3-worktree-fleet-contracts-draft.md) for its criteria and status.
