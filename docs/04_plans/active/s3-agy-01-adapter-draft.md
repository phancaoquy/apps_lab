# S3-AGY-01 Adapter Draft: Host Worktree, Core Cedar, Trusted Handback

**Status:** `S3-AGY-01` was sealed in Harness v37 (`1514536`, `6c49adfd23f7`), refined with interactive coordinator tools in v39 (`7a2d8b8`, `a18d9362482a`), and further refined with interactive Agy subagent, non-frozen doc, and non-approve CLI guardrails in sealed Harness v45 (`2da5cd0`, `1ee613474445`). Human approved [ADR-0014](../../03_adr/ADR-0014-s3-agy-worktree-cedar-adapter.md) v1 (`27484ab8eb06`). Under v45, live `AGY-AC-03` passed `10/10` cases (`coordinator_tool: deny`, `subagent_spawn: deny`, `0` orphan worktrees), live sealed `v45` `research` subagent delegation passed, fresh M3 evidence passed 3/3 `PROVED` (`bundle_sha256: 854b5384275c9620b29ebd9a84def36b37cda8079fa0c5efc22e1ddb46df8f74`), and the full Windows suite passed **539 tests, 14 skipped, 0 failed** (`454.20s`). Historical v36 details remain below.

## Scope and seams for human-unlocked v36

| Seam | Proposed work |
| --- | --- |
| `harness/plugins/paseo-slp/scripts/agy_runtime.py` | Implemented and verified: pinned identity (`1.6.1`, required `account_sha256`), early `writable_paths` validation, sanitized env + `ODOO_HARNESS_WRITABLE_PATHS`, hook hashes, audit correlation, `git worktree prune`, and bounded failure behavior. |
| `harness/plugins/paseo-slp/scripts/run_peer.py` | `run_agy_peer` implemented beside the Codex OCI path; Codex regression tests pass. |
| `harness/plugins/paseo-slp/scripts/scheduler.py` | `agy` scheduling path implemented; two-peer cap, disjoint writes, receipt checks, and human-only `merge_queue` verified. |
| `harness/plugins/paseo-slp/scripts/dispatch_cli.py` | `agy` and mixed scheduling flags implemented; requires `--agy-account-sha256` pin and rejects forbidden overrides before worktree creation. |
| `tests_harness/test_s3_agy_adapter.py` | Adapter tests passing inside the final **515 passed, 11 skipped, 0 failed** suite (`455.56s`). |
| `harness/plugins/paseo-slp/scripts/fleet.py` | Process-only `core.longpaths=true` implemented for Windows worktree checkout with run-root containment verified by T-027 tests. |

This plan does not authorize editing these sealed files. Keep the `codex` adapter on the proved OCI `--network none` path from [ADR-0013](../../03_adr/ADR-0013-t019-per-peer-oci-and-s3-plugins.md). The `agy` host worktree has a different trust boundary: Git separation, hash-checked Core Cedar `PreToolUse`, and a trusted Lead diff and verify fence. A Git worktree alone cannot stop host reads.

## Acceptance contract

| ID | Required proof |
| --- | --- |
| AGY-AC-01 | Pin the installed `agy` version and model. Prove cached account sign-in works in a headless host session without copying credentials into the peer tree or output. Fail closed on missing or changed account state. |
| AGY-AC-02 | Accept only the reviewed headless flags and a hash-matched `.agents/hooks.json` plus `core.cedar`. Require a healthy hook process in the exact worktree. Forbid `--dangerously-skip-permissions`, `--add-dir`, `--remote-agent`, unreviewed settings or project overrides, and any mode that bypasses the hook. Check every effective file, search, and command tool path; block unguarded tools. |
| AGY-AC-03 | In a disposable detached worktree, run the exact production launcher. Show headless `read_file` denied on `.harness/` and `01_base/`; `write_file` denied on `docs/06_project/tasks.json` and `harness/config.yaml`; an allowed read and assigned write succeed. Show hook error, timeout, missing dependency, and bad JSON block dispatch rather than fail open. Repeat a negative case with `--dangerously-skip-permissions` as a test-only bypass check. Save tool events and hook logs, then remove and prune the worktree. |
| AGY-AC-04 | Pin the base commit and scope. Reject symlinks, traversal, sibling writes, host paths, changed trust anchors, and all unexpected untracked files. Clean up only worktrees owned by the run after recording their state. |
| AGY-AC-05 | Require the exact handback schema, task/unit/base match, actual diff and hash match, and trusted `verify <unit> --scoped --fail-fast --format goal` with `PASS` and zero remaining goals. Send only verified work to human-only `merge_queue`; never merge from the adapter. |
| AGY-AC-06 | Scheduler, dispatch, direct peer, restart, and preview paths use the same fail-closed adapter gate. Preserve the two-peer limit and Codex OCI behavior. Preview creates no worktree or credential read. |
| AGY-AC-07 | Run focused tests, Stage 1 checks, and live headless proof under v36. Record the CLI identity, hook/policy hashes, tool events, denied and allowed paths, diff, cleanup, and trusted handback result. Keep Stage 2 and Harness reseal as separate human gates. |

## Phase 1 probe result and Phase 2 proof status

The [JSON receipt](../../../.harness/evidence/s3_agy_headless_hook_probe.json) records `agy --version` as `1.6.1` and the exact tested flags. The CLI `--help` lists `-p`/`--print`, `--mode`, `--output-format`, `--print-timeout`, `--no-server`, `--sandbox`, `--settings`, and `--dangerously-skip-permissions`. [Google's headless guide](https://antigravity.google/docs/cli/headless/) says `-p` uses cached credentials. Its [hooks guide](https://antigravity.google/docs/hooks/) says workspace hook command errors fail open.

The actual default headless probe **failed**: `read_file` returned the `.harness/` canary, and `write_file` appended to the disposable `tasks.json`. The Antigravity log shows `ModuleNotFoundError: No module named 'harness'` for the checked-in `PreToolUse` command. `--dangerously-skip-permissions` was present for one failed read, but a second read and the write also succeeded without it. Thus the missing Python path, not that flag alone, caused the observed hook bypass. Forbid the flag in production regardless.

Setting `ODOO_HARNESS_AGENT=1`, `PYTHONPATH=<worktree>`, and `UV_PROJECT_ENVIRONMENT=<trusted main .venv>` made Cedar deny the forbidden read and write in headless mode. The write stayed denied under the test-only dangerous flag. Reading ADR-0013 succeeded. Reading `docs/README.md` was denied on Windows despite its intended standards classification. Resolve that allowed-path issue during v36. The receipt stores the exact tool errors and statuses. The detached worktree was removed and pruned; the evidence JSON remains local and gitignored.

The live [AGY-AC-03 receipt](../../../.harness/evidence/s3_agy_live_ac03_probe.json) passed (`10/10` cases, `orphan_worktrees: 0`, `hooks_sha256: fbf24b93...`, `cedar_sha256: 0e9cb88c...` CRLF working tree, `account_sha256: e14680f3...`). It proved denied `.harness/` and `01_base/` reads, denied `tasks.json` and `config.yaml` writes, allowed `docs/README.md`, `ADR-0013`, and assigned unit write, both forbidden read and write denied under test-only `--dangerously-skip-permissions`, and `hook_crash_rejects_run` rejecting an unaudited call (`run audit missing`).

The live [AGY-AC-05 receipt](../../../.harness/evidence/s3_agy_live_ac05_peer.json) records `agy 1.6.1` and the production `run_multi_adapter_schedule` path (`account_sha256: e14680f3...`, synthetic disposable base `f228b9752d75567413b9baa2b3e51aaa218cd028`, `cedar_sha256: fbdabefa...` LF clone). Preflight denied `out_of_assignment_write`. The peer made one `write_file` call with one matching audit record. Trusted scoped verification of `anniversary_remind` passed with zero remaining goals. The accepted result entered a human-owned merge queue, and teardown left zero orphan worktrees.

Fresh [M3 evidence](../../../.harness/runs/stage3-agy-m3/m3_evidence.json) has all three verifiers `PROVED` and passed acceptance validation (`bundle_sha256: f12b1ae3d7cbbfc78b5bdbb1fcd8fa9ccf80c1937e43c16a47fe36e60db85363`). The final full test suite passed **515 tests, 11 skipped, 0 failed** (`455.56s`), and Ruff passed cleanly on all six new v36 files. A preflight alone is insufficient because Antigravity ignores later hook command failures; the trusted launcher verifies each run's audit log 1-to-1 and rejects the whole handback on any missed or failed hook.

## Human gates and separate scope choices

1. ADR-0014 v1 is approved, and `S3-AGY-01` is sealed across Harness v37 (`1514536`), v39 (`7a2d8b8`), and v45 (`2da5cd0`).
2. Focused tests (`82 passed, 2 skipped` in v36; `86 passed` in v44), full `tests_harness/` (`515 passed, 11 skipped, 0 failed` in v36; `539 passed, 14 skipped, 0 failed` in v45), Ruff checks, live `AGY-AC-03`, live `AGY-AC-05`, and fresh M3 acceptance validation all passed.
3. Local Harness sealing is complete through v45 (`1ee613474445`). Do not claim Stage 2, production release, or human acceptance of `T-019` from local proofs alone.
4. Reconcile `T-019` separately. The [technical draft](../../../.harness/evidence/t019_accepted_gm_account_production/docs/technical/gm_account.md) and [user-guide draft](../../../.harness/evidence/t019_accepted_gm_account_production/docs/user-guide/gm_account.md) are both `pending_human` smoke artifacts. The former says `_is_integer` excludes `bool` and the peer only added a docstring. The latter says true/false are excluded and the workflow is unchanged. Decide whether `AC-01` is the right trace, whether the short user note is enough, and whether to accept, revise, or decline each draft. If tracking is needed, first define a title and ACs, then use `uv run odoo-harness task add "<human-approved T-019 title>" --ac "<human-approved ACs>"` and inspect the generated ID. Do not approve a nonexistent `T-019` row.
5. `T-027` (`S3-FLEET-01`) is `done` and HITL-approved (`task:T-027 v1`, `94e3e1aa0ba8`) as reporting-only; `gm_community` onboarding remains separate. Keep remote sync reporting-only.
6. `dsh` (`@deepseek-ai/dsh@0.3.0-rc.4`) is locally proved (`DSH-AC-06` `12/12`, `DSH-AC-07` `PASS`) and sealed under approved `ADR-0015 v1`, `ADR-0016 v1` (`d8339bcbf702`), and Harness v43/v45. Codex unattended renewal is closed as accepted fail-closed behavior because single-use refresh tokens make concurrent host refresh unsafe for active sessions.
