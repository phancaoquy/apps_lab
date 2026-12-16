# ADR-0004: AADR-02 Tiered UI Design Gate & Two-Layer Odoo Base Extraction

## Status

Proposed (2026-12-09) — Phase B specification ready at [`docs/04_plans/active/aadr-02-design-extractor.md`](../04_plans/active/aadr-02-design-extractor.md).

## Context

- Treating all Odoo modules with a binary `has_ui` flag either forces heavy SCSS/OpenDesign overhead onto pure XML backend modules or leaves OWL/SCSS styling unverified.
- Hardcoding brand tokens drifts across Odoo Community vs Enterprise editions and versions (`16.0..20.0`), while full Dart Sass compilation is unnecessary for static token verification.

## Decision

1. **3-Tier UI Stratification (`stack_extensions.odoo_stack.ui_tier`):**
   - `owl_scss`: Modules with pure JS ESM OWL components (`static/src/` — `.ts` forbidden) or custom `.scss`/`.css` / Portal templates. Generates single-variant `design_contract.json` (`design_contract.v1.json`) enforcing W3C Design Tokens, WCAG 2.2 AA/AAA, `CLS <= 0.1` (with scroll/pixel metrics as informational `WARN` telemetry), and Odoo 19 native SCSS rules `SCSS-STD-001..005`.
   - `xml_only`: Modules using only standard Odoo XML views. Skips `AADR-02` (`design_base.json`, `design_contract.json`, and `--opendesign`), SCSS extraction, and JS checks (`AADR-02` returns `SKIP`, `design_contract_sha256: null`), validating `**/*.xml` views directly via pure static AST `XML-LAYOUT-001..010` in `PostToolUse`/`VerifyFast` (`001..005, 008` whole-view rules on primary non-inherited non-`TransientModel` views; `006/007` whole-view structure/ordering on primary non-inherited views while fragment bans apply to all views; `004`/`006` caps `WARN` for `HITL-4/5`) and banning `.scss`, `.css`, inline `style=`, OWL JS, and `js_class`.
   - `none`: Backend/data-only modules (and unregistered-handler / non-Odoo projects); skips `AADR-02` directly to `AADR-03`.
2. **Two-Layer Extraction from `01_base/` (`owl_scss` Only):** Layer 1 extracts `<git-common-dir>/.harness/cache/odoo_<series>_<edition>_design_base.json` once per series/edition from `01_base/community/addons/web/static/src/` (`pre_variables.scss`, `primary_variables.scss`, `secondary_variables.scss`, `form_group.js`) AND `01_base/enterprise/addons/web_enterprise/static/src/scss/primary_variables.scss` when `edition == "enterprise"` (never inside mutable `harness/data/`). Layer 2 emits unit-scoped `design_contract.json` (`target_unit` PK, omitting task-specific `approval_lock_sha256` and policy rule lists so `update` tasks preserve baselines cleanly; task-to-design lineage binds in `proof_state.v1.json`) strictly for `owl_scss`. If `base_source_sha256` drifts while `opendesign_sha256 != null`, silent regeneration is forbidden (`PAUSED_HITL`, `exit 10`).
3. **Optional OpenDesign Override Gate (`owl_scss` only):** Custom OpenDesign tokens (`extract-design --unit <unit> [--tid <tid>] --opendesign ...`, resolving active task worktree via `SQLITE_SCOPE_LOCKS` with primary-checkout fallback only when unlocked; `--force` unlinks stale `design_contract.json.sig` whenever resetting `approved_by: null`) merge into `design_contract.json` (`owl_scss`) only with `HITL-2:arch_design` sign-off (`opendesign_sha256` + `approved_by` recorded via Human-only `approve design <unit> [--tid <tid>] --by <user>` dispatched via `odoo-stack` `approve_targets[]` `"design"` resolving active task worktree via `SQLITE_SCOPE_LOCKS`, writing detached `docs/02_specs/<unit>/design_contract.json.sig` under namespace `odoo-harness-design`; `validate-contract --stage AADR-02` delegates `AC-06` validation via `"DesignValidate"` hook).

## Consequences

- `01_base/` remains strictly read-only Ground Truth for both Community and Enterprise themes.
- `PreToolUse` and `PostToolUse` hooks enforce `ui_tier` boundaries immediately during `AADR-04` edits.
- Re-running `extract-design --unit <unit> [--tid <tid>]` on unchanged sources is byte-identical and preserves existing module contracts unless `ui_tier`, `base_source_sha256`, or `--force` changes.
