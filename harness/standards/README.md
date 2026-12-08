# Multi-Version Odoo & OCA Standards Hub (`harness/standards/`)

This directory makes the harness **version-generic** and supports managing **multiple Odoo projects** across versions (`16.0`, `17.0`, `18.0`, `19.0`, `20.0`, and future releases) without deleting older profiles.

## Directory Layout

- `versions/<major>.<minor>/profile.yaml` — Deterministic rule flags consumed by AST/XML/JS/ESLint/pylint-odoo checks.
- `versions/<major>.<minor>/sources.yaml` — Official Odoo Developer Reference + Coding Guidelines + OCA standard URLs and snapshot hashes.
- `versions/<major>.<minor>/references/` — Cached plain-text snapshots crawled by `odoo-harness sync-standards`.

## Adding or Updating a Version

Version folders are strictly **additive**. To inspect or add a version:

```bash
uv run odoo-harness detect-version
uv run odoo-harness sync-standards --version 19.0 --apply
uv run odoo-harness sync-standards --version 20.0 --offline
```
