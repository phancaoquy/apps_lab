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

## Architecture & Domain References

- Domain Glossary: [`docs/GLOSSARY.md`](../GLOSSARY.md)
- Edition & Foundation Policy: [`harness/config.yaml`](../../harness/config.yaml)
- Coding Standards: [`CODING_STANDARDS.md`](../../CODING_STANDARDS.md)
