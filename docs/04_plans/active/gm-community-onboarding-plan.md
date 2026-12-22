# `gm_community` Incremental Onboarding Plan

## Status & Scope

- **Status:** Proposal only (no edits applied to `gm_community`).
- **Source Harness baseline:** `apps_lab` `main` under sealed Harness `v47` (`a918c16`, hash `be974dc36e93`).
- **Target consumer repository:** `C:\Users\caoqu\home\workspace\gm_community` (read-only during planning).
- **Relationship to `T-027`:** `T-027` (`S3-FLEET-01`) closed as reporting-only HITL-approved (`task:T-027 v1`, `94e3e1aa0ba8`). Live fleet execution and reporting are verified; consumer brownfield onboarding is tracked separately here.

## Observed Baseline (2026-12-22)

- **Git branches:**
  - `main` is at `18ce3176315ac3c50f623d9c0dbdaf9917593274` (`ahead 1` vs `origin/main`) with untracked `node_modules/` and `uv.lock`.
  - `chore/install-odoo-harness` is at `5174f59383621a309fde7a35e25dec0b105774e8` (older `v33`/`v34` install snapshot).
- **Addon footprint:**
  - `02_modules/apps/`: `35` directories.
  - `02_modules/custom/`: `47` directories (`.gitignore` excludes `gm_trade_demo_setup` and `gm_l10n_vn_seed`, leaving ~`78` tracked production/custom addons plus the older `v34` `check-state` report of `80` unregistered addons).
- **Fleet preview & live receipt:**
  - `uv run odoo-harness slp-fleet preview` returned `action: "blocked"`, `conflicts: ["dirty_worktree"]`, `plan_sha256: 2e6bb5846314e38182a518ebd2202b5cbd04c24fcfe4dfa3149d2a1876f0eebb`.
  - First live run `S3-FLEET-LIVE-20261221` failed worktree checkout at `51.22s` (`worktree_creation_failed`, exit `128`, Windows `Filename too long`) and cleaned up.
  - Retry `S3-FLEET-LIVE-20261221-R2` completed in `501.40s` (`cli_exit: 0`, `status: FAIL`, `0` orphan worktrees) at [report.json](../../../.harness/runs/s3-fleet/S3-FLEET-LIVE-20261221-R2/report.json), recording real failures in `doctor`, `check-state`, `guard-freeze`, and brownfield `lint` gates.

## Non-Negotiable Guardrails

1. Do **not** bulk-register all ~`78` to `80` legacy addons into `features.json` without human-reviewed status classification.
2. Do **not** weaken `check-state`, `guard-freeze`, `doctor`, `verify-changed`, or `lint` gates to force a green consumer receipt.
3. Do **not** perform a bulk rewrite of untouched legacy addons during onboarding.
4. Keep `node_modules/`, `uv.lock`, and unapproved generated files out of `main` until explicitly reviewed.
5. Human-only actions remain strictly human-executed: `slp-fleet sync --apply`, branch merges, `odoo-harness approve`, and `git commit` / `git push`.

## Phase 0: Branch Hygiene & Harness `v47` Sync

- **Objective:** Clear the `dirty_worktree` conflict and upgrade `chore/install-odoo-harness` from the `v33`/`v34` snapshot to sealed `v47`.
- **Actions (in `gm_community`, only after human activation):**
  1. Decide disposition of untracked `node_modules/` and `uv.lock` on `main` (gitignore, relocate, or clean) so `git status` is clean.
  2. Update `.gitignore` to narrow `.agents/` to `.agents/skills/` so runtime-projected skills stay ignored while `.agents/hooks.json` can be tracked consistently.
  3. Confirm Python `3.12` pinning (`.python-version` or project pin) and Node tooling (`eslint`, `prettier`) so `doctor` exits `0` without environment drift.
  4. Enable `core.longpaths true` in the repository or global Windows Git config used by fleet worktrees.
  5. Sync Harness `v47` onto `chore/install-odoo-harness` using `uv run odoo-harness install <gm_community>` (or `update` once provenance matches) and resolve any staged `.harness-core/incoming/` conflicts (`docs/README.md`, `package.json`).
- **Exit Criteria:** `git status` clean, `slp-fleet preview` reports zero `dirty_worktree` conflicts, and `uv run --python 3.12 odoo-harness doctor` reports expected toolchain health.

## Phase 1: Human-Reviewed Addon Inventory

- **Objective:** Build an accurate `docs/06_project/features.json` inventory for `gm_community` without auto-fabricating pass states.
- **Actions:**
  1. Enumerate all `02_modules/apps/` (`35`) and `02_modules/custom/` (`47`) directories, explicitly separating excluded local-only seed/demo modules (`gm_trade_demo_setup`, `gm_l10n_vn_seed`).
  2. Have a human owner classify each tracked addon (for example: `planned`, legacy/baseline maintenance, deprecated, or active migration target).
  3. Add reviewed entries to `gm_community`'s `docs/06_project/features.json` in a dedicated PR/commit on the onboarding branch.
  4. Verify `uv run odoo-harness check-state` and `uv run odoo-harness check-memory` pass on the onboarding branch with zero gate relaxations.
- **Exit Criteria:** Every tracked addon has an explicit human-approved classification, and `check-state` exits `0`.

## Phase 2: Incremental Scoped Adoption

- **Objective:** Adopt Stage 1 gates incrementally on active work without disrupting existing legacy modules.
- **Actions:**
  1. Run `uv run odoo-harness verify <module> --scoped --fail-fast` on each **new or actively modified** addon.
  2. Track pre-existing brownfield lint/structural findings per module (from `S3-FLEET-LIVE-20261221-R2`) as scoped remediation tasks, fixing only touched modules or scheduled debt batches.
  3. Re-run `slp-fleet plan --command premerge` and a fresh fleet verification receipt after Phase 0 and Phase 1 merge to `gm_community`'s `main`.
  4. Keep Stage 2 Docker runtime testing separate until a Stage 2-capable host/CI runner executes it.
- **Exit Criteria:** Every newly added or edited addon passes `verify <module>` and `PRE_COMMIT=1 uv run odoo-harness verify-changed --read-only`, and fleet receipts reflect real verified status.

## Human Activation Gates

| Gate | Required Human Action |
| --- | --- |
| Start Phase 0 | Approve branch cleanup for `node_modules/`, `uv.lock`, and `.gitignore` narrowing on `gm_community` |
| Sync `v47` | Review staged incoming conflicts and run `install`/`update` or `slp-fleet sync --apply` |
| Close Phase 1 | Approve the ~`78` to `80` addon classification list before committing `features.json` |
| Merge to `main` | Review Phase 0/1 diff and merge `chore/install-odoo-harness` into `gm_community` `main` |
