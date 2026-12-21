# Agentic System Completeness — 2026-12-21

**Completeness statement: Partial.** Two of seven current Stage 3 technical slices have local proof (**28.57%**). The tracked implementation tasks are `32/32` done. The human opened Harness v32 for OpenCode disablement; v32 remains `UNSEALED`. OpenCode's prior implementation is excluded historical work. These figures do not establish full agentic-system acceptance. The task count excludes the active `T-019` plan and Option B fleet and refresh work. No single whole-system percentage is justified while task approval and Stage 2 release proof remain separate gates.

## Numerical status

| Measure | Result | What it counts |
| --- | ---: | --- |
| Tracked task closure | **32/32 (100%)** | Registry tasks only; it excludes current unregistered Stage 3 work. |
| Current M3 seal | **0/1 (0%)** | Human opened v32; the next Harness approval would record v33. |
| Current state and memory checks | **0/2 pass (0%)** | Both report `MEM-HASH-001` for proposed ADR-0013 v6 until human approval. |
| Current Harness tests | **467 passed, 11 skipped, 0 failed** | Final full v32 `tests_harness` run; skipped cases remain unproved. |
| Historical M3 v31 lock | **315/315 (100%)** | LF-normalized hash match before v32 unlock; not a current lock result. |
| Stage 3 technical completion | **2/7 (28.57%)** | Codex OCI dispatch and two-peer scheduler have the required local execution and auth proof. |
| Stage 3 partial technical work | **2/7 (28.57%)** | Fleet lacks a registered-project run, and Codex renewal lacks a real expired-token proof. |
| Stage 3 technical work without adapter | **3/7 (42.86%)** | `agy`, Claude, and `dsh` (DeepSeek Harness) have no pinned OCI adapter proof. |
| Separate Stage 3 task approvals | **1/7 (14.29%)** | Only `T-026` has an explicit task approval among these seven slices. |
| OpenCode local runtime block | **1/1 (100%)** | Working-tree schedule, dispatch, peer, and pin checks block OpenCode. Human reseal remains open. |
| OpenCode sealed disablement | **0/1 (0%)** | The next M3 seal requires human review and approval. |
| `T-019` document acceptance | **0/2 (0%)** | Technical draft and user guide still record `pending_human`. |
| Remote Stage 2 validation | **0/1 (0%)** | No current remote runner result; `stage2.enabled: false`. |

The seven current Stage 3 slices have equal weight only in this reporting metric. Partial work counts as zero in the **2/7** completion figure. The user excluded OpenCode from the remaining scope on 2026-12-21; its prior proof stays outside the denominator. The [disablement review](../04_plans/active/stage3-opencode-disablement-draft.md) records the local block and pending human seal. These percentages are not an approved project score or release decision. The [Stage 3 report](STAGE3_OPEN.md) names each slice and its evidence.

Linked `.harness/` receipts are local, gitignored evidence. They require a separate evidence bundle to resolve from a fresh checkout.

This assessment uses the [system requirements](../01_requirements/agentic-harness-requirements.md), [authority and evidence levels](../WORKFLOW.md), [task registry](tasks.json), and [approval ledger](approvals.jsonl). It separates implemented code, local proof, human approval, and release validation.

| Gate | Evidence in the current checkout | Status |
| --- | --- | --- |
| Core and tracked work | `tasks.json` ends with approved `T-026` and marks `32/32` tasks done. M3 v31 was `SEALED` in approval seq 41; the human then opened v32 for OpenCode disablement. | Tracked scope closed; the next seal is pending. The count omits current Stage 3 work outside the registry. |
| Formal M3 architecture | [Fresh v32 M3 evidence](../../.harness/runs/stage3-opencode-disablement-m3/m3_evidence.json) reports `PROVED` for TLA, Cedar, and Z3; its read-only acceptance validator passed. The final full v32 suite returned **467 passed, 11 skipped, 0 failed**. The v31 baseline matched 315/315 locked files and returned **458 passed, 11 skipped**. The v31 lock file is now absent under the v32 unlock. | Local formal proof and tests passed; current strict lock validation awaits human reseal. |
| Local multi-agent execution | [Two-peer Codex receipt](../../.harness/evidence/t026-live-two-peers.json) shows overlapping OCI peers and two `PASS` trusted handbacks in a human-only merge queue. `T-026` has human task approval v2. | Local Codex slice accepted; no merge approval or code-promotion result follows from the receipt. |
| Stage 3 Option B | Fleet code and tests exist. [Historical OpenCode edited peer](../../.harness/evidence/t028_opencode_live_peer.json) records `ACCEPTED` and trusted scoped verification `PASS`. The v32 working tree blocks OpenCode before auth, image inspection, or Docker. Focused disablement tests returned **43 passed, 1 skipped**. Positive Codex tests use mocked dispatch. | Fleet remains partial; OpenCode is excluded from remaining acceptance scope. In-scope work lacks permanent task IDs and task approvals. No post-change live Codex OCI run is recorded. |
| Stage 3 breadth | Codex has pinned OCI execution evidence. The Codex renewal hook has focused tests. The user clarified that `dsh` means DeepSeek Harness. | `agy`, Claude, DeepSeek Harness, and unattended renewal across a real expired token are unproved. |
| Documentation and state | The [technical draft](../../.harness/evidence/t019_accepted_gm_account_production/docs/technical/gm_account.md) and [user guide draft](../../.harness/evidence/t019_accepted_gm_account_production/docs/user-guide/gm_account.md) remain `pending_human`; `T-019` is active in its plan but absent from `tasks.json`. Both drafts cite exact-allocation `AC-01` for `_is_integer` group-index validation, and the user guide states no workflow change. The proposed ADR-0013 v6 hash makes current `check-state` and `check-memory` report `MEM-HASH-001`. | Human ADR approval must clear the hash check. Document trace fit, guide scope, and task-record reconciliation remain open. |
| Stage 2 and release | `harness/config.yaml` has `stage2.enabled: false`; the remote CI/CD runner connection remains unavailable in the [Stage 3 report](STAGE3_OPEN.md). | Remote Stage 2 validation and code promotion remain unproved. Local Stage 3 execution does not depend on that remote runner. |

## Completion gates still open

1. Review the fleet contract, assign task IDs for in-scope work, and record any task approvals through the human workflow.
2. Review the two `doc-pipeline` drafts and reconcile `T-019` with the task registry.
3. Prove the remaining requested agent adapters and a real expired-token Codex renewal if they remain in scope.
4. Restore the Stage 2 runner and collect its separate CI/CD evidence before claiming release readiness.
5. Review and approve the updated ADR-0013 hash. Then review the OpenCode block and fresh M3 proof, and complete the next human-only M3 seal.

The historical v31 M3 seal covered its frozen Harness files. Current v32 changes await reseal. Neither seal certifies the fleet contract, remote sync actions, all requested adapters, or production release. ADR-0013 v6 now records the disablement and remains proposed; the ledger records the prior v5 hash. A Windows symlink test remains skipped, and the remote Stage 2 runner remains unavailable.
