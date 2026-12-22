# Execution Plan & Spec: AADR-09 Evolutionary Micro-Kernel & Pluggable Domain Architecture

- **Module / Target**: `harness/core/` + `harness/plugins/` (process branch `AADR-09`, generalizing `AADR-01`–`AADR-08`)
- **Risk Tier**: `T3` (core kernel boundary, plugin manifest contract, QA/Playwright/Deploy plugin isolation)
- **Authoritative Spec / ADR**: [`docs/01_requirements/agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md), [`ADR-0010`](../../03_adr/ADR-0010-aadr-09-micro-kernel-pluggable-architecture.md)
- **Handoff gate**: 0 Open Questions; Foundation slices **`T-000`** (`plugin.v1.json` + `plugin_loader.py` + `verifiers` enabled + `12 Core + 1 verifiers = 13` schemas) and **`T-020a`/`T-020b`** (`fsm/store.py` + `decisions_store.py`; `validate_contract/` + `ICodeSearch`) execute ahead of Phase 0 (`T-011..T-013`, with `T-012b` wiring Core `pre_tool_guard/`), and completion slice **`T-009`** executes after `T-008a`/`T-008b`/`T-023`/`T-018`. (`paseo-slp` & `doc-pipeline` deferred to S3 `T-019`.)

## Outcome

1. Partition `harness/` cleanly into stack-agnostic **`harness/core/`** (Zero Odoo imports; Config, Plugin Registry, `harness/core/skills/` SSOT, `harness/core/policies/` Cedar policies, SSOT State keyed by `target_unit`, Thin FSM `harness/core/fsm/`, Hook Dispatcher, Outer Diff Fence, **12 Core + Dynamic Plugin Schemas** Validator [`12 + sum(enabled_plugins.schemas[])`: `13` in `T-000`, `17` across full S1+S2 plugins, +`1` optional `odoo-i18n` in `T-017`], `odoo-harness task next --json`, `ICodeSearch`/`decisions_store.py`) and self-contained **`harness/plugins/`** (`verifiers`, `ba-pipeline`, `dev-pipeline`, `odoo-stack`, `odoo-i18n`, `deploy-harden`).
2. Enable `dev-pipeline` deterministic flow: `odoo-harness task next --json` -> **Adversarial Reviewer (QA Gate)** -> **TDD** -> Code -> Verify Gate (`VerifyFull` -> `VerifyEvidence`, running `precheck()` inside `verify_evidence.py` ahead of Playwright) -> Playwright Evidence (`<evidence>/<TASK-ID>/<AC-ID>.{png,webm}`) -> `human_review`.
3. Defer **entire `doc-pipeline`** (both Tech Writer & User Writer, `tech_spec.v1.json`) and **`paseo-slp`** cleanly to S3 `T-019` after S1+S2 freezes (`AADR-08` already deterministically compiles `REFERENCE.md`/`README.rst`/`HISTORY.md`/`INDEX.md` in `0` tokens).

## Scope & Non-Goals

- **In scope**: `T-000`/`T-020a`/`T-020b` Foundation (`plugin.v1.json` ABI with unified `hook_handlers[]` ordered by `(priority, plugin_id)`, `harness/core/plugin_loader.py`, `enabled_plugins` & `plugins.<id>` namespaces in `harness/config.yaml`, `odoo-harness install --plugins ...`), standardized Playwright & evidence schema in `ac_contract`, Adversarial QA Gate (`qa_gate`), `VerifyEvidence` (`verify_evidence.py` invoking `precheck.py` first), and `deploy-harden` manifests/scripts.
- **Non-goals**: Implementing S3 `paseo-slp` or `doc-pipeline` (`tech_spec.v1.json` / `docs/technical/*.md` / `docs/user-guide/*.md`) inside S1+S2 (deferred to `T-019`), migrating `docs/06_project/` to `.ai/`, or authoring `MANUAL.md` (deferred `T-010`).

---

## 1. File Layout (`harness/core/` + `harness/plugins/`)

```text
harness/
├── config.yaml                          # Declares enabled_plugins, plugins.<id> namespaces & SSOT paths
├── core/                                # 100% Stack-Agnostic Micro-Kernel (Zero Odoo imports, P = 1.0)
│   ├── skills/                          # Tracked Core Skill SSOT (projected to gitignored .agents/skills/)
│   ├── policies/                        # Canonical Core Cedar schema & policy (authored in T-012)
│   │   ├── core.cedarschema.json
│   │   └── core.cedar
│   ├── plugin_loader.py                 # Validates plugin.json & dispatches fail-closed hook_handlers[]
│   ├── cli.py                           # Exposes `odoo-harness task next --json`
│   ├── fsm/                             # Modular Thin FSM package + SQLite StateStore (target_unit, unit lock + OS merge_train.lock)
│   ├── validate_contract/               # Core 12-schema + dynamic plugin schema + SHA-256 + Branch A/B Bridge validator (<=500 SLOC/file)
│   ├── outer_fence.py                   # Post-worker git tree-diff fence
│   ├── debug_gate.py                    # Core AADR04_DEBUG_GATE runner (`debug repro` & `debug status` only; T-022b)
│   ├── verify/                          # Stack-agnostic Core verification kernel dispatching VerifyFast/VerifyFull/VerifyEvidence directly
│   ├── state.py / adapters/             # SSOT state, ICodeSearch & decisions_store.py
│   └── schemas/                         # 12 Core Draft 2020-12 schemas + dynamic registry loader
│       ├── registry.json                # Core 12 schemas (#1–#12, incl. aadr_pipeline_contracts, ac_contract, approval_lock, qa_review) composed dynamically with enabled plugin schemas[]
│       ├── qa_review.v1.json            # Core QAReview pre_tdd/post_code schema (promoted from dev-pipeline for Core lineage validation)
│       └── plugin.v1.json               # Plugin manifest + full lifecycle execution ABI schema
├── hooks/                               # Core runtime hooks (sibling to core/; PreToolUse T-012b, PostToolUse -> VerifyFast)
│   ├── pre_tool_guard/                  # Modular <= 500 SLOC/file (__init__, run_command_parser, path_scope, attr_dispatch).py
│   └── post_edit_lint.py                # Single-file VerifyFast dispatcher -> static_gate.json (post_edit)
└── plugins/                             # Self-contained pluggable modules
    ├── ba-pipeline/                     # Isolated stack-agnostic BA layer (AADR-01, depends_on: [])
    │   ├── plugin.json                  # kind: "ba"
    │   ├── skills/{ba-brd,ba-gap,ba-cr,ba-ask,ba-activity-swimlane}/
    │   ├── scripts/{ba_diagram_gate.py,ac_lint.py}
    │   └── templates/{flow,state,erd}.mmd
    ├── dev-pipeline/                    # Incremental enablement in T-016 (QA), runtime precheck/verify_evidence in T-025a, finalized T-009
    │   ├── plugin.json                  # kind: "execution"
    │   ├── skills/adversarial-review/SKILL.md  # Hardened poteto/noodle port -> Core qa_review.v1.json
    │   └── scripts/{qa_gate.py,precheck.py,verify_evidence.py}
    ├── odoo-stack/
    │   ├── plugin.json                  # kind: "stack" (AADR-02, 03, 04, 05, 08; handlers/schemas added atomically per task T-001a..T-025b)
    │   ├── skills/odoo*/                # Relocated English-native Odoo skills (zero BA skills)
    │   ├── policies/{odoo_stack.cedarschema.json,odoo_stack.cedar} # Delivered T-024b via cedar_schemas[] & policies[]
    │   ├── {checks,dep_pkg,docs_pkg,scripts}/ # Modular packages <= 500 SLOC/file (ba_hooks, design_extractor, dep_pkg/*, checks/*, docs_pkg/*)
    │   └── schemas/{design_contract,approved_dependencies,facts,tech_index}.v1.json
    ├── odoo-i18n/                       # Optional non-Weblate i18n (AADR-10, T-017; omitted from default enabled_plugins until T-017)
    │   ├── plugin.json                  # kind: "i18n", depends_on: ["odoo-stack"]
    │   ├── skills/odoo-i18n/SKILL.md
    │   ├── scripts/{i18n_extract.py,i18n_sync.py,i18n_check.py}
    │   └── schemas/i18n_report.v1.json
    ├── deploy-harden/
    │   ├── plugin.json                  # kind: "deployment" (registers AADR-07 hook in hook_handlers[])
    │   └── scripts/deploy.py
    └── verifiers/                       # Phase 0 IVerifierPlugin layer (AADR-00 / ADR-0011)
        ├── plugin.json                  # kind: "verifier" (registers verifiers[] tla_tlc, cedar_policy, z3_smt directly)
        ├── schemas/plugin_result.v1.json
        ├── tla_tlc/                     # P-TLA: FSM safety/liveness + trace validation
        ├── cedar_policy/                # P-CEDAR: engine loading Core + plugin policies[] & cedar_schemas[]
        └── z3_smt/                      # P-Z3: SMT branch, lineage, DAG & CLI allowlist solver

.harness/evidence/<TASK-ID>/<AC-ID>.{png,webm}  # Standardized E2E media artifacts (resolved via --git-common-dir)
```
*(Deferred Backlog: `lean4_kernel` [`T-014`], `doc-pipeline`, and `paseo-slp` [`T-019`] are excluded from active S1+S2 schemas, `plugin.v1.json` kind enums, and `tasks.json` until triggered post-freeze.)*

## 2. Core Contracts (JSON Schema Draft 2020-12, `additionalProperties: false`)

### 2.1 `harness/core/schemas/plugin.v1.json` (Execution ABI + Full Noun `kind`)
```json
{
  "schema_version": 1,
  "id": "odoo-stack",
  "version": "1.0.0",
  "kind": "stack",
  "requires_stage2": true,
  "unit_path_globs": ["02_modules/apps/*", "02_modules/custom/*"],
  "depends_on": [],
  "hook_handlers": [
    {"event": "PreToolUse", "entrypoint": "checks/read_ast.py:pre_tool", "priority": 20},
    {"event": "VerifyFast", "entrypoint": "checks/verify_fast.py:run_fast", "priority": 20},
    {"event": "DesignValidate", "entrypoint": "scripts/design_extractor.py:validate_design", "priority": 20, "timeout_ms": 10000},
    {"event": "DebugRepro", "entrypoint": "scripts/debug_repro.py:run_repro", "priority": 20, "timeout_ms": 60000},
    {"event": "VerifyTeardown", "entrypoint": "scripts/verify_pkg/runner.py:teardown", "priority": 20, "timeout_ms": 15000},
    {"event": "VerifyValidate", "entrypoint": "scripts/verify_validate.py:validate_proof", "priority": 20, "timeout_ms": 10000},
    {"event": "ReleaseValidate", "entrypoint": "docs_pkg/check_release.py:validate_release", "priority": 20, "timeout_ms": 10000},
    {"event": "AADR-01", "entrypoint": "scripts/ba_hooks.py:run_stage", "priority": 20, "timeout_ms": 5000},
    {"event": "AADR-02", "entrypoint": "scripts/design_extractor.py:run_stage", "priority": 20, "timeout_ms": 10000},
    {"event": "AADR-03", "entrypoint": "dep_pkg/runner.py:run_stage", "priority": 20, "timeout_ms": 15000},
    {"event": "OuterFence", "entrypoint": "dep_pkg/base_integrity.py:run_outer_fence", "priority": 20, "timeout_ms": 15000},
    {"event": "EndOfTask", "entrypoint": "dep_pkg/runner.py:run_end_of_task", "priority": 20, "timeout_ms": 15000},
    {"event": "EndOfTask", "entrypoint": "docs_pkg/gate.py:run_end_of_task", "priority": 20, "timeout_ms": 30000},
    {"event": "VerifyFull", "entrypoint": "scripts/verify_pkg/runner.py:run_full", "priority": 20, "timeout_ms": 300000},
    {"event": "AADR-08", "entrypoint": "docs_pkg/release.py:run_stage", "priority": 20, "timeout_ms": 30000},
    {"event": "ReviewRender", "entrypoint": "docs_pkg/review_hooks.py:render_review", "priority": 20, "timeout_ms": 15000},
    {"event": "ReviewValidate", "entrypoint": "docs_pkg/review_hooks.py:validate_review", "priority": 20, "timeout_ms": 10000}
  ],
  "cli_commands": [
    {"subcommand": "detect-version", "entrypoint": "scripts/detect_version.py:cli_main", "description": "Detect upstream Odoo Community/Enterprise series"},
    {"subcommand": "scaffold", "entrypoint": "scripts/scaffold.py:cli_main", "description": "Scaffold version-appropriate OCA module"},
    {"subcommand": "extract-design", "entrypoint": "scripts/design_extractor.py:cli_main", "description": "Extract Base Cache or UI design contract"},
    {"subcommand": "init-base", "entrypoint": "dep_pkg/base_integrity.py:cli_main", "description": "Initialize or lock 01_base/ integrity baseline"},
    {"subcommand": "check-deps", "entrypoint": "dep_pkg/runner.py:cli_main", "description": "Validate dependency DAG and boundary rules"},
    {"subcommand": "docs", "entrypoint": "docs_pkg/cli.py:cli_main", "description": "Run facts/diff/render/check/release docs commands"},
    {"subcommand": "task split", "entrypoint": "scripts/task_split.py:cli_main", "description": "Generate Odoo task breakdown"},
    {"subcommand": "sync-standards", "entrypoint": "scripts/sync_standards.py:cli_main", "description": "Sync version-profiled Odoo standards"}
  ],
  "approve_targets": [
    {"target": "design", "entrypoint": "scripts/design_extractor.py:approve_design", "description": "Sign HITL-2 design_contract.json.sig"}
  ],
  "policies": ["policies/odoo_stack.cedar"],
  "cedar_schemas": ["policies/odoo_stack.cedarschema.json"],
  "arch_constraints": ["policies/odoo_stack_z3.yaml"],
  "repro_test_globs": ["tests/test_bug_*.py"],
  "stack_test_import_prefixes": ["odoo"],
  "skills": [
    "skills/odoo-auto-develop/SKILL.md",
    "skills/odoo-ui-design/SKILL.md",
    "skills/odoo-testing/SKILL.md",
    "skills/odoo-security-review/SKILL.md",
    "skills/odoo-report-design/SKILL.md"
  ],
  "stage_skills": {
    "AADR04_EXEC_LOOP": ["odoo-auto-develop", "odoo-ui-design", "odoo-testing"]
  },
  "forbidden_writes": ["01_base/**", "**/readme/HISTORY.md", "docs/06_project/modules/**", "**/design_contract.json", "**/design_contract.json.sig"],
  "allowed_commands": [
    { "cmd": "odoo-harness", "allow_subcommand": ["docs facts"], "allow_unit_arg": true },
    { "cmd": "odoo-harness", "allow_subcommand": ["docs diff"], "allow_unit_arg": true, "allow_flags": ["--json"], "allow_value_flags": ["--against"] },
    { "cmd": "odoo-harness", "allow_subcommand": ["docs check"], "allow_unit_arg": true, "allow_flags": ["--json"], "allow_value_flags": ["--deployed-baseline", "--target-env"] },
    { "cmd": "odoo-harness", "allow_subcommand": ["check-deps"], "allow_unit_arg": true, "allow_flags": ["--end-of-task", "--json"] },
    { "cmd": "odoo-harness", "allow_subcommand": ["docs render"], "allow_stages": ["AADR04_EXEC_LOOP"], "allow_unit_arg": true, "scoped_mutating": true, "mutating_paths": ["<target_unit_path>/README.rst"] },
    { "cmd": "odoo-harness", "allow_subcommand": ["docs release"], "allow_unit_arg": true, "require_flags": ["--dry-run"], "allow_flags": ["--dry-run"], "allow_value_flags": ["--date", "--deployed-baseline", "--target-env"] }
  ],
  "schemas": [
    "schemas/design_contract.v1.json",
    "schemas/approved_dependencies.v1.json", "schemas/facts.v1.json",
    "schemas/tech_index.v1.json"
  ],
  "tag_template": "{target_unit}-{version}",
  "release_allowlist_globs": [
    "{target_unit_path}/__manifest__.py", "{target_unit_path}/readme/HISTORY.md",
    "{target_unit_path}/readme/newsfragments/*", "{target_unit_path}/README.rst",
    "docs/06_project/modules/{target_unit}/releases/*.facts.json",
    "docs/06_project/modules/{target_unit}/REFERENCE.md",
    "docs/06_project/module_releases.jsonl", "docs/06_project/modules/index.json",
    "docs/06_project/modules/INDEX.md"
  ]
}
```
*(Similarly: `ba-pipeline/plugin.json` registers `cli_commands[]` [`check-ba`, `check-ac`], `skills[]` + `stage_skills: {"AADR01_WAIT_APPROVAL": ["ba-brd", "ba-gap", "ba-cr", "ba-ask", "ba-activity-swimlane"]}`, `hook_handlers: [{"event": "AADR-01", "entrypoint": "scripts/ba_diagram_gate.py:run_stage", "priority": 10, "timeout_ms": 10000}]` [`priority: 10` ahead of `odoo-stack`'s `20`; both `check-ba` and `validate-contract --stage AADR-01` run the ordered `hook_handlers["AADR-01"]` chain], and `allowed_commands[]` [`allow_unit_arg: true`, `allow_flags: ["--json"]`]; `dev-pipeline/plugin.json` registers `hook_handlers: [{"event": "QAReview", "entrypoint": "scripts/qa_gate.py:run_qa", "priority": 10, "timeout_ms": 120000}]`, `stage_skills: {"AADR04_EXEC_LOOP": ["tdd", "codebase-design", "domain-modeling"]}`, and `run_feedback_globs: ["qa_review.*.json"]`; `deploy-harden/plugin.json` registers `hook_handlers: [{"event": "AADR-07", "entrypoint": "scripts/deploy.py:run_stage", "priority": 10, "timeout_ms": 120000}]`; and `odoo-i18n/plugin.json` registers `cli_commands[]` [`i18n`] and `run_feedback_globs: ["i18n_pot_diff.txt"]`.)*
- **Complete Lifecycle ABI, Enum & Contained `entrypoint` Dispatch Policy (Locked in `T-000`):**
  - **Event Enum & Optional Manifest Extensions:**
    - `hook_handlers[].event` ∈ `["PreToolUse", "QAReview", "AADR-01", "AADR-02", "DesignValidate", "AADR-03", "DebugRepro", "VerifyFast", "OuterFence", "EndOfTask", "VerifyFull", "VerifyEvidence", "VerifyTeardown", "VerifyValidate", "ReviewRender", "ReviewValidate", "AADR-08", "ReleaseValidate", "AADR-07"]` (`Stop` merges into `VerifyFast`; `.agents/hooks.json` `PostToolUse` `post_edit_lint.py` dispatches `"VerifyFast"` single-file AST mode; `DesignValidate`/`ReviewValidate`/`OuterFence` keep Core `PLUG-002`-clean; `VerifyEvidence` calls `precheck.py` after `VerifyFull`).
    - Optional manifest fields: `requires_stage2` (`bool`, `false`; `true` on `odoo-stack`), `unit_path_globs[]` (single-unit patterns for `!context.fsm_active`), `tag_template` (`"{target_unit}-{version}"`), `cli_commands[]` (mounted on Core `cli.py`, rejecting duplicate leaves/collisions), `approve_targets[]` (Human-only targets excluding Core `{"spec", "architecture", "adr", "feature", "task", "harness"}`; `memory_integrity.locked_artifact_types` retires in `T-009`), `forbidden_writes[]`, `run_feedback_globs[]` (relative under `.harness/runs/<tid>/`, rejecting `..`/`fsm_trace.jsonl`/`plugins/*.log`), `stage_skills{}`, `repro_test_globs[]` (Core `["tests/test_bug_*.py"]`), `stack_test_import_prefixes[]` (`[]`; `["odoo"]` in `odoo-stack`), `arch_constraints[]`, `policies[]`, `cedar_schemas[]`, and `verifiers[]` (7 fields `{id, engine, enabled, execution_order, timeout_ms, arch_inputs, sabotage_cmd}`).
    - **`allowed_commands[]` Item Schema (`additionalProperties: false`):** `{cmd, allow_subcommand, allow_stages, requires_debug_open, allow_flags, allow_value_flags, allow_literal_args, require_flags, allow_unit_arg, allow_query_arg, require_paths, allow_paths, exclude_paths, require_exclude_pathspecs, forbid_rev_args, mutating_paths, scoped_mutating}`. Parser/placeholder rules live in [`aadr-00 §3.2`](aadr-00-phase0-formal-verifier-plugins.md#32-p-cedar-harnesspluginsverifierscedar_policy--access-matrix-step-2--t-012) (`--flag=value` rejected unless listed literally in `allow_flags[]`, Core placeholders `<target_unit_path>`/`<repro_test_globs>`/`<locked_repro_tests>`, flat POSIX globs only, `lint` internal exclusion filter, `mutating_paths[] ⊆ effective_write_scope`).
    - **`entrypoint` & Timeouts:** `timeout_ms >= 1000` required on every `hook_handlers[]` except in-process `PreToolUse`/`VerifyFast`; every `entrypoint` matches `^(?:[a-z0-9_]+/)*[a-z0-9_]+\.py:[a-zA-Z_][a-zA-Z0-9_]*$`, satisfies `(plugin_dir / rel_py_path).resolve().is_relative_to(plugin_dir.resolve())` (`PLUG-001`), and fails closed on timeout/error.
  - **Execution Tiers & Cedar `PreToolUse`:** `PreToolUse` and `VerifyFast` run in-process (`importlib`; `post_edit_lint.py` sets `context["edited_path"]` -> `static_gate.json` `post_edit`); heavy lifecycle hooks run via `subprocess.run(timeout=timeout_ms/1000)` sorted by `(priority, plugin_id)`. Core `harness/hooks/pre_tool_guard/` (`T-012b`, `<= 500` SLOC/file) evaluates `cedarpy` FFI; plugin `PreToolUse` hooks (`T-024b` `odoo_stack`) emit read-only Cedar attributes without overwriting Core schema attributes or Core-protected `path_zone` values.
  - **`QAReview` & `OuterFence`:** Core `fsm/` dispatches `"QAReview"` at `AADR01_WAIT_APPROVAL` (`pre_tdd`, idempotent `fsm resume` skip on matching `ac_contract_sha256` & `spec_bundle_sha256`) and post-`PROVED` `AADR05_KERNEL_PROOF` (`post_code`). `OuterFence` hooks MUST return `"TAMPER_DETECTED"` (`exit 30`) on frozen/sibling/`01_base` tamper -> `TAMPER_ABORT`.
  - **Stack-Neutral `VerifyFull` -> `VerifyEvidence` `try ... finally: VerifyTeardown`:** `VerifyFull` hooks persist `teardown_handle` (`{db_name, pid, auth_state_path}`) to `<git-common-dir>/.harness/tmp/<tid>/teardown_handle.json` before running tests, merge prior artifacts into `context["verify_full_artifacts"]`, and return `artifacts["ui_probe_target"]` (`{base_url, target_url, auth_state_path, rpc_error_selectors[], expected_css_tokens{}, probe_profile}` where `probe_profile` is `"full_design"` strictly on `owl_scss`, else `"smoke"`), `unit_ac`, `passed_test_nodes`, `stack_unit`, `golden_fixtures`, and **`artifacts["stack_extensions"][<plugin_id>]`** (receiving `target_env` & `deployed_baseline`). `full_tier.py` forwards `ui_probe_target` into `VerifyEvidence` and invokes `"VerifyTeardown"` inside `try ... finally:` (passing `context["teardown_handle"]`; `VerifyTeardown` sweeps `teardown_handle.json` & `<tid>` DBs if `null`) before `orphaned_dbs == 0`.
  - **Symmetric `AADR-08` & `AADR-07` ABI (`aadr-07 §3`):** `"AADR-08"` operates on `--git-common-dir` primary `<default_branch>` and returns `PASS` (`release_commit_sha`, `git_tag`, `release_entry_hash`), `SKIP` (Branch A merge-only when `required_bump == "none"`), or `FAIL`. `"AADR-07"` receives `context["receipt_seq"] = store.next_receipt_seq()` and `context["operation"] ∈ {"deploy", "rollback"}` (`target_env`, `deployed_baseline`, excluding `task_id == current_task_id` per [`aadr-07 §3`](aadr-07-idempotent-deploy-contracts-thin-fsm.md#3-dual-sha-release-commit-bridge--sqlite-fsm-statestore)), triggering `pre_merge_main_sha` rollback on `"AADR-08"` timeout (`verifier_timeout`), Auto-Rollback on `"AADR-07"` deploy fail/timeout, and non-unlockable `rollback_failed` (with 18-field synthesized `deploy_receipt.<target_env>.json` `status: "ROLLBACK_FAILED"`) on rollback crash/timeout. Core executes passthroughs when `AADR-01/02/03/07/08` are unregistered (`AADR-09:AC-07`), and plugins add handlers incrementally (`T-016`, `T-001a`..`T-025b`).
  - **Target `plugins.<id>` Config Schema (Post-`T-009` SSOT):** Post-`T-009` plugin namespaces are `plugins.ba_pipeline` (`{required_diagrams_by_kind}`), `plugins.odoo_stack` (`{version, edition, core_base_dir, docs: {org_name, repo_name}}`), and optional `plugins.odoo_i18n` (`{locales}`).
  - **Retained Core Keys vs. `T-009` Retirements:** Core retains `enabled_plugins`, `plugins.<id>`, `version`, `git`, `paths`, `pipeline`, `fsm`, `hitl.{hash_requirements_md, agent_forbidden_writes, allow_uv_run_prefix, agent_allowed_commands}`, `loc_limits`, `memory_integrity` (retaining `approvals_ledger`/`enforce_*`), and `stage2.enabled`. Legacy keys outside that set (`odoo.{base_dir,enterprise_dir,edition,allowed_licenses,enterprise_only_modules}`, `architecture`, `anti_slop`, `code_organization`, `inner_loop`, legacy STE compat flags, `hitl.{identity_source,nodes,hash_spec_md}`, `ba_gate`, `ac_quality`, `risk`, `pre_commit`, `memory_integrity.locked_artifact_types`, `stage2.{trigger,runner,ci_runner_labels,test_matrix}`, `evidence`, `staging`, `deploy`) retire in `T-009` without migration.

### 2.2 High-Level Lifecycle Mapping (User View <-> Thin FSM States)

| High-Level Status | Thin FSM States (`03_orchestrator_fsm.mmd`) | Active Plugin(s) |
| --- | --- | --- |
| `draft_spec` | `INIT`, `AADR01_WAIT_APPROVAL` (before `HITL-1`) | `ba-pipeline` (`AADR-01`) + `dev-pipeline` (`adversarial-review`) |
| `ready` | `AADR02_DESIGN_GATE`, `AADR03_DEP_GATE`, `AADR04_DEBUG_GATE` | `odoo-stack` (or `SKIP` when unregistered) |
| `coding` | `AADR04_EXEC_LOOP` (TDD -> Code -> Hooks -> End-of-Task Fence -> Commit `W`) | `dev-pipeline` + `odoo-stack` |
| `auto_verifying` | `AADR05_KERNEL_PROOF` (Core Hypothesis/Callable + `VerifyFull` + `VerifyEvidence` [runs `precheck()` first -> Playwright]) | `dev-pipeline` (`verify_evidence.py` + `precheck.py`) + `odoo-stack` |
| `human_review` | `AADR06_WAIT_REVIEW` (Folded `HITL-4/5:acceptance+release`) | Core (`REVIEW_REPORT.md`) |
| `done` | `AADR08_MERGE_RELEASE`, `AADR07_DEPLOY`, `DONE` | Core Merge-Train (+ optional `odoo-stack`) + `deploy-harden` |

## 3. Deterministic Rules (`PLUG-001..005`)

| Rule | Owner | Binary Violation (`ERROR`) |
| --- | --- | --- |
| `PLUG-001` | Core `plugin_loader` | Missing/invalid `plugin.json`, missing `timeout_ms` (on subprocess hooks, i.e., all `hook_handlers[]` except `PreToolUse`/`VerifyFast`), `> 1` enabled `"AADR-07"`/`"AADR-08"` hook, missing `"ReleaseValidate"` hook when `"AADR-08"` is registered, duplicate `cli_commands[]` / `approve_targets[]` registrations or Core CLI collisions, any dependent plugin sorting ahead of its `depends_on[]` target under `(priority, plugin_id)` on a shared `hook_handlers[].event`, invalid `run_feedback_globs[]` (`..`, absolute path, `fsm_trace.jsonl`, or `plugins/*.log`), or any declared `skills[]`/`scripts/`/`schemas/`/`policies[]`/`cedar_schemas[]`/`arch_constraints[]`/`entrypoint` path missing or escaping `plugin_dir` (`not resolve().is_relative_to(plugin_dir.resolve())`). |
| `PLUG-002` | Core `plugin_loader` | Circular `depends_on`, direct cross-plugin Python import, or **any import of `harness.plugins.*` / `odoo` inside `harness/core/` or `harness/hooks/`**. |
| `PLUG-003` | `dev-pipeline` | Whenever a `"QAReview"` hook is registered (`has_hook("QAReview")`), attempting `coding` or `human_review` before `adversarial-review` signs `qa_review.pre_tdd.r<N>.json` (`qa_edge_cases_checked: true`, `blocking_count == 0` [unresolved `blocker + major`], matching `ac_contract_sha256`) or `qa_review.post_code.r<N>.json` (`blocking_count == 0`, matching `W` & `proof_state_sha256`; `qa_edge_cases_checked` nullable/null on `post_code`). |
| `PLUG-004` | `dev-pipeline` | Launching Playwright recording without passing `precheck.py` (invoked first inside `VerifyEvidence` `verify_evidence.py`, reading stack-neutral `context["ui_probe_target"]`: HTTP 200 health, auth check, 0 console/RPC errors, seeded DB). |
| `PLUG-005` | `dev-pipeline` | Entering `human_review` when any UI AC lacks `.harness/evidence/<TASK-ID>/<AC-ID>.png` or `.webm` (per `ac_contract.ui_probe.mode`). |

## 4. Acceptance Criteria (`S1+S2`)

- [ ] **AC-01**: Given `harness/config.yaml` with `enabled_plugins` (`["verifiers"]` in `T-000`/Phase 0, expanding atomically per implemented Phase C plugin), when `plugin_loader` initializes, then every enabled plugin passes complete `plugin.v1.json`, handler ordering, `is_relative_to(plugin_dir)` path + `entrypoint` containment, single `AADR-08` + `"ReleaseValidate"` (when `"AADR-08"` is registered) check, and self-containment check (`PLUG-001`, failing with `exit 1` on `> 1` `AADR-08` handler or `../`/symlink escape; verified at `T-000` and re-verified across all active plugins at `T-009`).
- [ ] **AC-02**: Given a cross-plugin direct Python import, an import of `harness.plugins` inside `harness/core/`, or cyclic `depends_on`, when `PLUG-002` checks plugins, then exit `1`.
- [ ] **AC-03**: Given `docs/06_project/tasks.json` / `ac_contract.json`, when running `uv run odoo-harness task next --json` to select the next unblocked pending task, then output is deterministic (`sort_keys=True`).
- [ ] **AC-04**: Given `work_kind == "workflow"` without Adversarial QA Gate sign-off (`qa_review.pre_tdd.r<N>.json` `qa_edge_cases_checked != true` or `ac_contract_sha256` mismatch), when entering TDD/Code, then `PLUG-003` blocks (`exit 1`).
- [ ] **AC-05**: Given Playwright E2E step triggered inside `VerifyEvidence` while app server returns HTTP 500 or landing route throws RPC error, when `precheck.py` runs inside `verify_evidence.py`, then `PLUG-004` aborts before launching Playwright (`exit 1`).
- [ ] **AC-06**: Given UI AC passes tests without `.harness/evidence/<TASK-ID>/<AC-ID>.png` (and `.webm` for `full_flow`), when `verify_evidence.py` runs, then `PLUG-005` blocks transition to `human_review` (`exit 1`).
- [ ] **AC-07**: Given `odoo-stack` disabled in a generic non-Odoo test repo via `odoo-harness install <dir> --plugins dev-pipeline`, then Core + enabled plugins execute Branch A (`SKIP` AADR-02/03, merge-only `M`) cleanly without importing Odoo modules or requiring `docs release`.
- [ ] **AC-12**: Given `harness/core/` and `harness/plugins/` finalized at `T-009`, `P-TLA` + `P-CEDAR` + `P-Z3` `--mode arch` re-verify the full 17-schema active configuration (`ui_tier × required_bump`), populated `plugin.json` manifests, `odoo_stack.cedar`, and real `fsm_trace.jsonl` before sealing Milestone Lock `M2` (`HARNESS_LOCK.sha256` with `locked_prefixes[]`), and Worker attempts to write inside `harness/` are denied by `PreToolUse` (`decision: deny`).

**AC-12 evidence binding.** Before human M2 sealing, bind the formal results, their input hashes, enabled plugin manifests, active schema inventory, and accepted public-CLI trace evidence to the approval record. Validate each trace as a single task sequence with matching adjacent states and the required endpoints. The strict lock check verifies file integrity. The bound evidence records which architecture and lifecycle checks ran for that version.

## 5. Approach (Vertical Slices — `T-000`/`T-020` Foundation + `T-009` Completion + `T-019` Deferred S3)

| # | Slice | Task | AC |
| --- | --- | --- | --- |
| **S1** | Complete `plugin.v1.json` ABI (`cli_commands[]`, `allowed_commands[]` w/ `allow_value_flags`/`allow_literal_args`, `forbidden_writes[]`, `stage_skills{}`, `verifiers[]`, `cedar_schemas[]`, `PreToolUse` Cedar attr-provider ABI, `"QAReview"`, `"VerifyTeardown"`, `"AADR-07"`, `TAMPER_DETECTED`, `AADR-08 SKIP`, ordered `importlib`/`subprocess.run` dispatch, contained `entrypoint`, `"ReleaseValidate"`) + `harness/core/plugin_loader.py` + `enabled_plugins: ["verifiers"]` (no throwaway stubs!) & **`12` Core schemas (incl. `qa_review.v1.json`) + `verifiers` `plugin_result.v1.json` (`13` schemas; full stack = `17` active + `1` optional)** (`PLUG-001..002`) + Core `cli.py` (`task next --json`, dynamic `cli_commands[]` mounting) | `T-000` (Foundation) | AC-01, AC-02, AC-03 |
| **S2** | `harness/plugins/dev-pipeline/` `"QAReview"` (`qa_gate.py:run_qa`) enabled incrementally (`T-016`) + `precheck.py` / `verify_evidence.py` (`T-025a`), finalized with `PLUG-003..005` enforcement (`T-009`) | `T-016` / `T-025a` / `T-009` | AC-04..06 |
| S3 | `deploy-harden` `"AADR-07"` hook (`T-023`), full `PLUG-001..002` sweep across incremental plugin manifests, non-Odoo Branch A E2E proof (`installer.py --plugins`, incl. Core `ac_contract`/`approval_lock` schemas), & mandatory 17-schema `P-TLA`/`P-CEDAR`/`P-Z3` `--mode arch` re-proof before Milestone Lock `M2` (`HARNESS_LOCK.sha256`) | `T-009` | AC-01, AC-02, AC-07, AC-12 |
| S4 (Deferred S3) | `harness/plugins/paseo-slp/` + `harness/plugins/doc-pipeline/` (`tech_writer` + `user_writer` `docs/user-guide/*.md`) | `T-019` (Deferred) | AC-08..11 |

### 5.1 CLI Cutover Table (`harness/` → `harness/core/` + Plugins)

| Legacy CLI Entry | New Target Location & Owner | Migration Task |
| --- | --- | --- |
| `task next --json` | `harness/core/cli.py` (`Core` parent `task`) | `T-000` |
| `validate-contract`, `search`, `context` | `harness/core/validate_contract/` (`__init__`, `schema_loader`, `stage_chain`, `bridge_validator`), `adapters/code_search.py` | `T-020b` |
| `decisions` (`read\|append\|deprecate`) | `harness/core/decisions_store.py` | `T-020a` |
| `check-loc` | `harness/core/checks/loc_budget.py` (`Core`) | `T-022a` |
| `lint` (`--fix`) | `harness/core/cli.py` + `harness/core/checks/*` + ordered `"VerifyFast"` hooks | `T-000` / `T-022a` / `T-009` |
| `pre_tool_guard` (`PreToolUse` hook) | `harness/hooks/pre_tool_guard/` (`__init__`, `run_command_parser`, `path_scope`, `attr_dispatch`) | `T-012b` |
| `approve spec`, `check-ba`, `check-ac` | Core `approve` + `ba-pipeline` `cli_commands[]` | `T-003` |
| `docs`, `docs release` (`AADR-08`, `ReleaseValidate`, `ReviewRender`, `ReviewValidate`) | `odoo-stack/docs_pkg/` (`facts/diff/aggregate` `T-001a`; `cli/render/gate` `T-001b`; `release/check_release/review_hooks` `T-021`) | `T-001a` / `T-001b` / `T-021` |
| `extract-design`, `approve design` | `odoo-stack/scripts/design_extractor.py` (`cli_commands[]`, `approve_targets[]`) | `T-002` |
| `init-base`, `check-deps`, `scaffold`, `detect-version` (`OuterFence`, `EndOfTask`) | `odoo-stack/dep_pkg/` (`T-004a`) & `scripts/` (`T-004b`) (`cli_commands[]`) | `T-004a` / `T-004b` |
| `task split`, `sync-standards` | `odoo-stack/scripts/{task_split,sync_standards}.py` (`cli_commands[]`) | `T-024a` |
| `debug repro`, `debug status` (`DebugRepro`) | `harness/core/debug_gate.py` (`T-022b`) + `odoo-stack/scripts/verify_pkg/` (`T-025b`) | `T-022b` / `T-025b` |
| `verify` (`VerifyFast`/`VerifyFull`/`VerifyEvidence`) | `harness/core/verify/*`, `dev-pipeline/verify_evidence.py`, `odoo-stack/scripts/verify_pkg/` | `T-006` / `T-025a` / `T-025b` |
| `review` (`report\|decide`) | `harness/core/review/{render,decide}.py` | `T-007` |
| `fsm` (`start\|resume\|status\|unlock\|abort`) | `harness/core/fsm/{engine,store,recovery,merge_train,rebase_helpers}.py` | `T-020a` / `T-008a` / `T-008b` / `T-023` |

## 6. Risks & Validation

- **Risk:** Breaking backward-compatible CLI invocations during `harness/core/` refactor -> preserve `harness/cli.py` thin entrypoint facade and verify all existing `tests_harness/` suites stay green.
- **Validation:** `uv run pytest tests_harness/test_aadr09_microkernel_plugins.py -v` + `uv run odoo-harness premerge`.

---

## 7. Deferred S3 Backlog (`T-019` — Out of S1+S2 Scope)

- **Deferred S3 Scope:** Multi-agent `paseo-slp` and `doc-pipeline` plugins remain out of active S1+S2 scope and will receive dedicated ADR/spec definitions once `T-019` activates per [`agentic-harness-requirements.md §7.2`](../../01_requirements/agentic-harness-requirements.md#72-project-roadmap-following-approval).
