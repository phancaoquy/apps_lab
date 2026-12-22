# Stage 3 OpenCode Runtime Disablement — Review Draft

**Status:** OpenCode disablement remains included in sealed Harness v35 (`c27f6cb09c43`, sealed 2026-12-21T12:02:43Z after commits `6ccc8de` and `8cc8f73`). The seal records 486 passed, 11 skipped, 0 failed; M3 evidence has 3/3 `PROVED` verifiers. The live fleet receipt is available at `.harness/runs/s3-fleet/S3-FLEET-LIVE-20261221-R2/report.json`: 501.40s, `cli_exit: 0`, structured `status: FAIL`, and 0 orphan worktrees. The failure is consumer baseline debt, not an OpenCode result. ADR-0013 v6 was approved at sequence 43 (`2cca0ecf37bd`) and is immutable for this work.

## Scoped behavior for review

1. A schedule or dispatch request naming `adapter: "opencode"` returns `BLOCKED` with `adapter_disabled` before reading provider credentials, inspecting an image, creating a worktree, or starting Docker. Validate every raw requested task before assignment planning or skipping completed tasks. Mixed Codex/OpenCode requests block as a whole, even when the OpenCode task is marked complete; the caller must submit Codex work separately.
2. An explicit `slp-dispatch run --opencode-manifest ...` request returns the same block, even without an OpenCode task.
3. Direct `run_opencode_peer(...)` and `dispatch_worker(...)` calls reject OpenCode before credential reads or Docker inspection. Codex planning and dispatch keep their current behavior. Codex dispatch also rejects the retained OpenCode manifest when supplied through the generic `--manifest` flag, plus images labeled `org.apps_lab.t019.adapter=opencode`.
4. Keep `OpenCodeAuth`, proxy endpoint definitions, worker bridge, Dockerfile, image manifest, and prior proof receipts in place for audit. No CLI switch or environment variable can re-enable OpenCode. Re-enabling it requires a new reviewed Harness change.

## Implemented diff map

| File | Focused change |
| --- | --- |
| `harness/plugins/paseo-slp/scripts/oci_runtime.py` | Keep OpenCode recognized as disabled, with Codex as the only enabled adapter. Check the adapter, Codex CLI pin, and image adapter label before Docker creation. Preserve the old endpoint set as historical code. |
| `harness/plugins/paseo-slp/scripts/scheduler.py` | Add a request-wide check in `_validated_request` or its equivalent. Reject any raw OpenCode task before assignment planning, completed-task filtering, a run report, or a worktree. Preserve the existing `adapter_unsupported` behavior for unknown names. |
| `harness/plugins/paseo-slp/scripts/run_peer.py` | Reject `run_opencode_peer` before `OpenCodeAuth.api_key()` reads the host auth file. |
| `harness/plugins/paseo-slp/scripts/dispatch_cli.py` | Reject an OpenCode task or explicit `--opencode-manifest` before candidate temp setup. Check the Codex manifest identity before refresh setup or code search, including when the generic `--manifest` flag names the retained OpenCode file. |
| `tests_harness/test_t026_scheduler.py`, `tests_harness/test_t028_opencode_and_refresh.py`, `tests_harness/test_t019_oci_runtime.py` | Prove every entry point rejects OpenCode with no auth, worktree, Docker, or report side effect. Cover mixed requests and completed OpenCode tasks before any Codex assignment. Keep component tests for the retained historical bridge/auth code. Prove Codex still plans and dispatches. |

## Review and verification gates

- **Human decision:** OpenCode disablement is included in sealed v35. The human later excluded both OpenCode and Claude from active Stage 3 scope. Claude exclusion is a scope decision; it does not claim a runtime disablement.
- **Current Stage 3 scope:** Six slices remain active: Codex OCI, two-peer scheduler, fleet, Codex renewal, `agy`, and `dsh`. As of sealed Harness v45 (`2da5cd0`), **4/6** are locally proved (`codex`, `T-026`, `agy 1.6.1`, `dsh 0.3.0-rc.4`), **1/6** is reporting-only HITL-approved (`T-027` fleet, `gm_community` onboarding separate), **1/6** is closed fail-closed (`Codex renewal`), and **0/6** are open; see [STAGE3_OPEN.md](../../06_project/STAGE3_OPEN.md).
- **Codex renewal:** The refresh hook has unit coverage but no real expired-token proof. OpenAI refresh tokens are single-use, so concurrent host refresh could revoke an active Paseo session. The proposal is to accept fail-closed behavior and close renewal work. A human may instead approve a separate renewal contract.
- **Local proof:** Historical OpenCode disablement evidence is retained below. Harness v35's full suite returned 486 passed, 11 skipped, and 0 failed. Its M3 evidence has three `PROVED` verifiers. Separate Stage 2 release proof remains open.

**Impact:** OpenCode assignments stop at the working-tree entry points. Codex remains available in focused tests, where dispatch is mocked; no post-change live Codex OCI run was made. The prior OpenCode OCI evidence records what worked before disablement; it does not prove current availability. The pin check assumes the host owns and reviews the manifest; it does not attest a malicious host-supplied replacement manifest or spoofed image labels against an external approval record.
