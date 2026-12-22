# `gm_community` Incremental Onboarding Plan

## Status & Scope

- **Status:** Phase 0 executed on `chore/install-odoo-harness` (uncommitted, awaiting human review/commit; `gm_community` `main` untouched). Phase 1 inventory verified below and awaiting human classification decision.
- **Source Harness baseline:** `apps_lab` `main` under sealed Harness `v51` (`50990af`, hash `1ce9921673c1`).
- **Target consumer repository:** `C:\Users\caoqu\home\workspace\gm_community` (work strictly on `chore/install-odoo-harness`; `main` stays at `18ce3176315ac3c50f623d9c0dbdaf9917593274`).
- **Relationship to `T-027`:** `T-027` (`S3-FLEET-01`) closed as reporting-only HITL-approved (`task:T-027 v1`, `94e3e1aa0ba8`). Live fleet execution and reporting are verified; consumer brownfield onboarding is tracked separately here.

## Observed Baseline & Phase 0 Execution (2026-12-22)

- **Git branches:**
  - `main` remains untouched at `18ce3176315ac3c50f623d9c0dbdaf9917593274` (`ahead 1` vs `origin/main`).
  - `chore/install-odoo-harness` (`5174f59383621a309fde7a35e25dec0b105774e8`) was clean on checkout (already ignores `node_modules/` and `uv.lock`); `core.longpaths true` is now set locally.
- **Phase 0 `v51` update (`chore/install-odoo-harness`, uncommitted):**
  - Narrowed `.gitignore` from `.agents/` to `.agents/skills/` (only that 1 line changed).
  - `uv run odoo-harness update C:\Users\caoqu\home\workspace\gm_community` returned `added=6, updated=13, unchanged=149, conflicts=148`.
  - Conflict classification of `.harness-core/incoming/`: **`144` pure CRLF-vs-LF mismatches** (LF-normalized bytes identical) + **`4` real v51 updates** (`harness/hooks/pre_tool_guard/{__init__,attr_dispatch,path_scope,run_command_parser}.py`, none customized in `gm_community` since `55369ddc5`). Do **not** discard the 4 `pre_tool_guard` incoming files blindly; copy them from `.harness-core/incoming/` before committing Phase 0 so `interactive_guard.py` and the Linux case-folding security fix stay consistent.
- **Phase 0 toolchain verification (`chore/install-odoo-harness`):**
  - `uv sync --python 3.12`: `PASS`.
  - `uv run --python 3.12 odoo-harness sync-skills`: **`PASS`** (`projected=26, changed=0, removed=0`).
  - `uv run --python 3.12 odoo-harness doctor`: **all toolchain checks `[OK]`** (`python 3.12.12`, `ruff`, `pylint`, `oca-*`, `pre-commit`, `odl`, `git`, `rg`, `prettier`, `eslint`, `odoo 19.0 core index`, `01_base/enterprise`, `skills`, `antigravity hooks`, `ste80-humanizer`, compose configs); only `project state` fails with the expected `80` Phase 1 `STATE-FEAT-002` violations.
  - `uv run --python 3.12 odoo-harness check-memory`: **`PASS`**.
  - `uv run --python 3.12 odoo-harness check-state`: **`80` violations, 100% `STATE-FEAT-002`** (`0` non-`STATE-FEAT-002` errors).
- **Addon footprint (82 on disk = 80 tracked + 2 gitignored local-only):**
  - `02_modules/apps/`: `35` tracked directories (`base_account_budget` and `base_accounting_kit` are already ignored by `gm_community/harness/config.yaml` `odoo.third_party_addons`, leaving `33` flagged by `STATE-FEAT-002`).
  - `02_modules/custom/`: `45` tracked directories + `2` gitignored local-only directories (`gm_l10n_vn_seed`, `gm_trade_demo_setup`), all `47` flagged by `STATE-FEAT-002` locally (`33 + 47 = 80`).
- **Fleet preview & prior live receipt:**
  - `uv run odoo-harness slp-fleet preview` now reports `branch: "chore/install-odoo-harness"`, `action: "blocked"`, `conflicts: ["dirty_worktree"]` (uncommitted Phase 0 changes), `plan_sha256: bf61bfcac0b55fc115ca4f1843fe5fb7337aa93e49822b3de6485ecace92884b`.
  - First live run `S3-FLEET-LIVE-20261221` failed worktree checkout at `51.22s` (`worktree_creation_failed`, exit `128`, Windows `Filename too long`) and cleaned up.
  - Retry `S3-FLEET-LIVE-20261221-R2` completed in `501.40s` (`cli_exit: 0`, `status: FAIL`, `0` orphan worktrees) at [report.json](../../../.harness/runs/s3-fleet/S3-FLEET-LIVE-20261221-R2/report.json), recording real failures in `doctor`, `check-state`, `guard-freeze`, and brownfield `lint` gates.

## Non-Negotiable Guardrails

1. Do **not** bulk-register all ~`78` to `80` legacy addons into `features.json` without human-reviewed status classification.
2. Do **not** weaken `check-state`, `guard-freeze`, `doctor`, `verify-changed`, or `lint` gates to force a green consumer receipt.
3. Do **not** perform a bulk rewrite of untouched legacy addons during onboarding.
4. Keep `node_modules/`, `uv.lock`, and unapproved generated files out of `main` until explicitly reviewed.
5. Human-only actions remain strictly human-executed: `slp-fleet sync --apply`, branch merges, `odoo-harness approve`, and `git commit` / `git push`.

## Phase 0: Branch Hygiene & Harness `v51` Sync (Executed, Awaiting Human Commit)

- **Objective:** Clear the `dirty_worktree` conflict and upgrade `chore/install-odoo-harness` from `v33`/`v34` to sealed `v51`.
- **Actions completed (on `chore/install-odoo-harness`, uncommitted):**
  1. Switched to `chore/install-odoo-harness` (`5174f5938`, which already ignores `node_modules/` and `uv.lock`; `main` untouched).
  2. Narrowed `.gitignore` from `.agents/` to `.agents/skills/` so runtime-projected skills stay ignored while `.agents/hooks.json` can be tracked cleanly.
  3. Confirmed Python `3.12.12` (`uv sync --python 3.12`), `sync-skills` (`projected=26`), `eslint`/`prettier`, and `check-memory` `PASS`.
  4. Enabled `core.longpaths true` in `gm_community`'s local Git config.
  5. Ran `uv run odoo-harness update C:\Users\caoqu\home\workspace\gm_community` (`added=6, updated=13, unchanged=149, conflicts=148`: `144` pure CRLF-vs-LF + `4` real `pre_tool_guard/` updates).
- **Pending human actions to close Phase 0:**
  1. Apply the 4 real `pre_tool_guard/` incoming files from `.harness-core/incoming/` (`__init__.py`, `attr_dispatch.py`, `path_scope.py`, `run_command_parser.py`), remove `.harness-core/incoming/` (after verifying the other `144` are CRLF-only), review `git diff`, and commit on `chore/install-odoo-harness`.

## Phase 1: Human-Reviewed Addon Inventory (Verified Breakdown)

- **Objective:** Build an accurate `docs/06_project/features.json` inventory for `gm_community` without auto-fabricating pass states.
- **Verified disk vs `check-state` breakdown (`82` on disk, `80` `STATE-FEAT-002`):**
  - `2` already ignored in `gm_community/harness/config.yaml` (`odoo.third_party_addons`): `base_account_budget`, `base_accounting_kit`.
  - `33` remaining tracked `02_modules/apps/` addons (OCA / third-party community modules).
  - `45` tracked `02_modules/custom/` addons (`gm_*` product/customization modules).
  - `2` gitignored local-only `02_modules/custom/` addons (`gm_l10n_vn_seed`, `gm_trade_demo_setup`).
- **`STATE-FEAT-002` vs `STATE-FEAT-004` clean-worktree catch:** Because `discover_addon_dirs` scans disk while gitignored folders vanish in clean worktrees and CI, registering `gm_l10n_vn_seed` / `gm_trade_demo_setup` as `status: "in_progress"` would fail `STATE-FEAT-004` on CI/worktrees. Choose either **(1)** `status: "planned"` in `features.json`, or **(2)** list them in `gm_community`'s `harness/config.yaml` `odoo.third_party_addons`.
- **Actions:**
  1. Have a human owner approve classification for the `33` `apps` + `45` `custom` tracked addons (recommended baseline: `status: "in_progress"`, `stage1_passed: false`, `stage2_passed: false`) plus Option (1) or (2) for the `2` gitignored local-only addons.
  2. Write reviewed entries to `gm_community`'s `docs/06_project/features.json` on `chore/install-odoo-harness`.
  3. Verify `uv run --python 3.12 odoo-harness check-state` and `check-memory` exit `0` with zero gate relaxations.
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
| Close Phase 0 | Apply 4 `pre_tool_guard/` incoming files, drop CRLF-only `.harness-core/incoming/`, and commit on `chore/install-odoo-harness` |
| Start/Close Phase 1 | Approve classification for `33` `apps` + `45` `custom` tracked addons and Option (1)/(2) for `gm_l10n_vn_seed` & `gm_trade_demo_setup` |
| Merge to `main` | Review Phase 0/1 diff and merge `chore/install-odoo-harness` into `gm_community` `main` |
