# T-019 S3-first execution draft

## Status

**Status update (2026-12-22):** `T-019` reconciliation is closed under approved `ADR-0013 v6` (seq 43): the two `pending_human` `gm_account` `doc-pipeline` drafts are retained strictly as archived non-release smoke artifacts with no synthetic `T-028` task row. Sealed Harness v47 (`a918c16`, `be974dc36e93`), carrying v45 (`2da5cd0`, `1ee613474445`), v43 (`a2d6238`, `e27e319673d4`), `T-026 v2`, and `T-027 v1` (`94e3e1aa0ba8`, reporting-only), superseded the historical `UNSEALED` / v25 development snapshot below. Only remote Stage 2 and release acceptance remain open; see [STAGE3_OPEN.md](../../06_project/STAGE3_OPEN.md).

The user requested S3 first and deferred S2 continuation because a technical connection failure blocks the S2 server. T-019 local work continues while the Harness ledger is `UNSEALED`. The user approved this exception to the M2-before-S3 order and explicitly enabled both S3 plugins in the default profile on 2026-12-17. Remote S2 runtime checks resume when server connectivity returns; this decision does not count them as passed.

## Approved peer isolation model and local proof

The human chose one OCI/Docker container per peer. Each container gets only its filtered peer clone as a writable bind at `/workspace`. It gets a private `/tmp` tmpfs, `--cap-drop=ALL`, and `--security-opt=no-new-privileges`. The host `%TEMP%`, sibling peer paths, `01_base/`, and `harness/` must not enter the clone or the container mounts.

The local [OCI probe](../../../harness/plugins/paseo-slp/scripts/probe_oci.py) built an offline image on WSL Docker 29.7.2. Docker inspect showed one peer bind for each run, private `/tmp`, all capabilities dropped, no-new-privileges, a read-only root filesystem, and no network. Alpha and beta each wrote their own artifact. Alpha's attempt to write `/workspace/../beta/containment-probe.txt` exited 2 with `ENOENT`; no beta target appeared. The machine-readable receipt is `.harness/evidence/t019_oci_probe.json` (local generated evidence).

This proves the tested filesystem boundary for a shell process. Later receipts record a no-edit Codex turn, a final-image boundary probe, and an edited peer accepted after trusted scoped verification.

## First slice

Implement a local `paseo-slp` planning plugin that turns task IDs, dependencies, and whole-unit scope into a reviewable peer assignment plan. Whole-unit assignments match the current StateStore lock. The planner does not acquire locks or start peers. The lead remains responsible for accepting peer handbacks.

The first slice produces a plan without starting peers. It can run with the local host's current capabilities. An optional Paseo adapter comes later, after its source and pinned version are approved. Until then, a human can inspect the same plan on any host.

| Criterion | Acceptance evidence |
| --- | --- |
| T019-AC-01 | Given the same task, scope, and revision, two runs produce byte-identical assignment plans. |
| T019-AC-02 | If two peers claim overlapping writable paths, the planner refuses the second assignment. Cover shared addon files and overlapping parent and child paths. |
| T019-AC-03 | The planner respects dependencies, occupied scope, and the peer limit. It reports assignments held for later review. |
| T019-AC-04 | Preview works without a host adapter. It returns pending reasons for blocked assignments and leaves Git, SQLite, and worker processes untouched. |
| T019-AC-05 | With the plugin disabled, the existing S1–S2 plugin and schema inventory stays intact. |

## Following slices

1. Add host adapter selection, handback validation, and a disposable multi-worker run. Reject failed, stale, wrong-task, and wrong-scope handback evidence. Prove isolation at the runtime boundary. Workers receive only their allocated write scope. Access to verifier state, private keys, protected core source, and locked fixtures stays with the trusted host.
2. Add the standalone `doc-pipeline` design. Both technical and user documentation drafts need source references and a human review path. Existing deterministic AADR-08 release generation remains the integration boundary.
3. Run repeatability, rejection, and containment tests in a disposable environment. Publish evidence for human activation after the milestone policy is resolved.

## Execution spec for slices 2 and 3

The [approved S3 ADR](../../03_adr/ADR-0013-t019-per-peer-oci-and-s3-plugins.md) defines the mount boundary and runtime policies. Apply TDD to each public seam in this order:

| Seam | Required red-to-green case |
| --- | --- |
| Clone staging | A peer sees only its assigned unit; `.git` common-dir pointers, `01_base/`, `harness/`, secrets, symlinks, and sibling units are absent. Reject unsafe source paths. |
| OCI adapter | Docker inspect proves the `/workspace:rw` and `/run/s3-proxy:ro` binds, private `/tmp`, dropped capabilities, no-new-privileges, read-only root, and no Docker socket. Alpha-to-beta and Git escape writes fail. |
| Lead handback | Exact JSON fields and base commit match; actual diff stays within the unit; scoped verification reports `PASS` and zero remaining goals. Reject each mismatch. |
| `doc-pipeline` | `tech_spec.v1.json` validates source file/symbol and AC references; Technical and User Writer drafts land in separate paths and stay pending human review. AADR-08 release output is untouched. |

The trusted Lead prepares the filtered tree from a pinned commit and keeps the baseline manifest outside the bind. The peer receives no `harness/` or `01_base/` tree. The Lead performs all trusted checks after handback. The default `enabled_plugins` kept the M2 five-plugin inventory during development; the human later authorized both S3 plugins in the default profile.

**Dispatch gate:** The human approved the trusted host proxy, strict two-call host IPC, two private Unix sockets under one per-peer directory bind, and the pinned Node/Codex image for the Codex adapter. Docker records the exact base RepoDigest and rebuilt worker image ID in `.paseo-slp/s3-image-manifest.json`; the production-dispatch receipt is `.harness/evidence/t019_live_edited_peer_production.json`. S3 must follow the active coding-agent session and work through a subscription by default. API access is optional. The Codex image pin is adapter-specific. Both S3 plugins are now enabled by explicit human decision; the Harness lock remains unsealed until separate human M3 sign-off.

Current local gate result (2026-12-17): the Windows T-019 run passed 121 tests with 8 platform skips. The Linux worker bridge, host IPC, and host proxy files passed 60 tests with 0 skips. The prior full Windows `tests_harness/` run passed 413 tests with 8 platform skips. Ruff passed for S3 code and proof scripts. TLA, Cedar, and Z3 each reported `PROVED`. The human registered `base_account_budget` and `base_accounting_kit` as planned features and approved ADR-0013 v4, including the read-only socket bind. `check-state` passes against the v4 hash. The host run function composes staging, both sockets, OCI dispatch, trusted candidate verification, and review-only documentation drafts. No remote Stage 2 run was performed.

Live locked-image boundary follow-up: `.harness/evidence/t019_live_boundary.py` staged a disposable tracked alpha unit, created a container from the locked worker image, and validated its Docker inspect record before start. The container had two binds, two separate Unix sockets, uid 1000, read-only root, private `/tmp`, dropped capabilities, no new privileges, and no network. Alpha's beta write returned `ENOENT` (errno 2), direct outbound TCP returned errno 101, and `.git`, `01_base/`, and `harness/` were absent. The host proxy accepted only the configured inference endpoint, replaced the caller's auth header, and denied a link-local URL with 403. Kernel IPC returned 403 for a forbidden call and for a second handback. The receipt is `.harness/evidence/t019_live_boundary.json`. A later no-edit Codex turn ran inside the rebuilt image through the host subscription broker. It exited 0 and emitted a PASS handback; the receipt is `.harness/evidence/t019_live_session.json`. No provider API key was needed.

WSL/Linux follow-up: the worker bridge, host IPC, host proxy, host session, candidate, and handback test files passed 89 tests with 0 skipped. A full Linux T-019 run cannot collect `doc-pipeline` and planner tests using the Windows `.venv` packages: WSL lacks Linux `rpds` and `lxml` binaries, and its Python lacks `ensurepip`.

Broker review: optional API-key mode accepts only the exact OpenAI Responses and chat-completions endpoints. The subscription broker streams SSE chunks through the private Unix socket. A live Codex turn initially failed because the loopback bridge advertised HTTP/1.0 while sending chunked data. A red Linux test proved the mismatch. The corrected HTTP/1.1 bridge completed a no-edit Codex turn. The session source rereads host `auth.json` but does not initiate renewal; it fails closed if the token expires before another trusted host process refreshes it. A later edit turn exposed that nested user namespaces were unavailable in the OCI container. The rebuilt image `sha256:b8f079032ed1140bf8cec356db963f2f60c21c776aba4d307b47ca6239caabb5` runs Codex with its inner sandbox disabled, relying on the inspected OCI boundary. The production dispatcher accepted a one-docstring edit after trusted `verify gm_account --scoped` passed. Its review-only technical and user guide drafts were generated from the accepted file and AC-01; see `.harness/evidence/t019_accepted_gm_account_production/`.

Security review follow-up: Codex can run commands against paths visible inside its own OCI container. A read-only socket bind lets the peer connect to both host listeners but denies unlink of either socket name with `EROFS`. The disposable Docker [receipt](../../../.harness/evidence/t019_ro_socket_probe.json) and real [edited-peer receipt](../../../.harness/evidence/t019_live_edited_peer_ro_socket.json) record both checks. This proves the tested Docker settings, not protection against a compromised Docker daemon or later runtime changes.

## Running the preview

Enable `paseo-slp` in a disposable profile's `enabled_plugins`, then run `uv run odoo-harness slp plan <request.json>` there. The command prints JSON. For example, the request below offers independent work in two units.

```json
{
  "tasks": [
    {"task_id": "T-1", "target_unit": "alpha", "unit_path": "modules/alpha", "depends_on": []},
    {"task_id": "T-2", "target_unit": "beta", "unit_path": "modules/beta", "depends_on": []}
  ],
  "completed_tasks": [],
  "occupied_units": [],
  "max_peers": 2
}
```

## Activation

ADR-0013 v5 is approved. The edited handback, trusted scoped verification, and two documentation drafts have local proof. Worktree scheduling is approved as T-026 and under implementation; fleet sync remains a [draft contract](stage3-worktree-fleet-contracts-draft.md). Other coding-agent adapters remain later work; Codex is the first proved adapter. The human enabled `paseo-slp` and `doc-pipeline` in the default profile as an S3-before-S2 exception. Remote Stage 2 remains deferred because the server connection is unavailable. Human Harness approval v25 generated the M3 lock; T-026 changes to frozen assets require a new human-reviewed Harness update before resealing.

The active profile loads seven plugins and 18 schemas. `slp` and `doc-draft` CLI commands mount successfully. The M2 validator still requires its five-plugin, 17-schema profile. The M3 bundle is `.harness/runs/T019-M3-evidence-20261217/m3_evidence.json`; the Harness v21 approval records its hash. The focused M2/M3 tests passed 5/5 and Linux socket tests passed 60/60. The full Windows suite ended 412 passed, 3 failed, 8 skipped before v5 approval; all three failures came from the then-stale ADR hash. `check-state` now passes. The separate [freeze split inventory](../../../.harness/evidence/m3-freeze-split-20261217.md) records 23 T-019/M3, 54 other Harness, and 3 shared seal/CI frozen paths still dirty against `HEAD`. Do not use the old M2 bundle as proof of S3 acceptance.

## Design sources

- [Project roadmap and freeze rule](../../01_requirements/agentic-harness-requirements.md#72-project-roadmap-following-approval)
- [AADR-09 deferred S3 scope](aadr-09-micro-kernel-plugins.md#7-deferred-s3-backlog-t-019--out-of-s1s2-scope)
- [Existing peer workspace protocol](../../../.paseo-slp/workspace-protocol.md)
