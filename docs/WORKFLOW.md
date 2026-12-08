# Repository Understanding & Authority

Repository code, types, schema/XML IDs in `01_base/community/` (and `01_base/enterprise/` when enabled), executable commands, tests, and `.harness/evidence/` hold current implementation truth. Product intent, rationale, and accepted rules remain with their explicit owners.

Use [`docs/README.md`](README.md) to locate sources; link to existing truth rather than duplicating summaries.

## Authority And Scope

- Respect the requested scope. **Inspection does not authorize edits**, starting services, installing packages, or mutating external configuration.
- Before changing externally observable policy, specs, or harness invariants, locate accepted repository authority (human-approved specs/ADRs/`CODING_STANDARDS.md`/`harness/config.yaml`).
- Code, repeated conventions, and **configurable defaults are not authority** for missing product policy. Stop at material unresolved business or security choices (`BA-OQ-001`) and request the smallest decision.
- Only invoke Harness meta-skills (`encode-invariant`, `improve-harness`) when the user explicitly requests them.

## Missing Capabilities

Before claiming a step can run or succeed, verify that required capabilities exist (`uv run odoo-harness doctor`, `check-ba`, `check-spec`, `check-state`). Report unavailable tools, missing Enterprise source trees, or unexecuted Stage 2 Docker suites honestly; keep unobserved state `Unknown`.

## Consumer Ownership

Consumer repositories own `01_base/` checkouts, `02_modules/` addons, `docs/00_raw_inputs/` through `docs/06_project/` (`00`..`06` specs, ADRs, plans, workflows, and state ledgers), credentials, and deployment targets. Harness installation and updates preserve consumer files via `merge` staging or human-directed conflict handling.

## Trust Through Evidence & Four Enforcement Levels

Report verification across these four distinct levels; never claim a higher level from evidence at a lower one:

| Level | Meaning | How to verify in `apps_lab` |
| --- | --- | --- |
| **Local validation** | Deterministic check executed on the working tree | `uv run odoo-harness premerge` / `verify <module>` + `.harness/evidence/latest-<module>.md` |
| **Optional hook** | Convenience local pre-commit / agent lifecycle guard | `.pre-commit-config.yaml`, `.agents/hooks.json` |
| **CI** | Checked-in workflow executed on PR/push | `.github/workflows/ci-stage1.yml`, `ci-stage2-runtime.yml` |
| **Branch protection** | Required status checks & merge blocking on GitHub | Must be verified via GitHub settings/API (never inferred from workflow files alone) |
