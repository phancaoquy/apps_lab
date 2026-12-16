# ADR-0002: AADR-08 Module Technical Docs, Deterministic Version Bump & Release Ledger

## Status

Proposed (2026-12-09) — 0 Open Questions; ready for Human Review & sign-off to `Accepted`. Detailed requirements at [`docs/01_requirements/aadr-08-module-technical-docs.md`](../01_requirements/aadr-08-module-technical-docs.md).

## Context

- OCA `readme/` + `README.rst` capture narrative documentation only; the existing gate (`OCA-STRUCT-001`) checks only that `README.rst` is non-empty.
- No gate validates manifest `version`, changelogs, or technical-doc alignment after deployment.
- Long-term goal: every module must be extractable into a self-describing standalone repository while the harness retains project-wide release history and aggregated technical documentation.
- End-user documentation (User Docs) is out of scope and will be handled by a dedicated downstream plugin engine.

## Decision

1. **Tier by Inferability:** Each module stores only what cannot be derived from code (`readme/DESCRIPTION.md`, `USAGE.md`, `CONFIGURE.md`, `newsfragments/`, `HISTORY.md`), plus `README.rst` rendered deterministically from `readme/*.md` via `oca-gen-addon-readme` (pinned `OCA/maintainer-tools` commit SHA in `pyproject.toml`). Add zero non-OCA files inside addons.
2. **Deterministic Facts:** A pure static extractor (AST/XML/CSV, no Odoo imports) produces canonical `facts.json` per module, hashing `source_sha256` with `__manifest__.py` `"version"` stripped/normalized so `source_sha256` stays identical across `W`, `M`, and `R`. Working-tree facts are **not committed**; release snapshots are captured post-bump on `R` under `docs/06_project/modules/<module>/releases/<version>.facts.json`.
3. **Deterministic Version Bump:** Required bump (`initial`/`major`/`minor`/`patch`) is computed from facts diff against the latest release snapshot using fixed rules; ACL/record-rule changes classify as `minor` with `security_changed: true` acknowledged explicitly in `AADR-06`. Pre-first-release modules skip newsfragment/diff checks (`bump_level: "initial"`, `prev_version: null`) while requiring `readme/DESCRIPTION.md` & `USAGE.md` and `version == <series>.1.0.0`. `version` mutates solely via the release command authorized under folded `HITL-4/5`.
4. **Structured Changelog:** Every post-release change adds `readme/newsfragments/<id>.<type>.md`. On release, fragments compile deterministically into `readme/HISTORY.md` along with an auto-generated *Technical delta*, then fragments are removed.
5. **Dual Baseline & Non-Circular Release-Only Merge-Train:** Git-tracked `docs/06_project/module_releases.jsonl` is **strictly `event: "release"` only** (Core envelope + `stack_extensions.odoo_stack`, never touched by runtime deploy/rollback receipts in `.harness/runs/<tid>/deploy_receipt.<target_env>.json`). Atomic `AADR08_MERGE_RELEASE` (OS `.harness/merge_train.lock` + `pre_merge_main_sha` rollback) checks clean `merge-base..default_branch` diff, merges `W -> M`, runs `docs release` + `aggregate` -> `R` (`parent(R) == M`), and binds `R` post-commit via annotated tag `<module>-<version>`. Core + `odoo-stack` `"ReleaseValidate"` enforce `DOCS-008` via `git show` per `PLUG-002` (details in [`aadr-08`](../04_plans/active/aadr-08-module-technical-docs.md)).
6. **Gate:** `DOCS-001..009` (`oca-gen-addon-readme` temp renders in `.harness/tmp/<tid>/`) enforce `ERROR` once on `default_branch` or released (`main_commit_count >= 1 || prior_releases >= 1`); on initial onboarding (`0`/`0`), `DOCS-001/002/004/005` downgrade to `WARN` once (`EndOfTask` `docs release --dry-run` catches missing `readme/` on Branch B). `VerifyFast` runs pure AST `DOCS-001/003/004/005` (`DOCS-002/006/007` execute once at End-of-Task; `VerifyFull` runs Stage 2 `AC-12` upgrades), `docs release` includes `docs aggregate`, `i18n[]`/newsfragments classify `>= patch`, `required_bump == "none"` takes Branch A (`R = null`), and rollback fixes bump monotonically on `default_branch`.

## Consequences

- Technical documentation cannot silently drift from code: facts regenerate deterministically, rendered files are byte-checked, and `version` has a single writer.
- Standalone extracted modules retain complete narrative and technical change history (`HISTORY.md`); post-bump snapshots captured on `R` share identical canonical `source_sha256` with `W` and `M` and cross-check via annotated tag `<module>-<version>`.
- Onboarding a new base module on commit #1 is never blocked (`WARN` bypass once), while strict `ERROR` enforcement applies from commit #2 onward across `apps` and `custom`.
- Introduces a pinned dev dependency on `oca-maintainers-tools` (`oca-gen-addon-readme` pinned to an exact `OCA/maintainer-tools` commit SHA in `pyproject.toml`, checked by `uv run odoo-harness doctor`).
- CI checkouts running `check-state` must fetch full git tags (`fetch-tags: true` / `fetch-depth: 0`) to verify the dual baseline.
- Workers must write a short newsfragment for post-release code changes, adding minor per-task overhead.
- AST-based extraction cannot resolve dynamic runtime constructs; these are flagged in `dynamic[]` and runtime registry cross-checking remains in the Stage 2 backlog.
- Any future User Docs plugin depends only on versioned `facts.json` / `index.json` contracts (`schema_version`), remaining decoupled from internal harness mechanics.
