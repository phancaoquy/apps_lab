# Execution Plan & Spec: AADR-05 Two-Tier Verification Kernel, Hoot JS & Proof-State

- **Module / Target**: `harness/core/verify/{runner,fast_tier,full_tier,golden_runner}.py` + `harness/plugins/dev-pipeline/scripts/{precheck,verify_evidence}.py` + `harness/core/schemas/proof_state.v1.json` (process branch `AADR-05`)
- **Risk Tier**: `T2` (sole verification kernel deciding `PROVED` vs. `FAIL`)
- **Authoritative Spec / ADR**: [`docs/01_requirements/agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md), [`ADR-0007`](../../03_adr/ADR-0007-aadr-05-verification-kernel-proof-state.md)
- **Handoff Gate**: 0 Open Questions; Phase C begins once Human approves `ADR-0007` (`Accepted`) and this spec.

## Outcome

1. Split verification into two short-circuiting tiers (`VerifyFast` / `VerifyFull` / `VerifyEvidence` dispatched directly by Core `harness/core/verify/` in `(priority, plugin_id)` order per `PLUG-002`; Worker `verify <unit> --scoped` under `ODOO_HARNESS_AGENT=1` runs read-only Fast Tier only with zero Full Tier writes):
   - **Fast Tier (`< 1.5s`):** Static/AST + plugin `VerifyFast` + pure unit/domain pytest.
   - **Full Tier:** Core Hypothesis (`derandomize=True`) + stripped-copy subprocess `golden_runner.py` (comparing redacted expected oracles for both `callable_entrypoint` and `VerifyFull`-executed `stack_entrypoint` via `odoo-bin shell` + `cr.savepoint()`), `VerifyFull` (Template DB `odoo-bin --test-enable`, `bugfix` `repro_test_nodes`, `@odoo/hoot` JS, `DOCS-006` migration upgrade) -> `VerifyEvidence` (`PLUG-004` `precheck()` inside `dev-pipeline/scripts/verify_evidence.py` reading stack-neutral `context["ui_probe_target"]`) -> 2x Idempotency. Optional `odoo-i18n` hooks run only when `odoo-i18n` (`T-017`) is enabled.
2. Emit `.harness/runs/<tid>/proof_state.json` validated via `oneOf[ProvedPayload, FailDeltaPayload]`: on `FAIL`, compressed `< 250` tokens (`<= 900` chars) with nullable `commit_sha` (`null` on Fast Tier before commit `W`, `W` on Full Tier), `failed_tier`, and single `active_goal` (redacting raw expected golden and `tests/ac/` oracle values); on `PROVED`, full quantitative metrics bound to `commit_sha` (`W`), `approval_lock_sha256`, `dep_manifest_sha256`, `static_gate_sha256`, `precheck_passed`, `evidence_dir`, `screenshots` + `media_sha256` (eliminating separate `playwright_evidence.v1.json` duplication), `passed_test_nodes[]`, `stack_unit` (stack-neutral), `executed_golden_ac_ids[]`, `idempotency.runs_executed: 2`, nullable `ui_ux_metrics`, and namespaced `stack_extensions` (validated via `"VerifyValidate"` plugin hooks).
3. Reject positional selectors (`UI-SEL-001`: ban `nth-child`, `nth-of-type`, and positional XPath `[n]`).

## Scope & Non-Goals

- **In scope**: `harness/core/schemas/proof_state.v1.json`, stack-agnostic Fast/Full tier short-circuit in `harness/core/verify/{runner,fast_tier,full_tier,golden_runner}.py` dispatching plugin `VerifyFast`/`VerifyFull`/`VerifyEvidence` hooks directly (`odoo-stack` owns Odoo `odoo-bin`/Hoot/`stack_entrypoint`/`DOCS-006` migration execution; `odoo-i18n` hooks execute ONLY when `odoo-i18n` is enabled), `UI-SEL-001` static check + `precheck.py` + CSS/WCAG verification via Core-dispatched `dev-pipeline/scripts/verify_evidence.py`, and tiered UI probes retiring ad-hoc raw Chrome CDP scripts.
- **Non-goals**: Modifying existing Golden diff logic (reuse `compare_golden_data`) or failing 2x idempotency on host-dependent timing/pixel jitter (`p95_scroll_frame_ms` / `pixel_diff_pct` are `WARN` telemetry).

---

## 1. Data Contract `.harness/runs/<tid>/proof_state.json` (`proof_state.v1.json`, `oneOf[ProvedPayload, FailDeltaPayload]`)

### 1.1 `ProvedPayload` (`status == "PROVED"`)
```json
{
  "schema_version": 1,
  "task_id": "T-101",
  "commit_sha": "abc1234",
  "approval_lock_sha256": "sha256:...",
  "dep_manifest_sha256": "sha256:...",
  "static_gate_sha256": "sha256:...",
  "precheck_passed": true,
  "evidence_dir": ".harness/evidence/T-101",
  "media_sha256": "sha256:...",
  "status": "PROVED",
  "idempotency": {
    "runs_executed": 2,
    "run_diff_empty": true,
    "orphaned_dbs": 0
  },
  "quantitative_proof": {
    "unit_ac": {"passed": 10, "failed": 0, "skipped": 0, "errors": 0},
    "stack_unit": null,
    "passed_test_nodes": ["tests/test_pricing.py::TestPricing::test_ac01_discount"],
    "property_invariants": {"examples_tested": 100, "executed_property_ac_ids": [], "counterexamples": 0},
    "golden_fixtures": {"datasets_checked": 2, "executed_golden_ac_ids": ["AC-02", "AC-03"], "cell_mismatches": 0},
    "ui_ux_metrics": {
      "probe_profile": "smoke",
      "console_errors": 0,
      "rpc_tracebacks": 0,
      "zero_horizontal_overflow": true,
      "wcag_violations_serious_critical": null,
      "token_mismatches": null,
      "measured_cls": null,
      "telemetry_warn_only": {
        "p95_scroll_frame_ms": null,
        "pixel_diff_pct": null
      },
      "screenshots": [".harness/evidence/T-101/AC-01.png"]
    }
  },
  "stack_extensions": {
    "odoo_stack": {
      "ui_tier": "xml_only",
      "design_contract_sha256": null,
      "migrations_checked": true  // boolean | null (null when initial_uninstalled runs clean -i rather than -u)
    }
  }
}
```
- **Nullable Stack-Neutral Fields (`PLUG-002`):** `dep_manifest_sha256` (`null` if `AADR-03` unregistered), `precheck_passed` (`boolean | null`), `evidence_dir` (`string | null`), `media_sha256` (`string | null`, composite digest of `.harness/evidence/<TID>/<AC>.{png,webm}`), and `quantitative_proof.ui_ux_metrics` (`object | null`) remain strictly `null` when `ac_contract.ui_probe.mode == "backend_only"` OR `!has_hook("VerifyEvidence")` (`precheck_passed == true` required otherwise). `quantitative_proof.stack_unit` (`{passed, failed, skipped, errors} | null`) stays `null` strictly when zero `stack_unit` ACs exist and no `"VerifyFull"` hook populates it (independent of `ui_probe.mode` / `VerifyEvidence`).
- **Canonical `passed_test_nodes[]` (`QA12-04`):** Both `full_tier.py` and plugin `VerifyFull` hooks normalize every executed Python/JS node ID to **unit-directory-relative `<unit_rel_posix_path>`** (`tests/test_pricing.py::TestPricing::test_ac01_discount`, `tests/test_x.py::test_fn`, or `static/tests/x.test.js::Suite::Test`), stripping any leading `<target_unit_path>/` prefix emitted by runners so `ac.test_node`, `tasks.repro_test_nodes`, and `passed_test_nodes[]` match identically.
- **Stack Extensions & Idempotency:** Inside `stack_extensions.odoo_stack`, `design_contract_sha256` is non-null strictly when `ui_tier == "owl_scss"` (`design_contract.json` already pins `base_source_sha256`), `migrations_checked` is `boolean | null` (`null` on clean `-i`), and `@odoo/hoot` JS counts live solely in `quantitative_proof.stack_unit` (`odoo-stack` `VerifyValidate` checks `stack_unit != null` when `static/tests/*.test.js` or `stack_unit` ACs exist, AND when `ui_probe.mode != "backend_only" && has_hook("VerifyEvidence")` checks `(ui_tier == "owl_scss" -> probe_profile == "full_design") && (ui_tier == "xml_only" -> probe_profile == "smoke")`, failing `exit 1` otherwise). `stack_extensions.odoo_i18n` (`{"i18n_report_sha256": "sha256:..."}`) appears ONLY when enabled. `run_diff_empty` pins Hypothesis `derandomize=True` (`--hypothesis-seed=0`) and compares normalized `ProvedPayload` objects excluding volatile timestamps, ephemeral DB/session IDs, `telemetry_warn_only`, and raw `media_sha256` digests (asserting identical `screenshots[]` paths & `ERROR` counts).
- **Cross-Contract Non-Zero `PROVED` Checks (`validate-contract --stage AADR-05`):** Core validates strictly stack-neutral invariants:
  - `unit_ac.failed == 0 && unit_ac.skipped == 0 && unit_ac.errors == 0`, and every `ac.type == "unit"` `ac.test_node` appears in `passed_test_nodes[]`; unconditionally `property_invariants.counterexamples == 0`, `(stack_unit == null || (stack_unit.failed == 0 && stack_unit.skipped == 0 && stack_unit.errors == 0))`, and `idempotency.{runs_executed == 2, run_diff_empty == true, orphaned_dbs == 0}`.
  - `count(ac.type == "property_invariant") > 0` -> every `property_invariant` `ac_id` in `executed_property_ac_ids[]`, `examples_tested >= 10 * count`, and matching `ac.test_node` in `passed_test_nodes[]`.
  - `ac.type == "golden_fixture"` -> every `ac_id` in `executed_golden_ac_ids[]`, `datasets_checked >= count`, and `cell_mismatches == 0`; `work_kind == "bugfix"` -> `tasks.repro_test_nodes <= passed_test_nodes[]`; `count(ac.type == "stack_unit") > 0` -> `stack_unit != null && stack_unit.passed >= count` and every `ac.test_node` in `passed_test_nodes[]`.
  - `(ui_probe.mode == "backend_only" || !has_hook("VerifyEvidence")) -> ui_ux_metrics == null`; when `ui_probe.mode != "backend_only" && has_hook("VerifyEvidence") -> ui_ux_metrics.probe_profile` ∈ `{"full_design", "smoke"}` (`wcag_violations_serious_critical`, `token_mismatches`, `measured_cls` strictly `null` under `"smoke"`, non-null numeric/integer under `"full_design"`), and assert `precheck_passed == true && ui_ux_metrics != null && ui_ux_metrics.console_errors == 0 && ui_ux_metrics.rpc_tracebacks == 0 && ui_ux_metrics.zero_horizontal_overflow == true`, `(ui_ux_metrics.probe_profile == "smoke" && ui_ux_metrics.wcag_violations_serious_critical == null && ui_ux_metrics.token_mismatches == null && ui_ux_metrics.measured_cls == null) || (ui_ux_metrics.probe_profile == "full_design" && ui_ux_metrics.wcag_violations_serious_critical == 0 && ui_ux_metrics.token_mismatches == 0 && ui_ux_metrics.measured_cls != null && 0.0 <= ui_ux_metrics.measured_cls <= 0.1)`, and every `ui_quantitative` AC has matching `.png` (+ `.webm` on `full_flow`) in `screenshots[]`.
  - Dispatches registered **`"VerifyValidate"`** plugin hooks (`odoo-stack` owns `stack_extensions.odoo_stack.*`, `stack_unit != null` for JS suites, and `ui_tier` vs `probe_profile` parity [`owl_scss -> full_design`, `xml_only -> smoke`] when `ui_probe.mode != "backend_only" && has_hook("VerifyEvidence")`, zero `PLUG-002` Core coupling).

### 1.2 `FailDeltaPayload` (`status == "FAIL"`, `<= 900` chars / `< 250` tokens)
```json
{
  "schema_version": 1,
  "task_id": "T-101",
  "commit_sha": null,
  "failed_tier": "fast",
  "status": "FAIL",
  "active_goal": {
    "rule_id": "DOCS-004",
    "location": "02_modules/custom/x_mod/readme/newsfragments",
    "message": "Source changed since release 19.0.1.0.0 without a newsfragment.",
    "hint": "Add readme/newsfragments/T-101.feature.md."
  }
}
```
> **Note:** `FailDeltaPayload.commit_sha` is typed `string | null` — strictly `null` on `failed_tier: "fast"` (prior to commit `W`) and matching `W` on `failed_tier: "full"`.

## 2. Tiered Verification & `@odoo/hoot` + Playwright Policy

| Component | `owl_scss` | `xml_only` | `none` |
| --- | --- | --- | --- |
| **Fast Tier (Core AST + pytest + `VerifyFast` hooks)** | Core Static/py_compile + pure unit pytest + `odoo-stack` `VerifyFast` (`SCSS-STD-*`, `XML-LAYOUT-*` [`004/006` `WARN`], AST `DOCS-001/003/004/005` [skipping `DOCS-004/005` when `context["state"] == "AADR04_DEBUG_GATE"`]) (+ optional `odoo-i18n` `I18N-001` if enabled) | Static + `XML-LAYOUT-*` (`004/006` `WARN`) + AST `DOCS-001/003/004/005` (skipping `DOCS-004/005` in `AADR04_DEBUG_GATE`) + unit pytest | Static + AST `DOCS-001/003/004/005` (skipping `DOCS-004/005` in `AADR04_DEBUG_GATE`) + unit pytest |
| **Full Tier — Backend (after `EndOfTask` + Commit `W`)** | Core Hypothesis (`derandomize=True`) + stripped-copy subprocess `golden_runner.py` (reused by `odoo-stack` `stack_entrypoint` via `odoo-bin shell` + `cr.savepoint()`, `tests/{golden,ac}/` removed) + AST-partitioned Worker/blackbox test suites via enabled `stack_test_import_prefixes[]` (`["odoo"]`): Core stages zero-match `tests/test_*.py` + redacted `tests/ac/test_*.py`, while `odoo-stack` `verify_pkg/` runs Pass 1 AST-filtered `tests/__init__.py` (`odoo`-only Worker suites, stripped `golden/`+`ac/`) and Pass 2 ephemeral `tests/__init__.py` (`odoo` `tests/ac/test_*.py`), verifying 100% of `tests/ac` methods ran and normalizing `passed_test_nodes[]`. Execution follows Core `full_tier.py`'s `try: VerifyFull (priority-ordered, sharing ephemeral DB via verify_full_artifacts) -> VerifyEvidence finally: VerifyTeardown -> VerifyValidate -> post-VerifyFull TOCTOU re-check (TAMPER_ABORT exit 30) -> orphaned_dbs == 0` protocol per [`aadr-09 §2.1`](aadr-09-micro-kernel-plugins.md#21-declarative-pluginjson-manifest-v1-aadr-09--t-000) + 2x Idempotency (`PLUG-002`: Core executes zero Odoo imports). | Same as `owl_scss` | Same as `owl_scss` |
| **Full Tier — Hoot JS** | `odoo-stack` `VerifyFull` hook runs `odoo-bin --test-tags /<mod> --test-enable` via `@odoo/hoot` headless runner (populates stack-neutral `quantitative_proof.stack_unit` directly AND emits stack-neutral `artifacts["ui_probe_target"]` `{base_url, target_url, auth_state_path, rpc_error_selectors[], expected_css_tokens{}, probe_profile}` (`probe_profile: "full_design" | "smoke"`, defaulting to `"smoke"` when omitted or on Branch A fallback and set to `"full_design"` by `odoo-stack` strictly when `ui_tier == "owl_scss"`) + opaque `artifacts["teardown_handle"]` forwarded by `full_tier.py`; required whenever `ac_contract` declares `type == "stack_unit"` or `static/tests/*.test.js` exists) | Skipped (`0/0`) (`VerifyFull` still emits `ui_probe_target` [`probe_profile: "smoke"`] + `teardown_handle` for `xml_only` HTTP/route probe) | Skipped (`0/0`) (`ui_probe_target: null`) |
| **Full Tier — Playwright Probe** | Core dispatches `VerifyEvidence` (`dev-pipeline/scripts/verify_evidence.py`, which invokes `PLUG-004` `precheck()` first) reading stack-neutral `ac_contract.ui_probe.mode` + `context["ui_probe_target"]` (with HTTP `entry_target` fallback on Branch A defaulting `probe_profile` to `"smoke"`): when `probe_profile == "full_design"`, `ERROR` on `0` console/`rpc_error_selectors`, `axe-core` (`0` serious/critical), computed CSS vs `expected_css_tokens`, `CLS <= 0.1`, PNG/WebM at `.harness/evidence/<TID>/`; `p95_scroll_frame_ms <= 16.6` & `pixel_diff_pct <= 1%` emitted as **`WARN` telemetry** | `XML-LAYOUT-001..010` (`004/006` `WARN`), `probe_profile == "smoke"` Playwright checks (`0` console/`rpc_error_selectors`, `zero_horizontal_overflow`, `wcag_violations_serious_critical: null`, `token_mismatches: null`, `measured_cls: null`, per-AC PNGs [+.webm when `ui_probe.mode == "full_flow"`] at `.harness/evidence/<TID>/`, skipping WCAG/CLS/CSS/scroll/pixel) | Skip UI Probe (`verify_evidence.py` skips `precheck()` and sets `precheck_passed: null`, `evidence_dir: null`, `media_sha256: null`) |

- **`UI-SEL-001` (Semantic Selectors Only):** Feature maps and UI scenarios are rejected if they contain `:nth-child`, `:nth-of-type`, or positional XPath `[1]`, `[2]`; require `[name="..."]` or `.o_*` semantic classes.

## 3. Acceptance Criteria

- [ ] **AC-01**: Given a `domain/` pytest failure, when running Fast Tier `verify --scoped --fail-fast`, then execution aborts with **0** Docker, DB, `oca-gen-addon-readme`, or `msgmerge` subprocess invocations (targeting `< 1.5s` benchmark) and emits `proof_state.json` (`failed_tier == "fast"`, `<= 900` chars).
- [ ] **AC-02**: Given Fast Tier passes on `xml_only` addon, when Full Tier runs twice consecutively, then normalized `ProvedPayload` diff (excluding volatile timestamps, ephemeral DB/session IDs, `telemetry_warn_only`, and raw `media_sha256` digests while asserting identical `screenshots[]` paths & `ERROR` counts) sets `run_diff_empty == true` and `orphaned_dbs == 0` (even under varying host CPU load, since scroll/pixel telemetry is `WARN` only).
- [ ] **AC-03**: Given `ui_tier == "owl_scss"` addon with `static/tests/*.test.js`, when Full Tier runs, then `odoo-stack` invokes the configured absolute `plugins.odoo_stack.hoot.executable` with JSON `{schema_version, task_id, target_unit, commit_sha, test_nodes}` and accepts only a bounded JSON response echoing the exact task, unit, checked Git commit, and `passed_nodes` set. `passed`, `failed`, `skipped`, and `errors` must be measured integers, and every locked `stack_unit.test_node` must appear exactly once in `passed_nodes`. Missing provider, unsupported test nodes, identity mismatch, missing node attribution, timeout, or malformed response blocks proof. Live provider acceptance requires a Stage 2 run against a disposable database.
- [ ] **AC-04**: Given `ui_probe.mode == "backend_only"` (or `ui_tier == "none"` / non-Odoo project), when Full Tier runs, then `verify_evidence.py` skips `PLUG-004` `precheck()` (`precheck_passed: null`), Core executes zero Odoo DB/bin calls, and UI Probe is skipped (`evidence_dir: null`, `media_sha256: null`, no screenshots required).
- [ ] **AC-05**: Given feature map selector `div:nth-child(3)` or `//div[2]`, when `UI-SEL-001` runs, then exit `1` rejecting positional selector.
- [ ] **AC-06**: Given golden fixture mismatch in `Full Tier` (`golden_runner.py` against locked blackbox `tests/golden/*.json`) OR human-locked `tests/ac/*.py` assertion failure, then `cell_mismatches > 0` / `unit_ac.failed > 0` and `proof_state.json` emits failure summary (`rule_id: "GOLDEN-MISMATCH"` or `"AC-TEST-FAIL"`, `<ac_id>#<case_id>`, actual summary/keys ONLY — **redacting raw expected golden / `tests/ac/` oracle values** so Worker cannot extract expected outputs).
- [ ] **AC-07**: Given `owl_scss` Playwright probe detects `CLS > 0.1`, `measured_cls == null`, `wcag_violations_serious_critical > 0`, or computed CSS mismatch, then `status == "FAIL"`; `p95_scroll_frame_ms > 16.6` or `pixel_diff_pct > 1%` emits `WARN` telemetry without failing `PROVED`.
- [ ] **AC-08**: Given `proof_state.json` in `PROVED` or `FAIL` state, it validates against `oneOf[ProvedPayload, FailDeltaPayload]` in `proof_state.v1.json` (`additionalProperties: false`) with valid upstream SHA-256 links (incl. `dep_manifest_sha256`). Core `validate-contract --stage AADR-05` + `"VerifyValidate"` hooks enforce every `§1.1` `PROVED` invariant (missing `ac.test_node` / `tests/ac/test_*.py` methods / `repro_test_nodes` / `executed_property_ac_ids` / `executed_golden_ac_ids`, any unit/stack/property failure, invalid `probe_profile` / `ui_tier` mismatch / non-null CLS `<= 0.1` / missing PNG+WebM, failed `2x` idempotency, or `orphaned_dbs > 0` fails `PROVED`), and post-`VerifyFull` TOCTOU tamper re-check (`HEAD == W`, clean tree, `HARNESS_LOCK.sha256`, `projected_skills.sha256`) routes any mutation to `TAMPER_ABORT exit 30`.
- [ ] **AC-09**: *(Implemented in `T-008a` `fsm/`)* Given `consecutive_identical_fail >= 3` (`fsm.consecutive_identical_fail: 3`), then FSM transitions to `CIRCUIT_OPEN` (`exit 20`).
- [ ] **AC-10**: Given `ui_tier == "xml_only"` Playwright probe runs, then it verifies `0` console/`rpc_error_selectors`, `zero_horizontal_overflow == true`, and saves per-AC PNGs to `.harness/evidence/<TID>/<AC>.png` without checking `expected_css_tokens` or requiring `design_base.json`.
- [ ] **AC-11**: Given an AC declaring `golden_fixture` whose `callable_entrypoint` (Core `golden_runner.py`, `T-006`) or `stack_entrypoint` (`odoo-stack` `VerifyFull` in `odoo-bin shell` w/ `cr.savepoint()`, `T-025`) runs inside a stripped-copy subprocess (`tests/golden/` & `tests/ac/` removed from subprocess disk/RAM, expected oracle redacted on fail) and emits output differing from blackbox `fixture_path`, when Full Tier runs, then `TEST-GAMING-003` fails (`exit 1`) and prevents `PROVED`.
- [ ] **AC-12**: Given a `DOCS-006`-required migration (`required_bump == "major"` relative to `deployed_baseline_version`), `odoo-stack` `VerifyFull` resolves baseline, verifies migration scripts & seeded upgrade invariants, and enforces stored-column NULL checks:
  - **Baseline Resolution:** Follow [`aadr-07 §3`](aadr-07-idempotent-deploy-contracts-thin-fsm.md#3-dual-sha-release-commit-bridge--sqlite-fsm-statestore) for `context["deployed_baseline"]`, monotonic `receipt_seq` lookup on `(target_unit, baseline_env)`, `ROLLBACK_FAILED -> exit 2`, and `prior == [] && prior_releases >= 1 -> exit 2`. Strictly inside `VerifyFull` (`AADR-05:AC-12`), `--deployed-baseline none` (on fresh second env) or `initial_uninstalled` (`ROLLED_BACK` with `rollback_target_version == null`) runs clean `-i` install (`migrations_checked: null`) while `DOCS-006` still checks breaking `major` schema diffs against `latest` release snapshot on `main`.
  - **Migration Script Presence & Per-Model Seeded Upgrade (`QA12-10`):** On any `major` schema diff (deleting/retyping model/field, changing `comodel`, or adding/changing stored `required=True` field without default), require `>= 1` non-empty `{pre,post}-migrate.py` under `migrations/<v>/` for `(deployed_baseline_version, new_version]` (and `migrations/<new_version>/` for new breaks vs `latest`). `upgrade_from_last_tag` seeds `>= 1` pre-upgrade record **for EVERY model affected by the `major` schema diff** (not just one aggregate model) via human-locked `tests/ac/pre_upgrade_seed.json` (checked pre-flight at `EndOfTask`, hashed in `approval_lock.json`, zero auto-synthesis, `exit 2` if missing or omitting any newly `required=True` model; waivered `# WAIVER(sql-review): DEC-YYYY-NNN` SQL allowed inside `migrations/<v>/`).
  - **Post-Upgrade Assertions (`QA12-10`):** Assert `pre_upgrade_count[model] >= 1` BEFORE `-u`, bump `"version"` to `<new_version>`, run `-u`, and assert **`post_upgrade_count[model] >= pre_upgrade_count[model] >= 1`** for every affected non-deleted model plus **`0` NULL values** strictly across stored columns (`field.store and field.column_type is not None`) in newly `required=True` fields (failing `proof_state` `migrations_checked: false` otherwise; non-schema `major` bumps pass without requiring `migrations/`).

## 4. Approach (Vertical Slices, Modular `<= 500 SLOC`/File)

| # | Slice | AC |
| --- | --- | --- |
| S1 | `harness/core/schemas/proof_state.v1.json` (`oneOf`, `dep_manifest_sha256`, `media_sha256`, `passed_test_nodes[]`, `executed_property_ac_ids[]`, stack-neutral `quantitative_proof.stack_unit` [zero duplicate `hoot_js`], `unit_ac` skipped/errors, `executed_golden_ac_ids[]`, nullable `commit_sha`/`ui_ux_metrics`, zero `design_base_sha256`) + stack-agnostic Fast/Full tier short-circuit in `harness/core/verify/{runner,fast_tier,full_tier,golden_runner}.py` (Core direct `VerifyFull -> VerifyEvidence [forwarding artifacts.ui_probe_target] -> VerifyTeardown -> VerifyValidate`, post-`VerifyFull` TOCTOU tamper re-check, read-only Worker `verify --scoped`, stripped-copy subprocess `callable_entrypoint` `golden_runner`, AST-partitioned `tests/{test_*,ac/test_*}.py` `pytest` runner excluding enabled plugins' `stack_test_import_prefixes[]` (+ oracle redaction & `unit_ac`/`passed_test_nodes[]` merge when stacked)), 2x idempotency, `repro_test_nodes` enforcement, & strict unconditional cross-contract `PROVED` gate (`T-006`; `AC-09` FSM trip in `T-008a`) | AC-01, AC-02, AC-04, AC-06, AC-08, AC-11 |
| S2 | `UI-SEL-001` + stack-neutral Playwright tiered UI probes (`ac_contract.ui_probe.mode` + `context["ui_probe_target"]`) & `VerifyEvidence` plugin hook (`owl_scss` / `xml_only` / `none`, `WARN` telemetry) in `dev-pipeline/scripts/verify_evidence.py` invoking `precheck.py` (`PLUG-004`) first after `VerifyFull` (`T-025a`) | AC-04, AC-05, AC-07, AC-10 |
| S3 | `odoo-stack` `verify_pkg/` (`__init__.py`, `runner.py`, `migration_check.py`, `golden_orm.py` `<= 500` SLOC/file), `DebugRepro` (`tests/__init__.py` auto-registration), `VerifyFast` (`from . import test_bug_*` retention check), `VerifyFull` (producing stack-neutral `artifacts["ui_probe_target"]`, `@odoo/hoot` populating `stack_unit`, isolated AST-filtered Pass 1 `odoo`-only `tests/__init__.py` `tests/test_*.py` + Pass 2 ephemeral `tests/__init__.py` `tests/ac/test_*.py` via `odoo-bin --test-enable` + redacted oracle (merging `unit_ac` & normalized `passed_test_nodes[]`), `tests/ac/pre_upgrade_seed.json` `post >= pre >= 1` `DOCS-006` migration execution from `(target_unit, baseline_env)` `receipt_seq`-latest prior receipt per `aadr-07 §3` across `deployed_baseline < v <= new_version` + `initial_uninstalled` `-i` handling, ORM `golden_fixture` `stack_entrypoint` w/ `cr.savepoint()`), & `VerifyValidate` hooks (excluding optional `odoo-i18n` `T-017`) (`T-025b`) | AC-03, AC-11, AC-12 |

## 5. Risks & Validation

- **Risk:** Headless browser / Stage 2 Docker DB unavailable in Stage 1 local dev boxes (`stage2.enabled: false`) → autonomous `odoo-harness fsm` Full Tier requires a Stage 2-capable host (`stage2.enabled: true`, local Docker+Playwright or self-hosted `odoo-stage2` runner), while Stage 1 dev workstations run `verify --scoped` / `premerge` and local `tests_harness/` suites use fixtures/mocks.
- **Validation:** `uv run pytest tests_harness/test_aadr05_proof_kernel.py -v`.
