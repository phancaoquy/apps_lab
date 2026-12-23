# Repository Understanding & Authority

Code, schema/XML IDs in `01_base/community/` (plus `01_base/enterprise/` when enabled), executable commands, tests, and `.harness/evidence/` hold implementation truth. Product intent and accepted rules stay with their explicit owners.

Use [`docs/README.md`](README.md) to locate sources; link to truth instead of duplicating summaries.

## Authority And Scope

- **Stay inside requested scope:** Inspection does not authorize edits, starting services, installing packages, or changing external config.
- **Require accepted authority:** Before changing observable policy, specs, or invariants, cite human-approved specs, ADRs, `CODING_STANDARDS.md`, or `harness/config.yaml`.
- **Defaults are not policy:** Code, conventions, and configurable defaults are not authority for missing product policy. Stop at material unresolved choices (`BA-OQ-001`) and ask for the smallest decision.
- **Explicit meta-skills only:** Invoke `encode-invariant` or `improve-harness` only when explicitly requested.

## Missing Capabilities

- **Verify before claiming:** Run `uv run odoo-harness doctor`, `check-ba`, `check-spec`, and `check-state` before stating a step can run or pass.
- **Report gaps honestly:** Surface unavailable tools, missing Enterprise trees, and unexecuted Stage 2 Docker suites; mark unobserved state `Unknown`.

## Consumer Ownership

- **Consumer-owned trees:** `01_base/`, `02_modules/`, `docs/00_raw_inputs/` through `docs/06_project/`, credentials, and deployment targets belong to the consumer repo.
- **Safe updates:** Harness installs and updates preserve consumer files via `merge` staging or human-directed conflict handling.

## Trust Through Evidence & Four Enforcement Levels

Report verification across all `4` levels separately. Never infer a higher level from evidence at a lower level.

| Level | Meaning | How to Verify in `apps_lab` |
| --- | --- | --- |
| **Local validation** | Deterministic check on working tree | `uv run odoo-harness premerge` / `verify <module>` + `.harness/evidence/latest-<module>.md` |
| **Optional hook** | Local pre-commit or lifecycle guard | `.pre-commit-config.yaml`, `.agents/hooks.json` |
| **CI** | Checked-in workflow run on PR/push | `.github/workflows/ci-stage1.yml`, `ci-stage2-runtime.yml` |
| **Branch protection** | Required checks blocking GitHub merge | Check GitHub settings/API (never infer from YAML) |
