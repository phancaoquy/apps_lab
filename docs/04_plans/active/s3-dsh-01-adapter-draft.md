# S3-DSH-01: DeepSeek Harness OCI Adapter Draft

Status: Draft for human review under sealed Harness v39 (`a18d9362482a`, `7a2d8b8`). [ADR-0015](../../03_adr/ADR-0015-s3-dsh-oci-adapter.md) is Proposed. This plan does not enable DSH dispatch or authorize a v40 unlock.

## Separate Paseo ACP setup

The local desktop-managed Paseo daemon (`C:\Users\caoqu\.paseo`, Paseo 0.22.1) loaded `paseo-deepseek-harness@0.1.0-beta.26`. Its provider diagnostic says `dsh not found on PATH`; the plugin checks Node and runs `dsh --profile acp --version`. The CLI is absent from PATH and checked npm, bun, and pnpm global locations. `DEEPSEEK_API_KEY` and `DEEPSEEK_BASE_URL` are absent in process, user, and machine environments; `~/.dsh/.env` is absent. The Paseo provider command override is absent. `dsh --version`, `dsh --profile acp --help`, and `dsh --profile headless --help` therefore could not run locally. The daemon log records plugin loading, not an availability error; the provider diagnostic gives the exact error.

The user can make the **Paseo provider status** available with Node `>=24.9.0` already installed on this host, then:

```powershell
npm install -g --ignore-scripts @deepseek-ai/dsh@0.2.2-rc.5
dsh --version
dsh --profile acp --help
paseo provider diagnostic deepseek-harness --json
```

The tagged [CLI help](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.2.2-rc.5/docs/cli-help.md) supports the ACP and headless profiles. A valid key is needed to use an API-key model, but the plugin's availability check does not require one. `~/.dsh/.credentials.yaml` exists; its contents were not inspected. If model calls lack auth, configure the key through DSH's own settings or its documented host credential mechanism. Never paste a key into this plan, a shell command, or a Paseo provider override. These host setup steps do not satisfy any `DSH-AC` gate.

## Candidate runtime contract

- Pin `@deepseek-ai/dsh@0.2.2-rc.5`, npm integrity `sha512-cNbp12tLYLUTXaVli7zwwMjzmmEVCD1PRldg4oKtXM4+lFYckcaliMS2PU/FoThB4iAN/fKOSID0nrtRZU4Gjw==`, a Node `>=24.9.0` base RepoDigest, and the final image ID. No image digest is selected or built under v39.
- Inside OCI, use `dsh --profile headless --permission-mode danger-full-access --approval-policy never --json -` and stream the task through stdin. Require exit 0 and a terminal `final.reason.kind === 'completed'`. No CLI, patch, profile, model endpoint, or permission flag override comes from the peer.
- Set `DEEPSEEK_BASE_URL` to the bridge's loopback Messages-compatible root. Set `DEEPSEEK_API_KEY` only to a fixed inert sentinel needed by DSH's local key check. The trusted proxy strips that header and injects the real host key as `x-api-key`. Never mount a real key, `.env`, credential store, or host home.
- Allow outbound host proxy traffic only to pinned public addresses for exact `POST https://api.deepseek.com/anthropic/v1/messages`. The tagged [transport](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.2.2-rc.5/packages/llm/llm-deepseek/README.md) uses Anthropic Messages. It does not send `/chat/completions` or `/v1/chat/completions` for this route. The [request source](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.2.2-rc.5/packages/llm/llm-deepseek/src/adapter.ts) sends `x-api-key`, `anthropic-version: 2023-06-01`, `content-type: application/json`, and `accept: text/event-stream`. Deny Files, model listing, account, search, telemetry, redirects, and custom roots in the first proof.
- Use the same `llm.sock` and `kernel.sock` read-only socket directory, bounded proxy limits, `/usr/local/bin/s3-code-search`, exact handback, trusted scoped verification, and human-only merge queue as ADR-0013.

## Acceptance checks

| ID | Required proof before DSH dispatch |
| --- | --- |
| `DSH-AC-01` | `worker/Dockerfile.dsh` and `.paseo-slp/s3-dsh-manifest.json` lock the Node RepoDigest, DSH version and npm integrity, built image ID, UID `1000:1000`, and `git` absence. Reject stale or mismatched pins before container start. |
| `DSH-AC-02` | Inspect a live container: `--network none`, `--read-only`, `--cap-drop=ALL`, no-new-privileges, private workspace and tmpfs, exactly two read-only socket binds, no Docker socket, and zero credentials in env, files, mounts, or handback. The fixed sentinel is not a credential. Both socket unlink attempts return `EROFS`. |
| `DSH-AC-03` | `DeepSeekAuth` reads only the trusted host key. The proxy strips peer auth, injects `x-api-key`, pins DNS, accepts only exact official `POST /anthropic/v1/messages`, rejects all other hosts, paths, methods, redirects, and private IPs, and redacts secret and sentinel from errors, logs, and receipts. |
| `DSH-AC-04` | The bridge emits the exact ADR-0013 handback fields once. The Lead rejects stale base, extra fields, wrong unit, out-of-scope paths, missing artifacts, or changed hashes. The trusted host alone runs `verify <unit> --scoped --fail-fast --format goal` and requires exit 0, `PASS`, and zero remaining goals. |
| `DSH-AC-05` | `scheduler.py` and `dispatch_cli.py` reject DSH before staging if pins, key, image, flags, or policy are absent. Preserve the two-peer cap and whole-request rejection. Preview makes no worktree, Docker, socket, credential read, or ledger change. OpenCode remains `adapter_disabled: opencode`. |
| `DSH-AC-06` | A live disposable worker connects to both read-only sockets, gets an allowed LLM and size-capped code-search response, receives `EROFS` when unlinking each socket, cannot call forbidden host IPC or outbound TCP, and has no `git`. Keep a redacted, hashed receipt. |
| `DSH-AC-07` | A live DSH headless task edits one assigned file in a disposable peer. The Lead checks its exact diff and handback, runs trusted scoped verification, and records `ACCEPTED` in a human-only `merge_queue`. A rejected task never reaches that queue. |
| `DSH-AC-08` | Tear down all disposable workers, sockets, tmpfs, and worktrees with zero orphans. Produce fresh DSH receipts and M3 evidence with all three verifiers `PROVED`, matching source and schema hashes, and an acceptance validator pass. Keep Stage 2 and human approval separate. |

## Future human-unlocked v40 seams

| Path | Planned change |
| --- | --- |
| `harness/plugins/paseo-slp/scripts/host_auth.py` | Add `DeepSeekAuth` for host-only `DEEPSEEK_API_KEY` lookup. |
| `harness/plugins/paseo-slp/scripts/host_proxy.py` | Add a separate exact DeepSeek Messages policy, DNS pinning, `x-api-key` injection, and redaction. |
| `harness/plugins/paseo-slp/scripts/oci_runtime.py` | Check DSH pin, image, container boundary, and endpoint before dispatch. |
| `harness/plugins/paseo-slp/scripts/run_peer.py` | Start the DSH socket broker and pass a bounded assignment through the shared trusted handback path. |
| `harness/plugins/paseo-slp/scripts/scheduler.py` | Admit DSH only after its fail-closed gates; retain the two-peer cap. |
| `harness/plugins/paseo-slp/scripts/dispatch_cli.py` | Add explicit DSH selection and a side-effect-free preview. |
| `harness/plugins/paseo-slp/worker/Dockerfile.dsh` | Build the pinned, non-root, git-absent OCI worker. |
| `harness/plugins/paseo-slp/worker/bridge_dsh.py` | Connect local DSH Messages traffic to `llm.sock`, code search and handback to `kernel.sock`. |
| `.paseo-slp/s3-dsh-manifest.json` | Record immutable package, base, and worker image identities. |
| `tests_harness/test_s3_dsh_adapter.py` | Cover positive routing and negative boundary cases before live probes. |

## Human gates

Review [ADR-0015](../../03_adr/ADR-0015-s3-dsh-oci-adapter.md), this plan, and the docs-only diff first. A human may then run these PowerShell commands from the repository root:

```powershell
uv run odoo-harness approve adr ADR-0015-s3-dsh-oci-adapter --by phancaoquy
uv run odoo-harness render-status
git add docs/03_adr/ADR-0015-s3-dsh-oci-adapter.md docs/03_adr/README.md docs/04_plans/active/s3-dsh-01-adapter-draft.md docs/06_project/STAGE3_OPEN.md docs/06_project/AGENTIC_SYSTEM_COMPLETENESS.md docs/06_project/CURRENT_STATUS.md docs/06_project/timeline.jsonl docs/06_project/approvals.jsonl
git diff --cached --check
git commit -m "docs: propose S3 DeepSeek OCI adapter"
```

After a separate review of the v40 code scope, a human may choose to open the build window:

```powershell
uv run odoo-harness harness unlock --reason "S3-DSH-01 OCI adapter v40" --by phancaoquy
```

The `git add` command includes the append-only proposal log, approval ledger, and rendered status file. Review the staged diff before committing. No agent runs approval, commit, unlock, or push.
