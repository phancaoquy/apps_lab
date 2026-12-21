# S3-AGY-01 Adapter Draft: Host Worktree, Core Cedar, Trusted Handback

**Status:** Phase 1 design and host probe only. Harness v35 is `SEALED` (`c27f6cb09c43`, commits `6ccc8de` and `8cc8f73`). [ADR-0014](../../03_adr/ADR-0014-s3-agy-worktree-cedar-adapter.md) is Proposed. `AGY-AC-03` fails under the current default headless environment. No `agy` worker may be dispatched for a real task yet.

## Scope and seams for human-unlocked v36

| Seam | Proposed work |
| --- | --- |
| `harness/plugins/paseo-slp/scripts/agy_runtime.py` | Pin `agy` version and headless flags, launch in a detached worktree, check hook hashes and live hook health, bound output and time, then return a typed result. Keep OS Keyring access on the trusted host and pass no token bytes. |
| `harness/plugins/paseo-slp/scripts/run_peer.py` | Add `run_agy_peer` beside the Codex OCI path. Keep a distinct adapter identity and reuse only trusted handback checks that apply to both. |
| `harness/plugins/paseo-slp/scripts/scheduler.py` | Accept `agy` only after capability and scope checks. Preserve disjoint writes, the two-peer cap, and the human-only `merge_queue`. |
| `harness/plugins/paseo-slp/scripts/dispatch_cli.py` | Pin the adapter request and reject unreviewed flags, paths, worktree roots, and auth overrides before creating a worktree. |
| `tests_harness/test_s3_agy_adapter.py` | Prove argument pinning, hook failure gates, forbidden reads and writes, handback rejection, cleanup, and Codex regression behavior. Include a live headless integration gate. |
| `harness/plugins/paseo-slp/scripts/fleet.py` | Optional Windows process-only `git -c core.longpaths=true` for worktree checkout. Verify the target stays inside the declared run root. Do not change repository or global Git configuration. |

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

## Phase 1 probe result and Phase 2 fix gate

The [JSON receipt](../../../.harness/evidence/s3_agy_headless_hook_probe.json) records `agy --version` as `1.6.1` and the exact tested flags. The CLI `--help` lists `-p`/`--print`, `--mode`, `--output-format`, `--print-timeout`, `--no-server`, `--sandbox`, `--settings`, and `--dangerously-skip-permissions`. [Google's headless guide](https://antigravity.google/docs/cli/headless/) says `-p` uses cached credentials. Its [hooks guide](https://antigravity.google/docs/hooks/) says workspace hook command errors fail open.

The actual default headless probe **failed**: `read_file` returned the `.harness/` canary, and `write_file` appended to the disposable `tasks.json`. The Antigravity log shows `ModuleNotFoundError: No module named 'harness'` for the checked-in `PreToolUse` command. `--dangerously-skip-permissions` was present for one failed read, but a second read and the write also succeeded without it. Thus the missing Python path, not that flag alone, caused the observed hook bypass. Forbid the flag in production regardless.

Setting `ODOO_HARNESS_AGENT=1`, `PYTHONPATH=<worktree>`, and `UV_PROJECT_ENVIRONMENT=<trusted main .venv>` made Cedar deny the forbidden read and write in headless mode. The write stayed denied under the test-only dangerous flag. Reading ADR-0013 succeeded. Reading `docs/README.md` was denied on Windows despite its intended standards classification. Resolve that allowed-path issue during v36. The receipt stores the exact tool errors and statuses. The detached worktree was removed and pruned; the evidence JSON remains local and gitignored.

Phase 2 must make hook invocation fail closed, prove full tool coverage, and pass `AGY-AC-03` before real dispatch. A preflight alone is insufficient because Antigravity ignores later hook command failures. The trusted launcher must verify each run's hook health and reject the whole handback on any missed or failed hook. A post-run diff catches writes but cannot protect information read from the host.

## Human gates and separate scope choices

1. Review the probe, this plan, and ADR-0014. The human ADR command is `uv run odoo-harness approve adr ADR-0014-s3-agy-worktree-cedar-adapter --by phancaoquy`.
2. Commit the Phase 1 documents and timeline after review. No `approve`, `harness unlock`, or commit is part of Phase 1 agent execution.
3. Unlock the sealed Harness for implementation with `uv run odoo-harness harness unlock --reason "Stage 3 Pha 2 S3-AGY-01 implementation (v36)" --by phancaoquy`. Phase 2 remains blocked from live dispatch until the probe gates pass.
4. Reconcile `T-019` separately. The [technical draft](../../../.harness/evidence/t019_accepted_gm_account_production/docs/technical/gm_account.md) and [user-guide draft](../../../.harness/evidence/t019_accepted_gm_account_production/docs/user-guide/gm_account.md) are both `pending_human` smoke artifacts. The former says `_is_integer` excludes `bool` and the peer only added a docstring. The latter says true/false are excluded and the workflow is unchanged. Decide whether `AC-01` is the right trace, whether the short user note is enough, and whether to accept, revise, or decline each draft. If tracking is needed, first define a title and ACs, then use `uv run odoo-harness task add "<human-approved T-019 title>" --ac "<human-approved ACs>"` and inspect the generated ID. Do not approve a nonexistent `T-019` row.
5. Register `S3-FLEET-01` only after reviewing the live `FAIL` receipt: `uv run odoo-harness task add "Verify registered consumer fleet checks (S3-FLEET-01)" --ac "FLEET-AC-01,FLEET-AC-02,FLEET-AC-03,FLEET-AC-04,FLEET-AC-05,FLEET-AC-06,FLEET-AC-07,FLEET-AC-08" --blocked-by T-026`. Confirm the returned ID is `T-027` before using it. Keep remote sync reporting-only.
6. Decide whether to defer or cut `dsh`. Its headless profile needs `DEEPSEEK_API_KEY`; an API-key OCI design needs a separate human scope choice. Decide whether to close Codex unattended renewal as accepted fail-closed; single-use refresh tokens make concurrent host refresh unsafe for active Codex sessions.
