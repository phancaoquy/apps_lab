# Stage 3 OpenCode Runtime Disablement — Review Draft

**Status:** OpenCode disablement is included in sealed Harness v33 (approval sequence 44, hash `e10889cfcc8b`): **1/1 complete**, carried into proposed v35. The human opened v34 for scoped S3-FLEET-01 timeout/cleanup and consumer-repository parity fixes. Fresh M3 evidence has all three verifiers `PROVED`, and validation passes. Full `tests_harness` and the live consumer fleet result remain pending. ADR-0013 v6 was approved at sequence 43 (`2cca0ecf37bd`) and is immutable for this work.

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

- **Human decision:** OpenCode disablement was covered by v33. Current review is for the v34 fleet and consumer fixes; the fresh M3 evidence path is `.harness/runs/stage3-fleet-consumer-m3/m3_evidence.json`.
- **Human Harness gate:** After reviewing the final v34 checks and live fleet receipt, the human may reseal as v35. Exact command is recorded in the fleet contract draft. Do not change ADR-0013 v6.
- **Local proof:** Historical OpenCode disablement evidence is retained below. `check-state` and `check-memory` pass; fresh M3 evidence has three `PROVED` verifiers and passes acceptance validation. Full `tests_harness` is still running. Ruff `--select F` passes on nine touched files; default Ruff reports 360 baseline findings versus 366 at HEAD, with zero introduced findings. Separate Stage 2 release proof remains open.

**Impact:** OpenCode assignments stop at the working-tree entry points. Codex remains available in focused tests, where dispatch is mocked; no post-change live Codex OCI run was made. The prior OpenCode OCI evidence records what worked before disablement; it does not prove current availability. The pin check assumes the host owns and reviews the manifest; it does not attest a malicious host-supplied replacement manifest or spoofed image labels against an external approval record.
