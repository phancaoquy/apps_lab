# Stage 3 Completeness and Open Work (2026-12-22)

Stage 3 technical completion is **`5/6` locally proved (`83.33%`), `1/6` closed by accepted constraint (`16.67%`), `0/6` partial, and `0/6` open** under sealed Harness `v53` (`2f0525a4c7b3`). See [Agentic System Completeness](AGENTIC_SYSTEM_COMPLETENESS.md) for full repo scope.

> Note: `.harness/` links resolve locally (gitignored); fresh checkouts need the evidence bundle supplied separately. Counts reflect local progress, not production release approval.

## Sealed Baseline Summary (`v53`)

- **Harness `v53` (`2f0525a4c7b3`):** Fixed detached-worktree `sync-skills`, added `docker/Dockerfile` + `docker/odoo.test.conf` to install manifest, and fixed empty `01_base/enterprise` reporting in `doctor` (`S3-FLEET-CLEAN-ODOO19-V52` `PASS`, `5/5`, `0` orphans).
- **Carried sealed baselines:** `v51` (`50990af`, `1ce9921673c1`, CI Stage 1 `51012008740`), `v49` (`783180f`, `f23f60761746`), `v47` (`a918c16`, `be974dc36e93`), `v45` (`2da5cd0`, `1ee613474445`), and `v43` (`a2d6238`, `e27e319673d4`, `@deepseek-ai/dsh@0.3.0-rc.4`, [ADR-0016 v1](../03_adr/ADR-0016-s3-dsh-pin-0-3-0-rc-4.md) `d8339bcbf702`).
- **M3 & suite proofs:** `stage3-v52-consumer-fleet-m3/m3_evidence.json` (`3/3 PROVED`, `c4b149ae25740b183e1d0748b45f4f2bcfc734dbc6a24ad1a76c990a4beee491`); Windows `547` passed, `14` skipped (`459.32s`); WSL socket/OCI `92` passed, `0` failed.
- **Historical baselines:** `v35` (`c27f6cb09c43`, `6ccc8de` + `8cc8f73`, `486/11` skip); `v36` (`f12b1ae3d7cbbfc78b5bdbb1fcd8fa9ccf80c1937e43c16a47fe36e60db85363`, `515/11` skip, `455.56s`); `ADR-0013` v6 approved seq 43 (`2cca0ecf37bd`).
- **Archived & excluded:** Legacy `gm_account` moved to branch `wip/gm-account-legacy` (`08ecb4d`); `gm_community` dropped/archived in [gm-community-onboarding-plan.md](../04_plans/active/gm-community-onboarding-plan.md); OpenCode and Claude excluded (`2026-12-21`).

## Quick Glance: Stage 3 Slices

| Slice | Local Evidence | Technical State | Human Acceptance |
| --- | --- | --- | --- |
| Codex OCI (`T-019`) | Edited peer + trusted scoped verify (`host` auth) | Complete locally | `ADR-0013` v6 seq 43; no `T-028` row |
| Two-peer scheduler (`T-026`) | `135.24s` overlap; human-only merge queue | Complete locally | `task:T-026 v2` approved |
| Fleet batch (`S3-FLEET-01`) | `odoo19_clean_consumer` (`3421814`): [report.json](../../.harness/runs/s3-fleet/S3-FLEET-CLEAN-ODOO19-V52/report.json) `PASS` (`5/5`, `0` orphans) | Complete locally (`v53`) | `task:T-027 v1` (`94e3e1aa0ba8`) |
| OpenCode OCI (excluded) | Historical pinned image + RO socket + peer proof | Disabled in sealed `v35` | [Disablement audit](../04_plans/active/stage3-opencode-disablement-draft.md) |
| Codex unattended renewal | Single-use tokens unsafe concurrently | Closed (fail-closed) | Separate contract required to reopen |
| `agy 1.6.1` adapter | [AC-03](../../.harness/evidence/s3_agy_live_ac03_probe.json) `10/10`, [AC-05](../../.harness/evidence/s3_agy_live_ac05_peer.json) `PASS` | Complete locally | `ADR-0014` v1 approved |
| `dsh 0.3.0-rc.4` OCI | [AC-06](../../.harness/evidence/s3_dsh_ro_socket_probe.json) `12/12`, [AC-07](../../.harness/evidence/s3_dsh_live_peer.json) `PASS` | Complete locally (`v43..v53`) | `ADR-0015` v1, `ADR-0016` v1 |
| Claude (excluded) | Excluded by human (`2026-12-21`) | Excluded | Scope decision (not disabled) |

- **DSH pinned image:** `sha256:e5c8211d5289b26a6321e026ecec9c0d024b20de2084f7f191fc701f3aea05ce`, manifest hash `1e053857815c54879187affbf9bc06f81c1b18fde1188bb833072f32eccfd06a`, `5` streaming `deepseek-flash` calls; Paseo ACP setup remains separate.
- **`AGY` probe details:** Windows `docs/README.md` allowed; read/write denied under `--dangerously-skip-permissions`; `hook_crash_rejects_run`, `out_of_assignment_write: deny`, `0` orphans.

## Completed Baseline (`T-026`, Sealed at M3 `v29`)

- **Task approval:** `T-026` (`WT-AC-01..WT-AC-08`) `done`, `task:T-026 v2` (`e20ed8ad0e8c`, commit `7265e74`).
- **Hardened `paseo-slp` runtime (`7371d42`):**
  - `oci_runtime.py`: `DEFAULT_WORKER_TIMEOUT_SECONDS = 600`, validated positive timeout, `docker wait`, `_validate_dispatch_inputs`.
  - `run_peer.py` & `host_proxy.py`: `ProxyLimits(64, 262_144, 1_048_576, 32_000_000)`, single DNS lookup with `_connect_pinned`.
  - `worker/bridge.py` & `worker/Dockerfile`: `/usr/local/bin/s3-code-search` over `kernel.sock` (`sha256:cdd73125cf72611cf535a29f73631ed3d25511cda97ff609ea4612db6b9fb4fd`, `node@sha256:7d44e113...`, `@openai/codex@0.155.1`, no `git`).
  - `candidate.py`, `dispatch_cli.py`, `config.yaml`: `S3_CANDIDATE_TMPDIR`, `slp-dispatch run|recover|status`, `outer_loop.enabled: true`, `max_parallel_agents: 2`, `stage2.enabled: false`.
- **Live Codex proof:** `.harness/evidence/t019_ro_socket_probe.json` (`EROFS` errno 30, status `200`) and `.harness/evidence/t026-live-two-peers.json` (`T026-LIVE-ANNIV-20261221`, `gpt-6.2-sol`, `135.24s` overlap, both `ACCEPTED`).

## Stage 3 Option B Expansion (`v30`, Sealed at M3 `v31`)

- **Multi-project fleet (`S3-FLEET-01`, `FLEET-AC-01..08`):**
  - `fleet.py`: `plan_fleet`, fail-closed validation, detached worktree `run_fleet`, selective `retry_fleet`.
  - `fleet_sync.py`: `preview_fleet_sync` (`plan_sha256`) and human-only `apply_fleet_sync` (blocks `ODOO_HARNESS_AGENT=1`, stale receipts, conflicts).
  - `fleet_cli.py` & `legacy_guard.py`: Mounts `slp-fleet plan|run|retry|preview|sync --preview|--apply`; blocks agent `sync --apply`.
- **OpenCode OCI adapter (historical, `apps-lab-s3-opencode-worker:1.19.6`):**
  - Image `sha256:1bd44f99ae8350b677e0e376c707b855701e56659b13ab5c43c7058c977f2a66` (`opencode-ai@1.19.6`, `USER 1000:1000`, `git` absent, `OPENCODE_DISABLE_MODELS_FETCH=true`).
  - Historical receipts: `t028_opencode_ro_socket_probe.json` (`EROFS` errno 30, status `200`, `1762` B) and `t028_opencode_live_peer.json` (`T028-OPENCODE-LIVE`, `225d8626693b10d7b82d52b27675be637b5ad203`, `openrouter/free`, `ACCEPTED`, `PASS`; included `__pycache__/*.pyc` + `tests/test_reminder_dates_pure.py`).
  - Host auth limitation: Used OpenRouter `type: "api"` key (no subscription auth); `v32+` blocks OpenCode before reading keys.
- **Host-only Codex refresh hook (`host_auth.py`):**
  - Added `make_codex_cli_refresher` with lock-serialized single-flight refresh, cooldown, and fail-closed checks (`--enable-session-refresh`).
  - Limitation: Installed Codex CLI only exposes `codex login status` (no `refresh` subcommand), leaving unattended renewal unproved.

## Open Items

| Area | Current State | Next Gate |
| --- | --- | --- |
| Harness seal | `v53` (`2f0525a4c7b3`), M3 `3/3 PROVED` (`c4b149ae2574`) | Keep sealed unless unlocking new version |
| `S3-FLEET-01` / `T-027` | `done`, `task:T-027 v1` (`94e3e1aa0ba8`), reporting-only | Closed locally (`gm_community` dropped) |
| Fleet remote sync | Preview/apply guards exist; no remote apply receipt | Authorize each remote apply explicitly |
| Coding agents | `codex`, `agy`, `dsh` (`0.3.0-rc.4`) proved & sealed | No open Harness seal gate |
| Codex renewal | Unsafe single-use refresh tokens | Closed fail-closed by human |
| `ADR-0013` v6 | Approved seq 43 (`2cca0ecf37bd`) | Keep unchanged |
| Legacy `gm_account` | Archived on `wip/gm-account-legacy` (`08ecb4d`) | Remediate only if reactivated |
| Stage 2 & CI | Remote R3 `PASS` (`04166e9`, `103.116.104.139`); CI S1 `51012008740` (`5m49s`), S2 `51015359755` (`2m4s`, `17528683213`) | Add `production` secrets (`DEPLOY_*`) for `cd-deploy.yml` |
| `T-019` doc drafts | Archived non-release smoke artifacts; no `T-028` | Closed for local Stage 3 governance |

## Remaining External Gates

1. **Production CD setup:** Create GitHub `production` environment and secrets (`DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`, `DEPLOY_PATH`) for `cd-deploy.yml`.
2. **Product modules:** Implement `planned` modules (`base_account_budget`, `base_accounting_kit`); keep `ac_contract.json` `entry_target` mismatch (`action_my_reminders` vs `anniversary_remind_action_my_reminders`) noted.
3. **Optional invariants:** Ratchet Odoo 19 `<group expand=>` or `BaseCase.assertRaises` tuple ban only on explicit `encode-invariant` request.
4. **Fleet scope note:** `S3-FLEET-01` remains reporting-only (zero `slp-fleet sync --apply`); see [stage3-worktree-fleet-contracts-draft.md](../04_plans/active/stage3-worktree-fleet-contracts-draft.md).
