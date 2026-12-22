# Architecture Decision Records & Resources (`docs/03_adr/`)

Record non-trivial architectural and domain-boundary decisions as numbered ADRs (`ADR-XXXX-<slug>.md`).

Create a new ADR via:

```powershell
uv run odoo-harness adr new "<decision title>"
```

Required sections verified deterministically by `uv run odoo-harness check-state`:
- `# ADR-XXXX: <Title>`
- `## Status` (`Proposed`, `Accepted`, `Deprecated`, or `Superseded`)
- `## Context`
- `## Decision`
- `## Consequences`

## Index

| ADR | Title / Scope |
| --- | --- |
| [`ADR-0001`](ADR-0001-deterministic-oca19-harness.md) | Deterministic OCA 19.0 Harness |
| [`ADR-0002`](ADR-0002-aadr-08-module-technical-docs.md) | `AADR-08`: Module Technical Docs & Release Ledger |
| [`ADR-0003`](ADR-0003-aadr-01-ba-post-bpmn-ac-contract.md) | `AADR-01`: BA Post-BPMN & AC Contract |
| [`ADR-0004`](ADR-0004-aadr-02-tiered-ui-design-gate.md) | `AADR-02`: Tiered UI Design Gate |
| [`ADR-0005`](ADR-0005-aadr-03-core-boundary-dep-dag.md) | `AADR-0005` / `AADR-03`: Core Boundary & Dependency DAG |
| [`ADR-0006`](ADR-0006-aadr-04-atomic-exec-loop-hooks-static.md) | `AADR-04`: Atomic Execution Loop, Hooks & Static Gates |
| [`ADR-0007`](ADR-0007-aadr-05-verification-kernel-proof-state.md) | `AADR-05`: Verification Kernel & Proof State |
| [`ADR-0008`](ADR-0008-aadr-06-one-way-report-hitl-review.md) | `AADR-06`: One-Way Report & HITL Review |
| [`ADR-0009`](ADR-0009-aadr-07-idempotent-deploy-contracts-thin-fsm.md) | `AADR-07`: Idempotent Deploy Contracts & Thin FSM |
| [`ADR-0010`](ADR-0010-aadr-09-micro-kernel-pluggable-architecture.md) | `AADR-09`: Micro-Kernel Pluggable Architecture |
| [`ADR-0011`](ADR-0011-aadr-00-phase0-formal-verifier-plugins.md) | `AADR-00`: Phase 0 Formal Verifier Plugins |
| [`ADR-0012`](ADR-0012-aadr-10-skill-governance-portability-and-odoo-i18n.md) | `AADR-10`: Skill Governance, Portability & `odoo-i18n` |
| [`ADR-0013`](ADR-0013-t019-per-peer-oci-and-s3-plugins.md) | `T-019`: Per-Peer OCI Execution and S3 Plugins (v6 approved at ledger sequence 43; file retained) |
| [`ADR-0014`](ADR-0014-s3-agy-worktree-cedar-adapter.md) | `S3-AGY-01`: Host-Worktree, Core Cedar, and Trusted Handback (v1 approved at ledger `27484ab8eb06`; file retained Proposed) |
| [`ADR-0015`](ADR-0015-s3-dsh-oci-adapter.md) | `S3-DSH-01`: DeepSeek Harness OCI Adapter (v1 approved at ledger seq 52; file retained Proposed) |
| [`ADR-0016`](ADR-0016-s3-dsh-pin-0-3-0-rc-4.md) | `S3-DSH-01`: Upgrade OCI Pin to `@deepseek-ai/dsh@0.3.0-rc.4` (v1 approved at ledger `d8339bcbf702`; file retained Proposed) |

## Architecture & Domain References

- Domain Glossary: [`docs/GLOSSARY.md`](../GLOSSARY.md)
- Edition & Foundation Policy: [`harness/config.yaml`](../../harness/config.yaml)
- Coding Standards: [`CODING_STANDARDS.md`](../../CODING_STANDARDS.md)
