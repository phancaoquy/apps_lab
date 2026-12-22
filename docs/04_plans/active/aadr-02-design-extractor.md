# Execution Plan & Spec: AADR-02 Two-Layer Design Extractor

- **Module / Target**: `harness/plugins/odoo-stack/scripts/design_extractor.py` + `harness/plugins/odoo-stack/schemas/design_contract.v1.json` (`design_base.json` cache format internal to `design_extractor.py`; `AADR-02`, prototype `scripts/prototypes/extract_design.py` retired upon `T-002` completion; promoted to [`harness/plugins/odoo-stack/scripts/design_extractor.py`](../../../harness/plugins/odoo-stack/scripts/design_extractor.py))
- **Risk Tier**: `T1` (read-only over `01_base/`, emits deterministic JSON artifacts in `<git-common-dir>/.harness/cache/` and `docs/02_specs/<unit>/`)
- **Authoritative Spec / ADR**: [`docs/01_requirements/agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md) (§3.3 Policy #2, Table 5 `AADR-02`), [`ADR-0004`](../../03_adr/ADR-0004-aadr-02-tiered-ui-design-gate.md)

> Placed under `docs/04_plans/active/` because this specifies a Harness plugin component (not an Odoo addon under `docs/02_specs/`).

## Outcome

1. Extract **once per Odoo series + edition** (`owl_scss`) from `01_base/{community,enterprise}/addons/web/static/src/` into a deterministic Kernel-internal host-side Base Cache **`<git-common-dir>/.harness/cache/odoo_<series>_<edition>_design_base.json`** (keeping `harness/` 100% immutable post-`M2` and Core `agent_forbidden_writes` on `.harness/**` intact with zero Worker `RawRead` carve-out — `owl_scss` Workers read `docs/02_specs/<unit>/design_contract.json`).
2. Automatically generate **on first trigger** the unit UI contract **`docs/02_specs/<unit>/design_contract.json`** (`design_contract.v1.json`, single-variant **`ui_tier == "owl_scss"` only**, projecting `$o-*` tokens + OpenDesign overrides; zero duplicate `design_brief.json` file). Both **`ui_tier == "xml_only"`** and **`"none"`** **skip `AADR-02`** (`AADR-02` returns `SKIP`, zero `design_base.json` gate or `design_contract.json` written, `--opendesign` rejected if `ui_tier != "owl_scss"`, `design_contract_sha256: null`; `xml_only` views are validated directly via pure static AST `XML-LAYOUT-001..010` in `PostToolUse`/`VerifyFast` with `004`/`006` `WARN` and primary non-inherited scoping). Optional `HITL-2:arch_design` OpenDesign sign-offs record `approved_by` and sign detached `docs/02_specs/<unit>/design_contract.json.sig` via Human-only `uv run odoo-harness approve design <unit> [--tid <tid>] --by <user>` (resolving active task worktree via `SQLITE_SCOPE_LOCKS`, namespace `odoo-harness-design` verified via `.github/allowed_signers`, verifiable both locally and in GitHub CI without adding timestamps to `design_contract.json`, mutating `approval_lock.json`, or dirtying `docs/06_project/approvals.jsonl`).
3. Repeated runs over identical sources produce byte-identical output (`sha256` unchanged, without clobbering existing files when `source_sha256` matches).

## Scope & Non-Goals

- **In scope**: static parsing of SCSS (`pre_variables.scss`, `primary_variables.scss`, `secondary_variables.scss`), reading `form_group.js` (`maxCols`), computing `source_sha256`, resolving SCSS `$o-*` alias chains (`$o-brand-primary` → `#71639e` in CE or `#714B67` in EE), and emitting canonical JSON for Base Cache & Module Contracts.
- **Non-goals**: running a full Dart Sass/LibSass compiler or evaluating complex CSS functions (`darken()`, `mix()`, `o-to-rem()`) — such expressions retain their raw value with `resolved: null` rather than guessing.

---

## 1. Two-Layer Architecture (Avoid Redundant Extraction While Guaranteeing First-Touch Coverage)

```text
01_base/{community,enterprise}/addons/web/static/src/
  ├── scss/pre_variables.scss, primary_variables.scss, secondary_variables.scss
  └── views/form/form_group/form_group.js
        │
        ▼ (Layer 1: extracted once when missing or source_sha256 changed)
<git-common-dir>/.harness/cache/odoo_<series>_<edition>_design_base.json  (when ui_tier == "owl_scss")
        │
        └──[ui_tier == "owl_scss"]──▶ docs/02_specs/<unit>/design_contract.json (+ .sig if --opendesign)
  (Note: ui_tier ∈ {"xml_only", "none"} skips AADR-02 directly; xml_only enforces AST XML-LAYOUT-001..010 cleanly.)
```

### First-Trigger Rules (Lazy Auto-Init, `owl_scss` Only)
1. **When Human/Trusted-Kernel `scaffold` or `extract-design` runs for `<unit>` (`ui_tier == "owl_scss"`):** *(When `scaffold` runs under `ODOO_HARNESS_AGENT=1`, it skips auto-mutating `.harness/cache/` and `docs/02_specs/<unit>/design_contract.json`, leaving initialization strictly to a Human operator or Trusted Kernel `AADR02_DESIGN_GATE`.)*
   - Resolve `<git-common-dir>/.harness/cache/odoo_<series>_<edition>_design_base.json` as a **gitignored runtime host-side cache** relative to primary repo root via `git rev-parse --git-common-dir` (never inside `harness/`, never committed onto worktree branches or `main`). If missing or if `source_sha256` differs from current `01_base/` digest → regenerate Base Cache (strictly Kernel-internal; `owl_scss` Workers read `docs/02_specs/<unit>/design_contract.json`).
   - Check `docs/02_specs/<unit>/design_contract.json` (unit-scoped across tasks so `lifecycle_mode: "update"` preserves existing baselines; task binding via `proof_state.v1.json`). If missing → generate from Base Cache. If `existing.base_source_sha256 != base_cache.source_sha256`: when **`existing.opendesign_sha256 == null`** (and `--force` omitted or set), regenerate cleanly from Base Cache; when **`existing.opendesign_sha256 != null`**, **REFUSE silent regeneration** (never wipe signed OpenDesign overrides) and emit **`PAUSED_HITL` (`exit 10`)** requiring human OpenDesign re-merge & `extract-design --unit <unit> [--tid <tid>] --opendesign ... --force` + `approve design <unit> [--tid <tid>] --by <user>`. When `ui_tier ∈ {"xml_only", "none"}`, `AADR-02` returns `SKIP` (`--opendesign` rejected with `exit 1`).
2. **During interactive non-FSM developer workflows, when `PreToolUse` (`pre_tool_guard/`) denies writing `.scss`/`.js` under `ui_tier == "owl_scss"` due to missing `design_contract.json`:**
   - Report the missing `design_contract.json` and the `extract-design` command required to initialize it (for `xml_only`, pure static XML AST `XML-LAYOUT-001..010` applies with zero `design_base.json` gate; in autonomous FSM runs, Trusted Kernel runs `AADR02_DESIGN_GATE` prior to `AADR03_DEP_GATE` & `B`, and `extract-design` is blocked for `ODOO_HARNESS_AGENT=1` via default-deny `allowed_commands`).

---

## 2. Proposed CLI Contract (`odoo-stack` `cli_commands[]` mounted dynamically on `harness/core/cli.py`)

| Command | Behavior |
| --- | --- |
| `odoo-harness extract-design [--base-only]` | Verify/generate Base Cache `<git-common-dir>/.harness/cache/odoo_<series>_<edition>_design_base.json`. |
| `odoo-harness extract-design --unit <unit> [--tid <tid>] [--opendesign PATH] [--force] [--dry-run] [--json]` | Ensure Base Cache is fresh; resolves `<worktree>/docs/02_specs/<unit>/design_contract.json` via `--tid <tid>` or `SQLITE_SCOPE_LOCKS` (`unit:<unit>` -> `tasks.worktree_path`, mirroring `approve design` / `approve spec` / `decisions_store.py`; primary checkout fallback only when unlocked). If `ui_tier == "owl_scss"`, emit `design_contract.json` for `<unit>` (reject `--opendesign` if `ui_tier != "owl_scss"`). With `--dry-run`, print JSON to stdout without writing to disk. With `--force`, whenever `design_contract.json` is regenerated with `approved_by: null`, unlink any stale `docs/02_specs/<unit>/design_contract.json.sig` in the resolved worktree (`AC-06` exits `10` `PAUSED_HITL` rather than `1`). |
| `odoo-harness approve design <unit> [--tid <tid>] --by <github_user>` | **Human Only (`HITL-2:arch_design`, registered via `odoo-stack/plugin.json` `approve_targets[]` `"design"`):** Resolves `<worktree>/docs/02_specs/<unit>/design_contract.json` via `--tid <tid>` or `SQLITE_SCOPE_LOCKS` (`unit:<unit>` -> `tasks.worktree_path`, mirroring `decisions_store.py`; primary checkout fallback when unlocked), records `approved_by`, and signs detached `design_contract.json.sig` (namespace `odoo-harness-design` verified against `.github/allowed_signers` for `-I <approved_by>`; `validate-contract --stage AADR-02` delegates `AC-06` checks cleanly to `odoo-stack` via `"DesignValidate"` hook). |

---

## 3. JSON Data Contracts (Canonical, `sort_keys=True`, LF, No Timestamps)

### 3.1 `odoo_<series>_<edition>_design_base.json` (`schema_version: 1`)
- `schema_version`: `1`
- `odoo_version`: `"19.0"` (from `detect-version` / `release.py`)
- `edition`: `"community" | "enterprise"`
- `source_sha256`: SHA-256 over ordered `(posix_relpath, LF-normalized bytes)` of all `01_base/` inputs read.
- `layout_defaults`:
  - `form_outer_group_max_cols`: `2` (parsed from `form_group.js` `maxCols: 2`)
  - `form_sheet_min_width`: `"990px"` (from `$o-form-sheet-min-width`)
  - `spacer`: `"16px"` (from `$o-spacer`)
  - `statusbar_height`: `"33px"` (from `$o-statusbar-height`)
- `scss_tokens`: map `var_name -> {raw, resolved, category, source}` (`colors`, `typography`, `spacing`, `radius`, `layout`, `other`).

### 3.2 `docs/02_specs/<unit>/design_contract.json` (`design_contract.v1.json`, `ui_tier == "owl_scss"` Only)

- `schema_version`: `1`
- `target_unit`: (emitted strictly when `ui_tier == "owl_scss"` — omitting any redundant constant `ui_tier` property from `design_contract.v1.json`; `xml_only` and `none` skip `AADR-02` directly, with `xml_only` enforcing pure static AST `XML-LAYOUT-001..010` on `<record model="ir.ui.view">` / `<template>` across `<target_unit_path>/**/*.xml` with `004/006` `WARN` caps)
- `odoo_version`, `edition`, `base_source_sha256`, `opendesign_sha256` (`null` if unused), `approved_by` (schema always allows `string | null` regardless of `opendesign_sha256` so pre-approval `extract-design --opendesign ...` validates cleanly; `validate-contract --stage AADR-02` handles the missing vs invalid `.sig` gate per `AC-06` using namespace `odoo-harness-design`)
- `tokens`: categorized projection (`brand`, `semantic`, `neutral`, `typography`, `spacing`, `radius`, `layout`) inherited from `scss_tokens` and optionally merged with OpenDesign overrides (without conflicting with semantic core invariants; policy rule lists live in harness code/docs rather than duplicated inside unit contracts).

---

## 4. Acceptance Criteria

- [ ] **AC-01**: Given unchanged `01_base/community/`, when running the extractor twice consecutively, then byte outputs and `source_sha256` match 100%.
- [ ] **AC-02**: Given `primary_variables.scss` with alias chain `$o-brand-primary -> $o-community-color -> #71639e`, when running with `edition=community`, then `owl_scss` `design_contract.json` resolves `$o-brand-primary.resolved == "#71639e"`; when `edition=enterprise`, it resolves to Enterprise brand color.
- [ ] **AC-03**: Given `form_group.js` defining `maxCols: 2`, when extracting Base Cache, then `layout_defaults.form_outer_group_max_cols == 2`.
- [ ] **AC-04**: Given a `ui_tier == "xml_only"` module, when running `AADR-02`, then `AADR-02` cleanly returns `SKIP` (`--opendesign` rejected with `exit 1`, zero `design_contract.json` or `design_base.json` gate required) and `XML-LAYOUT-001..010` (`004/006` `WARN`) enforce statically via AST on `**/*.xml`.
- [ ] **AC-05**: Given an existing `owl_scss` `design_contract.json` whose `base_source_sha256` matches Base Cache, when running the extractor without `--force`, then the existing file is preserved untouched; when `base_source_sha256` drifts and `opendesign_sha256 == null` (or `ui_tier` upgrades to `owl_scss`), then the extractor regenerates `design_contract.json`; when `base_source_sha256` drifts while `opendesign_sha256 != null`, then `extract-design --unit <unit> [--tid <tid>]` refuses silent overwrite and emits **`PAUSED_HITL` (`exit 10`)** requiring human OpenDesign re-merge (`extract-design --unit <unit> [--tid <tid>] --opendesign ... --force`, which unlinks stale `design_contract.json.sig` when resetting `approved_by: null`) & `approve design` re-sign.
- [ ] **AC-06**: Given OpenDesign JSON passed via `--opendesign` (`extract-design --unit <unit> [--tid <tid>] --opendesign ... [--force]`, unlinking any stale `.sig` when `--force` resets `approved_by: null` so pre-approval state emits `exit 10` rather than `exit 1`) under `owl_scss` + Human `approve design <unit> [--tid <tid>] --by <user>` (resolving active task worktree via `SQLITE_SCOPE_LOCKS`, setting `approved_by`, and signing detached `design_contract.json.sig` with namespace `odoo-harness-design`), then `opendesign_sha256` is recorded and custom tokens merge cleanly; given `opendesign_sha256 != null` with `approved_by == null` or missing `design_contract.json.sig` (while `.sig` absent), `validate-contract --stage AADR-02` exits **`10` (`PAUSED_HITL`)**, whereas a present `design_contract.json.sig` with `approved_by == null` or an invalid/tampered `.sig` exits **`1`** (`design_contract_invalid`); when `opendesign_sha256 == null`, zero `.sig` is required (`exit 0`).

## Approach (Production Integration Following `AADR-02` Review)

1. Promote logic from `scripts/prototypes/extract_design.py` (retired upon `T-002` completion) into [`harness/plugins/odoo-stack/scripts/design_extractor.py`](../../../harness/plugins/odoo-stack/scripts/design_extractor.py) + JSON Schema `harness/plugins/odoo-stack/schemas/design_contract.v1.json` (keeping `design_base.json` cache format internal to `design_extractor.py`).
2. Wire `extract-design` via `odoo-stack/plugin.json` `cli_commands[]` (`approve design` via `approve_targets[]` `"design"`), `DesignValidate` in `hook_handlers[]`, and `odoo-stack` stage handler (`AADR-02`), auto-invoke on Human/Kernel UI-enabled `scaffold` (no-op for `design_base`/`design_contract` writes when `ODOO_HARNESS_AGENT=1`), and enforce artifact existence in `pre_tool_guard`.
3. Add unit & idempotency tests in `tests_harness/test_design_extractor.py`.

## Validation

- Prototype reference before `T-002` promotion (deleted upon `T-002` completion): `uv run odoo-harness extract-design --unit demo_ui --dry-run` (verify two consecutive runs produce identical hashes over `01_base/community/`).
