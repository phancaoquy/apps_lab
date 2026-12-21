# Stage 3 Open Work — 2026-12-21

This report records the Stage 3 state after the 2026-12-21 OCI hardening pass and fresh two-peer Codex proof on `anniversary_remind`. It does not close `T-026`, authorize a merge, or seal the Harness.

## Current proof

- **Hardened `paseo-slp` runtime (2026-12-21):**
  - `oci_runtime.py`: added `DEFAULT_WORKER_TIMEOUT_SECONDS = 600`, validated positive integer timeout, passed `timeout=` to `docker wait`, and extracted `_validate_dispatch_inputs`.
  - `run_peer.py`: raised default `ProxyLimits` from `8` to `(64, 262_144, 1_048_576, 32_000_000)`, added configurable `worker_timeout_seconds` on `CodexHostConfig`, and extracted `_validate_peer_inputs`.
  - `host_proxy.py`: eliminated double DNS resolution by passing validated global `addresses=` into `forward_https` / `forward_https_stream` with `_connect_pinned` IP failover.
  - `worker/bridge.py` & `worker/Dockerfile`: added `query_code_search` + `--code-search` CLI and installed `/usr/local/bin/s3-code-search` inside the pinned image (`sha256:cdd73125cf72611cf535a29f73631ed3d25511cda97ff609ea4612db6b9fb4fd`, base `node@sha256:7d44e113...`, `@openai/codex@0.155.1`, no `git`).
  - `candidate.py` & `dispatch_cli.py`: added `S3_CANDIDATE_TMPDIR` (auto-set to `<repo>/.harness/tmp` on WSL `/mnt/*` runs) so Windows `prettier.cmd` never runs from a UNC `\\wsl.localhost\...` `cwd`, while keeping Unix sockets on Linux `/tmp`. Added `slp-dispatch run|recover|status` in `plugin.json` plus read-only `allowed_commands` for `slp plan` and `slp-schedule`.
  - `.paseo-slp/slp-routing.json`: aligned `max_parallel_peers: 2`, `adapter: "codex"`, and `pinned_image_manifest: ".paseo-slp/s3-image-manifest.json"`.
  - `harness/config.yaml`: enabled `outer_loop.enabled: true` with `isolation_mode: "git-worktree"` and `max_parallel_agents: 2`. `stage2.enabled` remains `false`.
- **Live OCI boundary & two-peer proof (2026-12-21):**
  - Read-only socket + `s3-code-search` probe (`.harness/evidence/t019_ro_socket_probe.json`): `llm.sock_reply="ok"`, `kernel.sock_reply="ok"`, both `unlink_errno=30` (`EROFS`), `s3_code_search_status=200` (`1762` bytes).
  - Disposable two-peer Codex run `T026-LIVE-ANNIV-20261221` on `anniversary_remind` base `e79caaefde4e0558bba98f06cbdd174aa93a4cb4` (model `gpt-6.2-sol`, `.harness/evidence/t026-live-two-peers.json`): `overlap_observed=true` (**135.24s overlap**). `T026-PEER-A` edited `tests/test_reminder_dates_pure.py` and `T026-PEER-B` edited `domain/reminder_dates.py`; both returned `ACCEPTED` with `trusted_scoped_verify="PASS"` into human-only `merge_queue` entries. Main checkout was not mutated.
  - Updated M3 accepted peer receipt (`.harness/evidence/t019_live_edited_peer_ro_socket.json`) points to `.harness/evidence/t019_accepted_anniversary_remind_ro_socket/02_modules/custom/anniversary_remind/domain/reminder_dates.py`.
- **Verification suites (2026-12-21):**
  - Full Windows suite (`uv run pytest tests_harness -q`): **444 passed, 0 failed, 10 skipped** (plus `test_t019_candidate.py` re-run after adding `S3_CANDIDATE_TMPDIR` test: **11 passed**).
  - WSL Linux socket + scheduler suite (`-p no:hypothesispytest`): **131 passed, 0 failed, 0 skipped**.
  - `uv run odoo-harness verify anniversary_remind --scoped --fail-fast --format goal`: `PASS` (`10 passed, 0 failed, 3 skipped`, `remaining_goals: 0`).
  - `uv run odoo-harness verify-arch --verifier all --milestone M3 --evidence-dir .harness/runs/stage3-oci-hardening-m3 --format goal`: `tla_tlc`, `cedar_policy`, and `z3_smt` all `PROVED` (`exit 0`), 7 plugins, 18 schemas.

## Open items

| Area | Current state | Next gate |
| --- | --- | --- |
| `T-026` local acceptance | All WT-AC-01..08 hardening fixes, unit tests, live read-only socket + `s3-code-search` probe, and overlapping 2-peer `anniversary_remind` Codex proof passed. | Human reviewer reviews diff, receipts, and merge-queue entries, then accepts `T-026`. |
| Harness seal (M3 v29) | Harness was unlocked from v27 and is `UNSEALED`. Fresh M3 evidence exists at `.harness/runs/stage3-oci-hardening-m3/m3_evidence.json` (`ADR-0013` v5 hash untouched). | Human runs `uv run odoo-harness approve harness --m3-evidence .harness/runs/stage3-oci-hardening-m3/m3_evidence.json --by phancaoquy --note "..."` and `guard-freeze --strict-lock`. |
| Legacy `gm_account` baseline | Fails Stage 1 v27 rules (`12x ODOO19-SEC-002`, `XML-LAYOUT-010`, `DOCS-003`, `TEST-GAMING-001/003`, `CODE-COMMENT-001`, `CODE-HYG-002`); `workspace` circuit breaker remains `CIRCUIT_OPEN`. | Remediate in a dedicated task with human-approved waivers/contracts; keep untouched in Stage 3 hardening. |
| Stage 2 code validation | Remote CI/CD SSH runner connection remains unavailable. Stage 2 validates code on the promotion path and does not host local Codex peers. | Restore SSH key/runner and complete Stage 2 evidence separately before promotion. |
| Fleet across projects | `S3-FLEET-01` has draft ACs but no accepted task ID or implementation. | Approve task ID, project scope, and whether remote PR operations are in scope. |
| Later coding agents | `agy`, `opencode`, `claude`, and `dsh` have no pinned adapter, subscription auth proof, or OCI boundary proof. | Define and prove each adapter in a separate accepted task. Codex remains the first supported adapter. |
| Codex session renewal | Host broker rereads `auth.json` but does not initiate token renewal; fails closed when expired. | Prove renewal path before claiming unattended long-running sessions. |
| `T-019` record and document review | The T-019 plan remains active while absent from `tasks.json`; two `doc-pipeline` drafts remain `pending_human`. | Reconcile the task record and review the drafts separately. |

The accepted edits in the disposable `T026-LIVE-ANNIV-20261221` queue are proof fixtures. No peer edit was merged into the main repository. The [accepted worktree contract](../04_plans/active/stage3-worktree-fleet-contracts-draft.md) remains the source for WT-AC-01..08 and fleet draft criteria.
