# Architecture Decision Records (`docs/03_adr/`)

Record non-trivial architectural and domain-boundary decisions as numbered ADRs (`ADR-XXXX-<slug>.md`).

```powershell
uv run odoo-harness adr new "<decision title>"
```

## Required Sections (`check-state`)

- **Heading:** `# ADR-XXXX: <Title>`
- **Lifecycle:** `## Status` (`Proposed`, `Accepted`, `Deprecated`, or `Superseded`)
- **Body:** `## Context`, `## Decision`, and `## Consequences`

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
| [`ADR-0013`](ADR-0013-t019-per-peer-oci-and-s3-plugins.md) | `T-019`: Per-Peer OCI & S3 Plugins (v6, seq 43) |
| [`ADR-0014`](ADR-0014-s3-agy-worktree-cedar-adapter.md) | `S3-AGY-01`: Host-Worktree, Cedar, Handback (v1 `27484ab8eb06`) |
| [`ADR-0015`](ADR-0015-s3-dsh-oci-adapter.md) | `S3-DSH-01`: DeepSeek Harness OCI Adapter (v1, seq 52) |
| [`ADR-0016`](ADR-0016-s3-dsh-pin-0-3-0-rc-4.md) | `S3-DSH-01`: OCI Pin `@deepseek-ai/dsh@0.3.0-rc.4` (v1 `d8339bcbf702`) |

> Note: `ADR-0014`, `ADR-0015`, and `ADR-0016` retain `Proposed` in-file text after ledger approval.

## Architecture & Domain References

- **Domain glossary:** [`docs/GLOSSARY.md`](../GLOSSARY.md)
- **Foundation policy:** [`harness/config.yaml`](../../harness/config.yaml)
- **Coding standards:** [`CODING_STANDARDS.md`](../../CODING_STANDARDS.md)
