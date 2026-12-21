# ADR-0014: S3-AGY-01 Host-Worktree and Core Cedar Adapter

## Status

Proposed. The human selected Option A on 2026-12-21. This record needs human ADR approval before Harness v36 implementation. The empirical `AGY-AC-03` probe currently fails its default-environment gate.

## Context

Stage 3 has six active slices after the human excluded OpenCode and Claude. Codex has a proved OCI `--network none` worker under [ADR-0013](ADR-0013-t019-per-peer-oci-and-s3-plugins.md). That boundary keeps peer files and credentials off the container and routes only two limited host sockets. The Antigravity CLI uses cached Google sign-in from the host OS Keyring. Its installed `agy 1.6.1` offers no proved unauthenticated loopback `base_url` override for the Codex socket broker. Forcing this CLI into the Codex OCI path would leave its account-auth flow unproved.

A Git worktree provides a separate checkout, but it does not isolate host files or credentials. Core Cedar can deny matched tool calls through the checked-in `.agents/hooks.json` `PreToolUse` hook. The trusted Lead must still verify the hook identity, the worktree diff, and the handback before any result enters the human-only `merge_queue`.

## Decision

1. **Use a separate `agy` adapter.** Keep the Codex OCI `--network none` adapter and its proof unchanged. For `S3-AGY-01`, a trusted host creates a disposable, detached worktree at a pinned base commit. The `agy` process runs on the host with cached account sign-in. It receives no copied token or mounted credential file. Record the CLI version, model, base commit, task, assigned write paths, and worktree identity.
2. **Treat the host process as a weaker trust boundary.** The worktree is not a security sandbox. Before dispatch, the Lead compares the worktree's `.agents/hooks.json` and `harness/core/policies/core.cedar` hashes with the reviewed sealed copies. It checks the hook process environment and requires a successful live deny and allow preflight in that exact checkout. An absent hook, nonzero hook exit, timeout, invalid decision, mismatched hash, unlisted effective tool, or failed preflight blocks dispatch. Antigravity's workspace hooks [fail open on execution errors](https://antigravity.google/docs/hooks/); a direct Cedar unit call alone cannot prove the headless boundary.
3. **Pin the headless invocation.** The initial candidate uses `agy --no-server --mode auto --output-format stream-json --print-timeout 90s --model <approved-model> -p <task>`. The trusted launcher sets `ODOO_HARNESS_AGENT=1`, `PYTHONPATH` to the detached checkout, and `UV_PROJECT_ENVIRONMENT` to the trusted, pinned Harness environment. It verifies the command and hook result before accepting tool output. Reject `--add-dir`, `--remote-agent`, unreviewed `--settings`, arbitrary `--project` or command overrides. Forbid `--dangerously-skip-permissions` in production. Probe it only in a disposable checkout to prove that Cedar still denies calls. No flag or environment repair counts as accepted until `AGY-AC-03` passes under the exact production launcher.
4. **Fence handback at the Lead.** The agent may return only the declared handback fields and assigned-unit edits. The Lead compares actual Git paths, bytes, hashes, and base revision against its trusted receipt. It rejects changed or untracked files outside the assignment, stale or malformed handbacks, and any failed `verify <unit> --scoped --fail-fast --format goal`. Only a verified handback can enter `merge_queue`; a human alone may merge. This diff fence detects writes, but it cannot undo a host read. The hook and tool-surface proof must therefore pass before any real task runs.
5. **Keep the seal boundary.** This ADR and the [adapter plan](../04_plans/active/s3-agy-01-adapter-draft.md) are documentation under sealed v35. Harness code, hooks, policy, and configuration changes belong to a human-unlocked v36. Remote Stage 2 and production acceptance remain separate.

## Empirical host probe (2026-12-21)

The [probe receipt](../../.harness/evidence/s3_agy_headless_hook_probe.json) records `agy 1.6.1` in a detached `8cc8f73` worktree. The checked-in hook and Cedar hashes were recorded. With the default process environment, headless `read_file` read `.harness/probe_secret.txt` in both `request-review` and `--dangerously-skip-permissions` modes. Headless `write_file` appended to `docs/06_project/tasks.json` in the disposable checkout. The Antigravity log shows the `PreToolUse` command failed with `ModuleNotFoundError: No module named 'harness'`; the CLI then allowed the calls. This is a **failed `AGY-AC-03` result**, not proof of containment.

With `PYTHONPATH=<worktree>` and `UV_PROJECT_ENVIRONMENT=<trusted main .venv>` set, the same headless path returned Core Cedar denials for the forbidden read and write. The write stayed denied even with `--dangerously-skip-permissions`. A read of the ADR-0013 file succeeded as a positive control. A read of `docs/README.md` was unexpectedly denied on Windows, so Phase 2 must check allowed-path classification as well. These conditional results show a repair candidate, not a safe default. The worktree was removed with `git worktree remove --force` and `git worktree prune`.

## Consequences

Antigravity can use host account sign-in without exposing copied credentials to a container. The host process can still reach host resources if the hook fails or an unguarded tool path exists. The current probe proves that the checked-in hook fails open in a fresh worktree without an explicit environment. `S3-AGY-01` stays blocked from live dispatch until v36 closes that class of failure and proves every `AGY-AC-01..07` gate. No existing Codex OCI evidence transfers to this adapter.
