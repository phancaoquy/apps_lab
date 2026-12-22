# S3-DSH-01: DeepSeek Harness OCI Adapter

Status: Upgraded to latest `@deepseek-ai/dsh@0.3.0-rc.4`, locally proved, and sealed in Harness v43 (commit `a2d6238`, `e27e319673d4`). [ADR-0015](../../03_adr/ADR-0015-s3-dsh-oci-adapter.md) v1 (seq 52) stays unmodified; [ADR-0016](../../03_adr/ADR-0016-s3-dsh-pin-0-3-0-rc-4.md) v1 (approved at ledger `d8339bcbf702`) supersedes only the package pin, npm integrity, Node floor, and worker image ID. Sealed Harness v45 (`2da5cd0`, `1ee613474445`) carries this pin unchanged.

## Separate Paseo ACP setup (v39 host observation)

The local desktop-managed Paseo daemon (`C:\Users\caoqu\.paseo`, Paseo 0.22.1) loaded `paseo-deepseek-harness@0.1.0-beta.26`. Its provider diagnostic says `dsh not found on PATH`; the plugin checks Node and runs `dsh --profile acp --version`. The CLI is absent from PATH and checked npm, bun, and pnpm global locations. `DEEPSEEK_API_KEY` and `DEEPSEEK_BASE_URL` are absent in process, user, and machine environments; `~/.dsh/.env` is absent. The Paseo provider command override is absent. `dsh --version`, `dsh --profile acp --help`, and `dsh --profile headless --help` therefore could not run locally. The daemon log records plugin loading, not an availability error; the provider diagnostic gives the exact error.

The user can make the **Paseo provider status** available with Node `>=24.9.0` already installed on this host, then:

```powershell
npm install -g --ignore-scripts @deepseek-ai/dsh@0.3.0-rc.4
dsh --version
dsh --profile acp --help
paseo provider diagnostic deepseek-harness --json
```

The tagged [CLI help](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.2.2-rc.5/docs/cli-help.md) supports the ACP and headless profiles. A valid key is needed to use an API-key model, but the plugin's availability check does not require one. `~/.dsh/.credentials.yaml` exists; its contents were not inspected. If model calls lack auth, configure the key through DSH's own settings or its documented host credential mechanism. Never paste a key into this plan, a shell command, or a Paseo provider override. These host setup steps do not satisfy any `DSH-AC` gate.

## Runtime contract

- Pin `@deepseek-ai/dsh@0.3.0-rc.4`, npm integrity `sha512-oFCpk2UMNSwwVECCq7HIbOD7zwg7z9CXkaDKXhUd00AdsE7fG6WFd4P32AN+qmO+uwvloK5QqHMReu1823p37Q==`, Node RepoDigest `node@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202` (`v24.24.0`, satisfies `^24.22.3 || >=26.13.1`), and worker image ID `sha256:e5c8211d5289b26a6321e026ecec9c0d024b20de2084f7f191fc701f3aea05ce`.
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

## Implemented v40 seams

| Path | Implemented change |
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

## Local proof and human gate

- [DSH-AC-06 receipt](../../../.harness/evidence/s3_dsh_ro_socket_probe.json): `PASS`, all 12 checks true (`sha256=1ecfeafd5efa742b3a38e07f49cc8b673c139ac64a60212fff520fb75496cad4`). Its `manifest_sha256` (`1e053857815c54879187affbf9bc06f81c1b18fde1188bb833072f32eccfd06a`) matches `.paseo-slp/s3-dsh-manifest.json` byte-for-byte.
- [DSH-AC-07 receipt](../../../.harness/evidence/s3_dsh_live_peer.json): `PASS` (`receipt_sha256=6d45df67ac4d7cacb5c7c9478b0aa0bfe7451b8000008b6b41d55530d89beca2`); the DSH `0.3.0-rc.4` peer edited one assigned `.rst` file in a disposable worktree via 5 streaming `deepseek-flash` calls to `POST https://api.deepseek.com/anthropic/v1/messages`. The Lead returned `ACCEPTED`, trusted scoped verification `PASS` with `0` remaining goals, and one human-owned `dsh` merge-queue entry. The changed file matched the prompt; cleanup found `0` orphan worktrees, containers, or runtime dirs.
- `DSH-AC-01..05` have implementation and negative-path tests in `tests_harness/test_s3_dsh_adapter.py`, including rejecting superseded `@deepseek-ai/dsh@0.2.2-rc.5`. The live probes and fresh M3 evidence cover `DSH-AC-06..08` locally. This is local proof, not Stage 2 or human release acceptance.
- Fresh M3 evidence: `.harness/runs/stage3-dsh-m3/m3_evidence.json`; `tla_tlc`, `cedar_policy`, and `z3_smt` are `PROVED`. Acceptance validation returned `bundle_sha256: af0edcfd564db3cfca021fe4246ca1edf07b27e26432cbbde9636ba99d4bb208`. The M3 bundle's runtime receipt fields cover the Codex baseline; the linked DSH-AC-06 and DSH-AC-07 receipts are separate live proof.
- WSL Linux socket/OCI tests: `92 passed, 0 failed, 0 skipped` (`57.84s`). The full Windows `tests_harness/` suite returned `537 passed, 14 skipped, 0 failed` (`535.41s`). Ruff passed on all four new Python files, `tests_harness/test_s3_dsh_adapter.py`, and `oci_runtime.py` (`--ignore E501,PLR0913`).

Harness v43 (`a2d6238`, `e27e319673d4`) sealed `@deepseek-ai/dsh@0.3.0-rc.4` with `ADR-0016 v1` (`d8339bcbf702`), and Harness v45 (`2da5cd0`, `1ee613474445`) retains it. Remote Stage 2 validation and production release remain separate human gates. No agent runs approval, commit, unlock, or push.
