# ADR-0016: Upgrade S3-DSH-01 OCI Pin to `@deepseek-ai/dsh@0.3.0-rc.4`

## Status

Proposed. This record is for human review under unsealed Harness v42 (commit `0117322`). It supersedes only the package version, npm integrity, Node engine floor, and built worker image ID pinned in [ADR-0015](ADR-0015-s3-dsh-oci-adapter.md). All other boundaries in ADR-0015 v1 remain unchanged.

## Context

[ADR-0015 v1](ADR-0015-s3-dsh-oci-adapter.md) (approved at ledger sequence 52, `39027ac5ebe0`) pinned `@deepseek-ai/dsh@0.2.2-rc.5` and was implemented and sealed under Harness v41 (`0117322`, `5cafbd17c61b`). On 2026-12-22, the operator requested upgrading the DeepSeek Harness pin to the latest npm release.

The live npm registry reports `@deepseek-ai/dsh@0.3.0-rc.4` under both `latest` and `next` dist-tags:

- `dist.integrity`: `sha512-oFCpk2UMNSwwVECCq7HIbOD7zwg7z9CXkaDKXhUd00AdsE7fG6WFd4P32AN+qmO+uwvloK5QqHMReu1823p37Q==`
- `engines.node`: `^24.22.3 || >=26.13.1`

The existing immutable Node base image `node@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202` runs Node `v24.24.0`, which satisfies `^24.22.3`. To preserve ADR immutability, ADR-0015 v1 stays unmodified on disk and this ADR records the updated pin.

## Decision

1. **Supersede only the DSH CLI and image pin.** Update `harness/plugins/paseo-slp/worker/Dockerfile.dsh`, `harness/plugins/paseo-slp/scripts/oci_runtime.py`, and `.paseo-slp/s3-dsh-manifest.json` to:
   - `worker_cli_spec`: `@deepseek-ai/dsh@0.3.0-rc.4`
   - `worker_cli_integrity`: `sha512-oFCpk2UMNSwwVECCq7HIbOD7zwg7z9CXkaDKXhUd00AdsE7fG6WFd4P32AN+qmO+uwvloK5QqHMReu1823p37Q==`
   - `base_repo_digest`: `node@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202` (unchanged)
   - `worker_image_id`: `sha256:e5c8211d5289b26a6321e026ecec9c0d024b20de2084f7f191fc701f3aea05ce`
2. **Tighten the build-time Node check.** `Dockerfile.dsh` enforces semver range `^24.22.3 || >=26.13.1` (accepts Node `24.22.3+` in major `24` and `26.13.1+` in major `26+`; rejects major `25` and older patch versions).
3. **Reject the superseded pin in regression tests.** `tests_harness/test_s3_dsh_adapter.py` asserts that `@deepseek-ai/dsh@0.2.2-rc.5` is rejected by `validate_enabled_pin`.
4. **Keep all ADR-0015 runtime and security controls.** `USER 1000:1000`, `git` absence, `--network none`, `--read-only`, `--cap-drop=ALL`, `no-new-privileges`, two read-only sockets (`llm.sock` and `kernel.sock`), host-only `DeepSeekAuth`, exact `POST https://api.deepseek.com/anthropic/v1/messages` allowlist, inert sentinel redaction, trusted scoped verification, and human-only `merge_queue` remain unchanged.

## Consequences

The WSL image `apps-lab-s3-dsh-worker:0.3.0-rc.4` replaces `0.2.2-rc.5` as the sole pinned DSH worker image. Live `DSH-AC-06` and `DSH-AC-07` probes must pass against the new image ID and matching `manifest_sha256` before human approval and Harness v43 reseal. ADR-0013 v6, ADR-0014 v1, ADR-0015 v1, OpenCode disablement, Core Cedar policy/schema, and remote Stage 2 status remain unchanged.
