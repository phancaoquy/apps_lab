# Stage 3 OpenCode Runtime Disablement — Review Draft

**Status:** Implemented in the working tree on 2026-12-21 under the human-opened Harness v32 window. Human review and M3 reseal remain open. The v31 seal is historical; `HARNESS_LOCK.sha256` is absent while v32 is `UNSEALED`. No image or manifest was changed.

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

- **Human decision:** The human opened Harness v32 with reason `Disable OpenCode Stage 3 runtime`. Review the implementation and whole-request block rule before reseal. Assign a task ID if this change enters `tasks.json`.
- **Human Harness gate:** Review and approve the updated ADR-0013 hash first. The M3 seal command requires that approval before it can validate the evidence and write a new lock. Review the runtime diff and proof, then perform the human-only M3 reseal. No agent runs `odoo-harness approve`.
- **Local proof:** Focused negative-path tests returned `43 passed, 1 skipped`; the final full `tests_harness` run returned `467 passed, 11 skipped, 0 failed`. The first full run found two stale Codex pin fixtures; both passed after the fixture update. Fresh [M3 evidence](../../../.harness/runs/stage3-opencode-disablement-m3/m3_evidence.json) reports all three verifiers `PROVED`, and its read-only acceptance validator passed. A [disposable CLI receipt](../../../.harness/evidence/t032_opencode_disablement_cli.json) records `BLOCKED` for both mixed tasks and a Codex task carrying the OpenCode manifest, with no run directory or worktree entry. The real `slp-schedule` plugin command also returned `BLOCKED`. `check-state` and `check-memory` now report `MEM-HASH-001` for the proposed ADR-0013 v6 hash until human approval. `guard-freeze` reports five violations: the absent lock and four changed frozen runtime files. Strict lock validation follows human reseal. Separate Stage 2 release proof remains open.

**Impact:** OpenCode assignments stop at the working-tree entry points. Codex remains available in focused tests, where dispatch is mocked; no post-change live Codex OCI run was made. The prior OpenCode OCI evidence records what worked before disablement; it does not prove current availability. The pin check assumes the host owns and reviews the manifest; it does not attest a malicious host-supplied replacement manifest or spoofed image labels against an external approval record.
