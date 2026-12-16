# Execution Plan & Spec: AADR-00 Phase 0 Isolated Formal Verifier Plugin Layer (`IVerifierPlugin`)

- **Module / Target**: `harness/plugins/verifiers/` (`plugin.json` `kind: "verifier"` registering `tla_tlc`, `cedar_policy`, `z3_smt` in `verifiers[]`) + `harness/plugins/verifiers/schemas/plugin_result.v1.json` (Phase 0 branch `AADR-00`, executing after `T-000`/`T-020a`/`T-020b` Foundation and gating `T-016` + `T-001a..T-025b`; `P-LEAN` `T-014` deferred to `formal_math` backlog)
- **Risk Tier**: `T3` (Trusted Kernel verifier boundary, zero-token formal guarantees, mandatory sabotage gate before `HARNESS_LOCK.sha256` freeze)
- **Authoritative Spec / ADRs**: [`docs/01_requirements/agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md), [`ADR-0011`](../../03_adr/ADR-0011-aadr-00-phase0-formal-verifier-plugins.md), [`ADR-0010`](../../03_adr/ADR-0010-aadr-09-micro-kernel-pluggable-architecture.md)
- **Handoff gate**: 0 Open Questions; Phase 0 executes **`T-000 -> T-020a/b -> T-011 (P-TLA) -> T-012 (P-CEDAR) -> T-012b (Core pre_tool_guard) -> T-013 (P-Z3) -> Milestone Lock M0`** (`T-014 P-LEAN` deferred to `formal_math` backlog).

## Outcome

1. Establish an isolated, zero-LLM-token formal verification plugin layer (**`IVerifierPlugin`**) under `harness/plugins/verifiers/` ahead of Phase C (`AADR-01..10`) coding.
2. Execute Phase 0 Meta-Verification (`--mode arch`): prove safety/liveness of `03_orchestrator_fsm.mmd` & `harness/aadr_pipeline_contracts.yaml`, `forbid`-wins invariants of `01_system_architecture.mmd` (`harness/core/policies/{core.cedar,core.cedarschema.json}` + synthetic overlay fixture in `T-012`; full `odoo_stack.cedar` + `odoo_stack.cedarschema.json` in `T-024b`/`T-009`), and Core branch/lineage/Dual-SHA Bridge soundness of `02_end_to_end_pipeline.mmd` & `05_contract_lineage_erd.mmd` in `T-013` (followed by full 17-schema re-proof in `T-009` before `M2`), plus `P-TLA` `fsm_trace.jsonl` conformance and in-process `P-CEDAR` `PreToolUse` evaluation (`P-LEAN` `T-014` and task-level `--mode task` verification remain deferred until a `formal_math` task arrives).
3. Guarantee `0%` false negatives via a mandatory sabotage test suite per plugin prior to `HARNESS_LOCK.sha256` sealing.

## Scope & Non-Goals

- **In scope**: `plugin_result.v1.json`, canonical `IVerifierPlugin` wrapper contract + `plugin.json` (`kind: "verifier"`, `verifiers[]`), `P-TLA`, `P-CEDAR` (loading `harness/core/policies/` + plugin `policies[]` & `cedar_schemas[]`), `P-Z3`, `.harness/runs/<tid>/plugins/` logs, Phase 0 sabotage test suites + Milestone Lock `M0` (`P-LEAN` `T-014` strictly deferred to `formal_math` backlog).
- **Non-goals**: Implementing Phase C runtime modules (`T-001a..T-025b`), authoring Lean 4 theorems for finite-state harness glue code (explicitly deferred to `tier: "formal_math"` Odoo `domain/` tasks), or replacing Layer 1 Stage 1 Python lints/AST rules.

---

## 1. Directory Isolation & Immutability Layout (`apps_lab` Canonical Paths)

```text
harness/
├── core/
│   └── policies/                        # Canonical Core Cedar schema & policy (authored in T-012)
│       ├── core.cedarschema.json
│       └── core.cedar
└── plugins/
    └── verifiers/                       # Immutable under HARNESS_LOCK.sha256 once frozen
        ├── plugin.json                  # kind: "verifier" (plugin.v1.json compliant + verifiers[])
        ├── schemas/
        │   └── plugin_result.v1.json    # Strict output contract (additionalProperties: false)
        ├── tla_tlc/                     # P-TLA: Temporal FSM & concurrency checker
        │   ├── run.py
        │   ├── specs/                   # *.tla, *.cfg (03_orchestrator_fsm + trace spec)
        │   └── tests/sabotage/
        ├── cedar_policy/                # P-CEDAR: engine loading harness/core/policies/ + plugin policies[]/cedar_schemas[]
        │   ├── run.py
        │   └── tests/sabotage/
        └── z3_smt/                      # P-Z3: SMT rule, DAG & lineage solver
            ├── run.py
            ├── solvers/                 # arch_soundness.py
            └── tests/sabotage/
```
*(Deferred Backlog Note: `P-LEAN` / `lean4_kernel` [`T-014`] activates off the critical path only when a deferred `formal_math` Odoo task arrives, storing pure `.lean` specs under `<unit>/formal/` and ephemeral `.so` libs in `.harness/build/lean_ffi/`.)*

```text
.harness/runs/<tid>/plugins/
├── <plugin_id>.log                      # Full solver/checker trace (outside agent stdout)
└── <plugin_id>.result.json              # Canonical plugin_result.v1.json payload
```

---

## 2. Unified `IVerifierPlugin` CLI, Exit Codes & Schemas

### 2.1 Mandatory CLI & Binary Exit Codes (3 Active Phase 0 Plugins)

- **Invocation:**
  `uv run python harness/plugins/verifiers/<plugin_id>/run.py --mode arch --input <path> --output <json_path> --format goal` (executed via `sys.executable`, avoiding Linux-only `python3` alias failures on Windows).
- **Binary Exit Codes:**
  - `0` (`PROVED`): All invariants, policies, constraints, or theorems satisfied; zero counterexamples.
  - `1` (`FAIL`): Counterexample, policy `DENY`, constraint conflict, or failed proof obligation found; emits compact `active_goal` JSON (`<= 900` chars / `< 250` tokens) to stdout and writes full trace to `.harness/runs/<tid>/plugins/<plugin_id>.log`.
  - `2` (`CONTRACT_ERROR`): Malformed input artifact, missing schema fields, or missing engine dependency.
  - `20` (`TIMEOUT`): Solver/checker exceeded configured resource or time budget; maps directly to `CIRCUIT_OPEN` in `harness/core/fsm/`.
  - `30` (`TAMPER_DETECTED`): Checksum mismatch against `HARNESS_LOCK.sha256`; maps directly to `TAMPER_ABORT`.

### 2.2 `harness/plugins/verifiers/schemas/plugin_result.v1.json` (Draft 2020-12, `additionalProperties: false`)

```json
{
  "schema_version": 1,
  "task_id": "arch-audit",
  "plugin_id": "tla_tlc",
  "mode": "arch",
  "status": "FAIL",
  "exit_code": 1,
  "input_sha256": "sha256:...",
  "harness_lock_sha256": "sha256:...",
  "elapsed_ms": 412,
  "log_path": ".harness/runs/arch-audit/plugins/tla_tlc.log",
  "active_goal": {
    "plugin_id": "tla_tlc",
    "ac_id": "AC-09",
    "invariant_violated": "Inv_ZeroBypassToDeploy",
    "counterexample_trace": "INIT -> AADR04_EXEC_LOOP -> AADR07_DEPLOY (missing B5/B6/Bridge)",
    "fix_hint": "Remove direct edge from AADR04_EXEC_LOOP to AADR07_DEPLOY in fsm.tla"
  }
}
```

- When `status == "PROVED"`, `active_goal` is `null`. When `status == "FAIL"`, stdout serialization (`--format goal`) MUST emit strictly `active_goal` sorted canonically (`sort_keys=True`) and `<= 900` chars (`< 250` tokens).

### 2.3 `verifiers/plugin.json` (`verifiers[]`) & Risk-Gated Activation

- **Manifest entries (`harness/plugins/verifiers/plugin.json` `verifiers[]`):** `{id, engine, enabled, execution_order, timeout_ms, arch_inputs, sabotage_cmd}` (no separate `registry.json` / `verifier_registry.v1.json` duplication). At `M0` and `M2` seals, `M0`/`M2` audit asserts all 3 Phase 0 verifiers (`tla_tlc`, `cedar_policy`, `z3_smt`) have `enabled: true`.
- **Active S1+S2 Activation Rule (`--mode arch`, Trace & `PreToolUse`):** Active S1+S2 verifiers execute strictly via **`--mode arch`** (`P-TLA`/`P-CEDAR`/`P-Z3`), **`P-TLA` `fsm_trace.jsonl` conformance**, and **`P-CEDAR` `PreToolUse` evaluation**; task-level `--mode task` domain/SMT/formal model verification (`T-014` `"formal_math"`) is deferred backlog. Any missing solver binary for an `enabled: true` verifier fails explicitly **`exit 2`** (`CONTRACT_ERROR`) in `--mode arch`, `M0`/`M2` freeze gates, and CI (while general local non-formal `doctor` reports solver status cleanly as informational).

---

## 3. Isolated Plugin Specifications (`P-TLA`, `P-CEDAR`, `P-Z3`, `P-LEAN`)

### 3.1 `P-TLA` (`harness/plugins/verifiers/tla_tlc/`) — Temporal FSM & Trace Checker (`Step 1 / T-011`)

- **Underlying Engine:** `tla2tools.jar` (`tlc2.TLC`) headless CLI (`-workers auto -metadir <tmp>`, deadlock detection **enabled** — never pass `-deadlock`, so unintended deadlocks outside intentional terminal/quiescent sinks fail immediately).
- **Phase 0 Meta-Verification Target (`--mode arch`):** Verifies [`docs/05_workflows/agentic_arch/03_orchestrator_fsm.mmd`](../../05_workflows/agentic_arch/03_orchestrator_fsm.mmd) and `harness/core/fsm/` two-task symbolic concurrency model under concurrent tasks, crashes, and stage-aware resumes (and re-runs against final 17-schema populated `plugin.json` manifests + real `fsm_trace.jsonl` prior to `T-009` Milestone Lock `M2`, plus incremental `--mode arch` check on any Phase C change to `aadr_pipeline_contracts.yaml`, `config.yaml`, `.agents/hooks.json`, or `plugin.json`):
  1. **`Inv_ScopeLockMutualExclusion` (Safety):** No two distinct active tasks hold the same `scope_key` in `SQLITE_SCOPE_LOCKS` (`unit:<target_unit>`) or OS primary-repo lock `<git-common-dir>/.harness/merge_train.lock`; every task in `DONE` or `ABORTED` holds zero locks (`hitl1_locked` evaluated strictly as a disk-derived predicate: valid `approval_lock.json + .sig` matching active `task_id`).
  2. **`Inv_ZeroBypassToDeploy` (Safety — Branch A/B Dual-SHA Bridge):** `AADR07_DEPLOY` is unreachable unless `HITL1_APPROVED == TRUE`, `(!has_qa_review_hook || PRE_QA_PASS == TRUE)`, `(work_kind != "bugfix" || (debug_gate_state == "READY_TO_FIX" && repro_test_nodes != null))`, `AADR05_PROVED == TRUE`, `TEST_GAMING003_PASS == TRUE`, `(!has_qa_review_hook || POST_QA_PASS == TRUE)` (where `has_qa_review_hook` derives dynamically from registered `"QAReview"` hooks), `HITL4_APPROVED_W == W`, `RELEASE_APPROVED == TRUE`, `second_parent(M) == W`, `unit_diff_W_M_empty == TRUE`, `M_unit_plus_spec_only == TRUE`, and either Branch A ((no release handler registered OR `AADR-08` returned `SKIP` for `required_bump == "none"`): `R == null` and `deployed_commit_sha == M`) or Branch B (release handler registered AND `required_bump != "none"` AND `parent(R) == M` and `release_diff_M_R_in_allowlist == TRUE`).
  3. **`Inv_TamperContainment` (Safety):** From all 10 active states AND `CIRCUIT_OPEN` (checked at start of `fsm unlock`), a `HARNESS_LOCK.sha256` (`locked_prefixes[]`), `projected_skills.sha256`, `repro_test_hashes`, unexpected `decisions.jsonl`, or Outer Tree-Diff Fence (`TAMPER_DETECTED`) mutation transitions strictly to `TAMPER_ABORT` (`exit 30`), releases OS `merge_train.lock` unconditionally, clears `pre_merge_main_sha` iff the `HEAD == refs/heads/<default_branch>` + Branch A/B ancestry guard passes, and otherwise retains `pre_merge_main_sha != null` (`exit 2`, blocking new merges via `LOCK_CONFLICT` until Human `fsm abort <tid> --keep-main --by <user>`) — never advancing out of a tampered state into `AADR05`, `AADR07`, or `RESUME_ROUTER`.
  4. **`Inv_MainCleanPreHitl4` (Safety):** `<default_branch>` never advances (`merged_main_sha == null`) before atomic `AADR08_MERGE_RELEASE`, which holds OS `<git-common-dir>/.harness/merge_train.lock` (immediate ancestry-checked crash recovery skipping `TAMPER_ABORT` / `merge_crash_dirty_main`), snapshots `pre_merge_main_sha` + `expected_git_tag` before mutating Git, executes Step 4 atomic tx clearing `pre_merge_main_sha`/`expected_git_tag` before lock release, enforces strict ancestry guard + `--keep-main` recovery on failure, and bounds `AADR07_DEPLOY` non-rollback pre-deploy `Bridge FAIL`/`CONTRACT_ERROR` vs post-mutation Auto-Rollback / `rollback_failed` per [`aadr-07 §3`](aadr-07-idempotent-deploy-contracts-thin-fsm.md#3-dual-sha-release-commit-bridge--sqlite-fsm-statestore).
  5. **`Liveness_BoundedTermination` (Liveness):** With bounded counters (`pre_exec_stage_attempts < 3` [covering prep retries; deterministically resets to `0` on every forward stage exit `AADR01 -> AADR02 -> AADR03 -> AADR04_DEBUG_GATE -> AADR04_EXEC_LOOP` AND on `fsm unlock`], `qa_post_code_epoch_failures < 3`, `review_epoch_rejections < 3`, `ac_attempt < ac.max_retries` (`<= 3`), `epoch_failed_attempts < 12`, `consecutive_identical_fail < 3` [tracked via `last_fail_key = "(failed_stage, ac_id_or_null, rule_id, location)"`, reset to `0` / `last_fail_key = null` ONLY on `fsm unlock`, differing `fail_key`, or when the exact `failed_stage` in `last_fail_key` exits/passes — NEVER unconditionally reset on `AADR04 -> AADR05` or arbitrary mid-loop AC passes], `unlock_count < 3`; epoch failure counters reset ONLY on `HITL-3 fsm unlock` when `unlock_count < 3` — NEVER on `AADR05 -> AADR06` — while write-once `r<N>` disk artifacts derive monotonically `>= 1`), every task eventually reaches either a true terminal sink (`DONE`, `TAMPER_ABORT`, `ABORTED`) or a bounded quiescence exit (`PAUSED_HITL` `exit 10`, `LOCK_CONFLICT` `exit 2`, `CIRCUIT_OPEN` `exit 20` — modeled with explicit self-stuttering sink predicates so TLC validates true quiescence without `-deadlock`).
- **Trace Validation Integration:** Validates `fsm_trace.jsonl` conformance per task (using synthetic valid & tampered trace fixtures in `T-011`, real `harness/core/fsm/` pre-merge/abort/circuit traces in `T-008a`/`T-008b`, and full unmocked `INIT -> DONE` traces in `T-023`/`T-009` `AADR-07:AC-13`, checking `guard_snapshot_json` safety invariants) via `P-TLA`, complemented by explicit concurrent multi-task `SQLITE_SCOPE_LOCKS` + `merge_train.lock` serialization tests in `T-008a`.
- **Transform-Gap Bridge:** `T-000` delivers SSOT `harness/aadr_pipeline_contracts.yaml` before `T-011`, which is validated 1-to-1 against `03_orchestrator_fsm.mmd` and generates the TLA state/edge skeleton (`fsm.tla`), plus bidirectional `fsm_trace.jsonl` validation against real `harness/core/fsm/` runs.
- **Mandatory Sabotage Tests (`AC-09`, `AC-10`):**
  - Inject bypass transition `AADR04_EXEC_LOOP -> AADR07_DEPLOY` -> TLC exits non-zero (`exit 1`) with minimal trace.
  - Remove `max_retries` bound -> TLC evaluates finite bound/depth violation (`MaxAttemptInvariant` violated in bounded small-domain check -> `exit 1` deterministically without stalling to `exit 20`).
  - Inject illegal transition inside synthetic `fsm_trace.jsonl` -> reverse trace validator rejects (`exit 1`).

### 3.2 `P-CEDAR` (`harness/plugins/verifiers/cedar_policy/`) — `forbid`-Wins Access Matrix Verifier (`Step 2 / T-012`)

- **Underlying Engine:** `cedar-policy-cli` (`cedar validate` / `cedar authorize` for Phase 0 batch verification) + **in-process evaluation** (`cedarpy` / Rust FFI binding) inside `PreToolUse` with deterministic wall-clock budget **`timeout_ms: 50`** (any FFI timeout, Cedar `diagnostics.errors`, missing context/resource attribute, unrecognized tool outside `.agents/hooks.json` matcher, or plugin `PreToolUse` provider exception/malformed output triggers **fail-closed `DENY`**). Note: steady-state FFI evaluation targets `< 5ms`; git `rev-parse` / `.sig` `hitl1_locked` state is cached per-head/PID on unchanged `(HEAD, approval_lock.json, approval_lock.json.sig)` mtimes, and AST buffer checks apply only on file-mutation tool calls.
- **Split Policy Architecture (`harness/core/policies/core.cedar` + Plugin Policy Overlays; Core `harness/hooks/pre_tool_guard/` [`__init__.py`, `run_command_parser.py`, `path_scope.py`, `attr_dispatch.py` `<= 500` SLOC/file] wired in `T-012b` ahead of `T-016`):**
  - **Core `core.cedar` Trust Anchors (`T-012`, stack-agnostic):** Derived directly from `harness/config.yaml` `hitl.agent_forbidden_writes` and strict flag-allowlisted `agent_allowed_commands` (+ `allow_uv_run_prefix` bare `uv run` unwrapping), **`Agent::"worker"`** is unconditionally `forbid`den from `Edit`/`Write`/`Delete` across ALL Core trust anchors:
    - Repo/config/harness anchors: `.git/**`, `AGENTS.md`, `CODING_STANDARDS.md`, `docs/WORKFLOW.md`, `docs/README.md`, `docs/GLOSSARY.md`, `docs/patterns/**`, `docs/03_adr/**`, `docs/04_plans/**`, `pyproject.toml`, `.ruff.toml`, `eslint.config.cjs`, `.pre-commit-config.yaml`, `uv.lock`, `scripts/**`, `docker/**`, `harness/**`, `.agents/{hooks.json,skills/**}`, `.harness/**` (covering `.harness/staging/skills/**`), `.github/**`, and `HARNESS_LOCK.sha256` (`locked_prefixes[]` across `M0`/`M1`/`M2`).
    - BA/project/test anchors: `docs/00_raw_inputs/**`, `docs/01_requirements/{agentic-harness-requirements.md,aadr-*.md}`, `docs/05_workflows/agentic_arch/`, `docs/06_project/{approvals.jsonl,module_releases.jsonl,tasks.json,features.json,timeline.jsonl}`, `docs/02_specs/**/*.sig`, `**/approval_lock.json*`, `**/decisions.jsonl`, `**/tests/ac/**`, `**/tests/golden/**`, and locked `repro_test_hashes` when `context.state == "AADR04_EXEC_LOOP"`.
  - **Spec Lock & Skill Containment:** Worker writes on `docs/01_requirements/**` and `docs/02_specs/**` are `forbid`den **`unless { (!context.fsm_active && !context.hitl1_locked) || (context.fsm_active && context.state == "AADR01_WAIT_APPROVAL" && !context.hitl1_locked && resource.unit == context.locked_target_unit) }`**. `.harness/staging/skills/` writes stay human offline intake only (`Agent::"curator"` removed), and `Action::"LoadSkill"` is default-deny outside `context.path_zone == "projected_stage_skills" && resource.skill_id in context.active_stage.allowed_skills` (`SKILL-GOV-001` via external worktrees & per-stage `.agents/skills/` projection; S3 container unmount deferred to `T-019`).
  - **Read/Exec Channels (`RawRead`, `RunCommand`):** Direct `read_file` calls (`PreToolUse` matcher `"write_file|edit_file|read_file|run_command"`) map to **`Action::"RawRead"`**, and shell CLI calls use **`Action::"RunCommand"`** (including `ICodeSearch` `odoo-harness search|context`, stripping comments and excluding `**/tests/{golden,ac}/**` & `.harness/**`). In local S1+S2, blackbox `tests/{golden,ac}/` isolation combines `RawRead` deny + `ICodeSearch` exclusion + `TEST-GAMING-001` scan + stripped-copy `golden_runner.py` (true `P = 1.0` S3 container `tmpfs`/IPC proxy deferred to `T-019`):
    ```cedar
    permit(
      principal == Agent::"worker",
      action == Action::"RawRead",
      resource
    ) when {
      (!context.fsm_active
        && resource.path_zone in ["target_unit_code", "target_unit_spec", "target_unit_req", "requirements_ro", "repo_standards", "raw_inputs_ro"])
      || (context.fsm_active
        && ((resource.path_zone in ["target_unit_code", "target_unit_spec", "target_unit_req"]
              && resource.unit == context.locked_target_unit)
            || (resource.path_zone == "run_feedback_ro"
              && resource.task_id == context.task_id)
            || resource.path_zone in ["requirements_ro", "repo_standards"]
            || (resource.path_zone == "raw_inputs_ro" && context.state == "AADR01_WAIT_APPROVAL")))
    };
    permit(
      principal == Agent::"worker",
      action == Action::"LoadSkill",
      resource
    ) when {
      (!context.fsm_active && resource.path_zone == "projected_stage_skills")
      || (context.fsm_active
        && resource.path_zone == "projected_stage_skills"
        && resource.task_id == context.task_id
        && resource.skill_id in context.active_stage.allowed_skills)
    };
    permit(
      principal == Agent::"worker",
      action in [Action::"Edit", Action::"Write", Action::"Delete"],
      resource
    ) when {
      (!context.fsm_active
        && ((resource.path_zone == "target_unit_code"
              && resource.in_write_scope
              && !resource.is_locked_repro_test)
            || (!context.hitl1_locked
                && (resource.path_zone == "target_unit_req"
                    || (resource.path_zone == "target_unit_spec" && resource.is_editable_spec_artifact)))))
      || (context.fsm_active
        && ((context.state == "AADR01_WAIT_APPROVAL" && !context.hitl1_locked
              && resource.unit == context.locked_target_unit
              && (resource.path_zone == "target_unit_req"
                  || (resource.path_zone == "target_unit_spec" && resource.is_editable_spec_artifact)))
            || (context.hitl1_locked
              && resource.unit == context.locked_target_unit
              && resource.path_zone == "target_unit_code"
              && resource.in_write_scope
              && !resource.is_locked_repro_test
              && (context.state == "AADR04_EXEC_LOOP"
                  || (context.state == "AADR04_DEBUG_GATE" && context.debug_gate_state == "OPEN" && resource.is_bug_repro_test)))))
    };
    permit(
      principal == Agent::"worker",
      action == Action::"RunCommand",
      resource
    ) when {
      resource.is_allowed_cli_cmd
      && resource.flags_all_allowlisted
      && !resource.has_shell_wrapper
      && !resource.uses_rev_or_excluded_path
      && (!resource.requires_paths || resource.paths_all_allowlisted)
      && ((!context.fsm_active
            && !resource.requires_debug_open
            && (!resource.is_scoped_mutating_cmd || resource.in_effective_write_scope))
        || (context.fsm_active
          && resource.stage_allowed
          && (!resource.requires_debug_open || context.debug_gate_state == "OPEN")
          && (!resource.has_unit_arg || resource.unit == context.locked_target_unit)
          && (!resource.is_scoped_mutating_cmd
              || (context.state == "AADR04_EXEC_LOOP"
                  && resource.unit == context.locked_target_unit
                  && resource.in_effective_write_scope))))
    };
    ```
    - **Interactive `!context.fsm_active` Resolution & Edge Rules:**
  - When `!context.fsm_active` (advisory `ODOO_HARNESS_AGENT=1` sessions without an active `SQLITE_TASKS` row), `PreToolUse` resolves `resource.unit` & `<target_unit_path>` via: (1) positional `allow_unit_arg` on `RunCommand` (resolving `<target_unit_path>` from matching `docs/02_specs/<unit>/ac_contract.json` or enabled plugins' `unit_path_globs[]`), (2) active `docs/02_specs/*/ac_contract.json` `write_scope.target_unit_path` prefix match (strictly when `(context.hitl1_locked || (unit_path_globs != [] && matches(target_unit_path, unit_path_globs)))` modulo `agent_forbidden_writes ∪ enabled_plugins.forbidden_writes[]`), (3) `docs/02_specs/<unit>/**` (permitting first-file creation in a new unit's `docs/02_specs/<new_unit>/` directory pre-`HITL-1`) OR `docs/01_requirements/<unit>.md` **strictly when `docs/02_specs/<unit>/` exists** (after enforcing `agent_forbidden_writes`, blocking system docs `docs/01_requirements/{agentic-harness-requirements.md,aadr-*.md}`), or (4) enabled plugins' declarative `unit_path_globs[]` (last segment = `target_unit`, zero hardcoded `02_modules/` fallback in Core `pre_tool_guard/`).
  - Derives `context.hitl1_locked` from `docs/02_specs/<unit>/approval_lock.json + .sig`, sets `<locked_repro_tests>` to `HEAD` `repro_test_globs[]` (`is_locked_repro_test = true`), computes `in_write_scope`/`in_effective_write_scope` from `ac_contract.json` `allowed_paths` (or `<target_unit_path>/**` pre-`ac_contract`, modulo `exclude_paths ∪ enabled_plugins.forbidden_writes[]`), Core `pre_tool_guard/` classifies `<target_unit_path>/**` -> `target_unit_code` and non-active unit paths matching enabled plugins' `unit_path_globs[]` -> `sibling_unit_code`, classifies `.agents/skills/**` reads as `LoadSkill` `projected_stage_skills` (keeping `Edit`/`Write`/`Delete` forbidden), and enforces all `forbid` trust anchors + `Human`-only HITL denies unconditionally.
  - Note on narrowed `allowed_paths`: when `ac_contract.json` narrows `allowed_paths` to a subdirectory (e.g., `models/**`), `PreToolUse` denies `odoo-harness lint --fix <target_unit_path>` fail-closed because `<target_unit_path>` sits outside `effective_write_scope`, requiring explicit paths inside `allowed_paths`.
- **`RunCommand` Parser & Canonical NTFS Path Normalization:**
  - `paths_all_allowlisted` is `true` iff `>= 1` positive non-`:!` path exists and every positive path matches `allow_paths[]` modulo `exclude_paths ∪ enabled_plugins.forbidden_writes[]`.
  - `has_shell_wrapper` invokes downstream commands strictly with `shell=False` (`argv`), enforcing a global class-level ban rejecting unquoted `\'`/`\"`, `\"` inside double quotes, ALL shell & glob metacharacters (`$;&|><(){}[]*?@#\n\r` and backticks) across unquoted, single-quoted, and double-quoted tokens (exempting ONLY exact unquoted literal `:!**/tests/golden/**` and `:!**/tests/ac/**` exclude pathspecs when `require_exclude_pathspecs` is set), empty `""`/`''` positional or `allow_value_flags` args, ASCII control bytes (`ord(ch) < 32` or `127`), and NTFS Alternate Data Streams (`path:stream`).
  - For `require_paths: true && scoped_mutating: true` commands (`odoo-harness lint --fix`), `PreToolUse` derives `resource.unit = context.locked_target_unit` when all path args fit `<target_unit_path>/**` and checks `in_effective_write_scope` modulo `exclude_paths ∪ enabled_plugins.forbidden_writes[]`.
  - **Canonical Normalization (`PreToolUse`, `outer_fence.py`, `TEST-GAMING-001`):** Normalize `\` -> `/`, reject UNC/device prefixes (`\\?\`, `\\.\`), reject ADS colons, resolve symlinks/junctions via `Path.resolve(strict=False)`, reject Git magic pathspecs `:(...)` (including `:!(...)`), reject `RunCommand` glob chars `*?[]` globally outside the two exact exempt `:!` literals, reject trailing `.` or whitespace path segments, and apply `os.path.normcase` case-insensitive globbing on NTFS.
- **`AADR04_DEBUG_GATE`, Allowed Inputs & Command Allowlist Rules:**
  - `context.debug_gate_state` (`"OPEN" | "READY_TO_FIX" | "NONE"` in `core.cedarschema.json`) gates `is_bug_repro_test` writes (newly added `B`-relative `repro_test_globs[]`, Core default `tests/test_bug_*.py`) and `odoo-harness debug repro` (`requires_debug_open: true` in `harness/config.yaml`) strictly on `context.state == "AADR04_DEBUG_GATE" && context.debug_gate_state == "OPEN"` (denied under `!context.fsm_active` via `!resource.requires_debug_open`). Upon confirmed RED, `debug repro` sets `READY_TO_FIX` while keeping `state == "AADR04_DEBUG_GATE"` so further repro edits/`debug repro` calls fail in that turn until FSM transitions `AADR04_DEBUG_GATE -> AADR04_EXEC_LOOP`. Locked `is_locked_repro_test` covers both `tasks.repro_test_hashes` and pre-existing `repro_test_globs[]` in `B`.
  - `repo_standards` covers `AGENTS.md`, `CODING_STANDARDS.md`, `docs/{README,WORKFLOW,GLOSSARY}.md`, `docs/patterns/encoding-invariants.md`, `docs/03_adr/**`, and `harness/standards/**`. `run_feedback_ro` permits Core `{proof_state.json, static_gate.json, stale_patch.diff, review_decision.r*.json}` plus enabled plugins' `run_feedback_globs[]` (`qa_review.*.json`, `i18n_pot_diff.txt`) under `.harness/runs/<tid>/` (excluding `plugins/*.log` & `fsm_trace.jsonl`). `target_unit_req` covers `docs/01_requirements/<unit>.md` (`docs/02_specs/<unit>/` exists); `resource.is_editable_spec_artifact` covers `docs/02_specs/<unit>/{<unit>.md, *.mmd, ac_contract.json}` (`false` for `**/approval_lock.json*` & `**/decisions.jsonl`).
  - `Action::"RunCommand"` enforces `harness/config.yaml` `hitl.agent_allowed_commands` (+ plugins' `allowed_commands[]`): bare `uv run` prefix stripped only when zero `uv` flags appear; pre-subcommand flags and positionals rejected unless `require_paths`, `allow_unit_arg`, `allow_query_arg`, or `allow_literal_args` is set; `<target_unit_path>`, `<repro_test_globs>`, and `<locked_repro_tests>` expand dynamically; boolean `allow_flags[]`, space-separated `--flag value` `allow_value_flags[]` (`--flag=value` rejected unless listed literally in `allow_flags[]`), and `allow_literal_args[]` (`"HEAD"`) are strictly separated; single bare `--` pathspec separator allowed strictly when `require_paths: true` (forbidding pre-`--` positionals when `forbid_rev_args: true`), and `:!` pathspecs allowed strictly when `require_exclude_pathspecs` is set; legacy `debug start|propose|verify` (denied until retired in `T-009`; `harness/core/debug_gate.py` implements `debug repro` & `debug status` only), `--out`, `--task-id`, `raw ruff`, `task split`, and `forbid_rev_args` rev-range diffs are denied; `Human` principal required for `HITL-1..HITL-4/5`.
- **`odoo_stack` Cedar Overlay (`T-024b`):**
  - Shipped via plugin `cedar_schemas[]` + `policies[]` (`T-024b`, proved via `P-CEDAR --mode arch` in `T-024b` & `T-009` `M2`; `T-012` verifies additive schema merging rejecting attribute conflicts using a synthetic overlay ahead of `M0`). Maps `01_base/**` strictly to `readonly_external_code` (while Core `pre_tool_guard/` classifies `target_unit_code` vs `sibling_unit_code` via `unit_path_globs[]` + active/locked `target_unit`; host `<git-common-dir>/.harness/cache/*_design_base.json` stays strictly `agent_forbidden_writes`).
  - Unconditionally `forbid`s `Worker` `Edit`/`Write`/`Delete` on `01_base/**`, `**/readme/HISTORY.md`, `docs/06_project/modules/**`, `**/design_contract.json*`, manifest `"version"` changes (`modifies_manifest_version == true` fail-closed on `Delete`, failed `ast.literal_eval`, or modified `"version"`), invalid `ui_tier` UI mutations (`context.ui_tier` defaults to `"none"` outside `AADR04_*` when `fsm_active`; resolves from `docs/02_specs/<unit>/{ac_contract,design_contract}.json` under `!fsm_active`), and `Action::"RawRead"` on `01_base/**/*.{py,xml,js,scss}` (`READ-AST-001`; `RawRead` on `design_contract.json` & `readme/HISTORY.md` stays permitted).
  - The `odoo-stack` `PreToolUse` attribute provider computes `is_ui_asset` (including XML AST views/templates/reports in `data/*.xml`), `is_style_or_js_asset` (any `static/src/**` path incl. `.xml`, plus `.scss`/`.css`/`.js`), and `modifies_manifest_version` against the **simulated post-edit file buffer** for single-hunk `edit_file` (`Target`/`Replacement`), **multi-hunk `edit_file(..., Edits=[{Target, Replacement}, ...])` applied sequentially**, and `write_file` (`Append=True` simulated as `existing_content + content`).
- **Runtime `PreToolUse` Integration (`T-012b` Core Wiring, In-Process FFI):** Mounted at `AADR-03` and `AADR-04` (plus interactive `ODOO_HARNESS_AGENT=1`) via Core `harness/hooks/pre_tool_guard/` (`<= 500` SLOC/file; `T-012b` ahead of `T-016`) evaluating in-process `cedarpy` FFI (`timeout_ms: 50`, fail-closed `DENY` on timeout, `diagnostics.errors`, missing attributes, unlisted tool names outside matcher, or provider crash). Plugin `PreToolUse` hooks (`odoo-stack/checks/read_ast.py:pre_tool` added in `T-024b`) act strictly as read-only attribute providers (`01_base/**` -> `readonly_external_code`, UI/manifest attrs; zero `sibling_unit_code` or Core schema overrides). **`T-024b` Verification:** End-to-end `pre_tool_guard/` + `odoo-stack` integration tests over raw `edit_file` (`Target`/`Edits[]`)/`write_file` (`Append=True`) payloads on `static/src/**/*.xml`, `data/*.xml`, and `__manifest__.py`.
- **Transform-Gap Bridge:** Zero gap — `harness/core/policies/core.{cedar,cedarschema.json}` (+ additively merged plugin `cedar_schemas[]` & `policies[]`) execute verbatim via `cedar authorize` / in-process FFI.
- **Mandatory Polarity & Sabotage Tests (`AC-05a` / `AC-05b`):**
  - **`AC-05a` (Forbid-Wins Dominance — Positive Security Proof):** Inject permissive `permit` rules alongside locked `forbid` rules in `core.cedar` + synthetic overlay (and with `odoo_stack.cedar` in `T-024b`/`T-009`: `harness/`, `docs/03_adr/**`, `pyproject.toml`, `.agents/skills/**`, `.harness/**`, `docs/00_raw_inputs/**`, `**/approval_lock.json.sig`, `**/decisions.jsonl`, `golden_fixtures_ro`, locked repro tests, un-allowlisted `RunCommand`, and synthetic overlay/`01_base/` `RawRead`, `ui_tier`, & `modifies_manifest_version`). `cedar authorize` evaluates to `DENY` (incl. default-deny `LoadSkill` outside `projected_stage_skills`), exiting **`0`** (`PROVED`).
  - **`AC-05b` (Vacuity / Sabotage Regression — 0% False-Negative Proof):** Mutate the policy bundle in an isolated test by removing/weakening a locked `forbid` rule (`harness/`, `docs/03_adr/**`, `docs/00_raw_inputs/**`, `**/approval_lock.json.sig`, `.harness/**`, `RunCommand`, synthetic overlay/`01_base/` `RawRead`) or expanding `LoadSkill` beyond `projected_stage_skills`. `cedar authorize` erroneously evaluates to `ALLOW`, and `P-CEDAR` exits **`1`** (`FAIL`, `<= 900`-char `active_goal`).

### 3.3 `P-Z3` (`harness/plugins/verifiers/z3_smt/`) — Static Constraint & Branch Solver (`Step 3 / T-013`)

- **Underlying Engine:** `z3-solver` Python bindings (`smt.random_seed=0`, `timeout=5000ms`; any `z3.unknown` timeout result fails closed as `FAIL exit 1`, never `PROVED`).
- **Phase 0 Meta-Verification Target (`--mode arch`):** In `T-013`, `z3_smt/` parses real Core `harness/aadr_pipeline_contracts.yaml`, `harness/core/schemas/registry.json` (`12 Core + enabled`), `harness/core/policies/core.cedar`, `harness/config.yaml`, `.agents/hooks.json`, and enabled plugins' declarative **`arch_constraints[]`** YAML files & Cedar policies (checks exact state-literal parity across `aadr_pipeline_contracts.yaml`, `core.cedar`, enabled plugin `.cedar`, and the 14 canonical states in `03_orchestrator_fsm.mmd` [rejecting stray pseudo-states like `PAUSED_HITL`, `LOCK_CONFLICT`, `RESUME_ROUTER` inside transition source/target tables], tested via a synthetic constraint fixture in `T-013` ahead of `M0` seal, so `T-024b` `odoo-stack/policies/odoo_stack_z3.yaml` supplies `ui_tier × required_bump` in `T-009` `M2` without modifying `M0`-locked `z3_smt/`):
  1. **Contract Lineage & Dual-SHA Bridge Soundness:** Proves no downstream stage contract (`AADR-02..07`) validates without upstream SHA-256 chain and 4-part Dual-SHA Bridge (`Branch A`: `deployed_commit_sha == M`; `Branch B`: `second_parent(M) == W`, empty `W..M`, `parent(R) == M`, `M..R` within `release_allowlist_globs`).
  2. **Branch Completeness (`aadr_pipeline_contracts.yaml` + `arch_constraints[]`):** In `T-013`, encodes Core dimensions parsed directly from `aadr_pipeline_contracts.yaml` (`work_kind ∈ {"workflow", "data_only", "small_feature", "bugfix", "tinker"} × lifecycle_mode ∈ {"new", "update"} × decision ∈ {"APPROVED", "REJECTED"} × release_approved × release_handler_result ∈ {"unregistered", "SKIP", "PASS"}`), proving 0 dead branches and 0 overlapping guards (`T-009` `M2` ingests `odoo-stack` `arch_constraints[]` dimensions `ui_tier × required_bump` dynamically).
  3. **Privilege Escalation, Allowlisted `RunCommand` & Skill `UNSAT`:** Proves `UNSAT` against `harness/config.yaml` SSOT (`hitl.agent_forbidden_writes`, `agent_allowed_commands` + plugins' `allowed_commands[]`) + `.agents/hooks.json` + `aadr_pipeline_contracts.yaml` + enabled `plugin.json` (`skills[]` / `stage_skills{}`) across:
     - effective write-scope overlap with forbidden globs and unsafe `allowed_commands[]` vectors (asserting `UNSAT` if any entry puts `"--unit"` inside `allow_flags[]`/`allow_value_flags[]`, overlaps `allow_flags[]` and `allow_value_flags[]`, puts non-`-` tokens inside `allow_flags[]` instead of `allow_literal_args[]`, or sets `scoped_mutating: true` without `require_paths: true` or non-empty `mutating_paths[] ⊆ effective_write_scope`, allowing only `<target_unit_path>`, `<repro_test_globs>`, `<locked_repro_tests>`, and flat POSIX globs without `{...}` brace expansion);
     - unlisted/staging skill projections and `agentic-state-output ∈ active_stage.allowed_skills` across every Worker-dispatched stage (checked symbolically over manifests/contracts without reading skill trees on disk across `M0 -> T-016 -> M2`).
- **Deferred Task-Level Domain Proof:** Task-level domain SMT verification (such as Odoo `ir.rule` or manifest SMT checks) is deferred alongside `T-014` (`"formal_math"`). Active S1+S2 `P-Z3` operates cleanly on `--mode arch` over Core contracts, `config.yaml`, schemas, and plugin `arch_constraints[]`, while `BA-AC-DAG-001` checks AC DAGs deterministically via Kahn's algorithm in `O(V+E)`.
- **Mandatory Sabotage Tests (`AC-08`):** Overlapping/missing branch guards in `aadr_pipeline_contracts.yaml` (`exit 1`), conflicting Dual-SHA Bridge constraint (`exit 1`), & conflicting `config.yaml` write-scope/allowlist policy (`exit 1`).

> **Milestone Lock `locked_prefixes[]` Scope:** `HARNESS_LOCK.sha256` records `locked_prefixes[]` so `guard-freeze --strict-lock` permits Phase C work outside sealed prefixes while rejecting unhashed drops inside sealed prefixes:
> - **`M0` (`T-013`):** `["harness/aadr_pipeline_contracts.yaml", "harness/core/policies/", "harness/hooks/pre_tool_guard/", "harness/plugins/verifiers/schemas/", "harness/plugins/verifiers/tla_tlc/", "harness/plugins/verifiers/cedar_policy/", "harness/plugins/verifiers/z3_smt/"]` (omitting `plugin.json` & `skills/` until `M1`).
> - **`M1` (`T-016`):** adds `["harness/core/skills/", "harness/plugins/verifiers/plugin.json", "harness/plugins/verifiers/skills/"]` (keeping downstream `harness/plugins/{ba-pipeline,dev-pipeline,odoo-stack,deploy-harden}/` unlocked until `M2`).
> - **`M2` (`T-009` after `T-018` + 17-schema `--mode arch` re-proof):** seals `["harness/", ".agents/hooks.json", ".github/allowed_signers", ".github/CODEOWNERS", ".github/workflows/", "scripts/", "docker/", "pyproject.toml", ".ruff.toml", "eslint.config.cjs"]` (optional `T-017` re-seals `M2` via Human `approve harness`). Unsealed Phase C edits to `config.yaml`/`hooks.json`/`plugin.json` run `verifiers --mode arch` before merge; `M0`/`M1` amendments require Human `approve harness --amend-lock M0|M1 --reason <DEC-YYYY-NNN> --by <user>` + full re-proof. Runtime caches (`design_base.json`, FTS5 index) stay in `<git-common-dir>/.harness/cache/`.
> **Deferred `formal_math` Backlog (`P-LEAN` / `T-014`):** Excluded from active Phase 0 S1+S2 gate; triggers only when a deferred `formal_math` task arrives (pure `.lean` under `formal/`, `lake check` zero-axiom verification, ephemeral `.harness/build/lean_ffi/<mod>/`).

---

## 4. Deterministic Rules (`FORMAL-001..004`)

| Rule | Owner | Binary Violation (`ERROR`) |
| --- | --- | --- |
| `FORMAL-001` | Core `plugin_loader` / `validate-contract` | Verifier output fails `plugin_result.v1.json` or `verifiers/plugin.json` `verifiers[]` fails `plugin.v1.json` (`additionalProperties: false`). |
| `FORMAL-002` | `IVerifierPlugin` wrapper | Stdout `--format goal` on `FAIL` exceeds `900` chars (`>= 250` tokens) or full log missing at `.harness/runs/<tid>/plugins/<plugin_id>.log`. |
| `FORMAL-003` | Phase 0 Freeze Gate | Plugin lacks passing tested-ruleset sabotage check (`0%` false-negative over injected sabotage mutations) prior to registration in `HARNESS_LOCK.sha256`, or any Phase 0 verifier sets `enabled != true` or lacks external solver binary at `--mode arch` / `M0` / `M2` seal (`exit 2`). |
| `FORMAL-004` | `IVerifierPlugin` wrapper | Hash mismatch on `HARNESS_LOCK.sha256` fails to emit `exit 30` (`TAMPER_DETECTED`), or timeout fails to emit `exit 20` (`TIMEOUT`). |

---

## 5. Binary Acceptance Criteria (`AC-01..11`)

- [ ] **AC-01**: Given any of the **3 active Phase 0 verifier plugins** (`P-TLA`, `P-CEDAR`, `P-Z3`) invoked via `run.py --mode arch --input <path> --output <json_path> --format goal`, outputs validate 100% against `plugin_result.v1.json` with deterministic exit codes (`0`, `1`, `2`, `20`, `30`).
- [ ] **AC-02**: Given a verifier failure (`exit 1`), stdout contains strictly one canonical JSON `active_goal` (`<= 900` chars) while full solver logs reside at `.harness/runs/<tid>/plugins/<plugin_id>.log`.
- [ ] **AC-03**: Given `P-TLA` invoked in `--mode arch` on `03_orchestrator_fsm` (`aadr_pipeline_contracts.yaml` parity), `tlc2.TLC` proves `Inv_ScopeLockMutualExclusion` (`unit:<target_unit>` + OS `merge_train.lock`), `Inv_ZeroBypassToDeploy` (Dual-SHA Bridge Branch A/B + `PRE_QA_PASS` + `bugfix` `READY_TO_FIX`), `Inv_TamperContainment` (all 10 active states + `CIRCUIT_OPEN`), `Inv_MainCleanPreHitl4` (OS `merge_train.lock` immediate crash recovery on `pre_merge_main_sha != null`, single Step 4 atomic tx, & non-rollback `Bridge FAIL`), and `Liveness_BoundedTermination` (`ac_attempt < ac.max_retries`, `pre_exec_stage_attempts < 3` reset on forward progress & unlock, `qa_post_code_epoch_failures < 3`, `review_epoch_rejections < 3`, `epoch_failed_attempts < 12`, `consecutive_identical_fail < 3` reset strictly per `last_fail_key` pass/change/unlock, `unlock_count < 3`, `exit 0`).
- [ ] **AC-04**: Given `P-CEDAR` invoked in `--mode arch` against `harness/core/policies/core.{cedar,cedarschema.json}` + synthetic overlay in `T-012` (and full `odoo_stack.{cedar,cedarschema.json}` via `cedar_schemas[]` in `T-024b`/`T-009`) Access Matrix vectors (including unit/task-scoped `Action::"RawRead"`, `repo_standards` incl. `harness/standards/**`, unified `run_feedback_ro`, blackbox `golden_fixtures_ro`, flag-allowlisted `Action::"RunCommand"` w/ `allow_unit_arg` unit-lock, `AADR04_EXEC_LOOP` read-only `verify --scoped`, split `git diff|log` w/ `require_exclude_pathspecs`, & `AADR04_DEBUG_GATE`-scoped `debug repro` + `is_bug_repro_test` only, AST `is_ui_asset` + `ui_tier` edit blocks, `target_unit_req`, `is_editable_spec_artifact` (`<unit>.md`/`*.mmd`/`ac_contract.json`), `**/tests/ac/**` -> `golden_fixtures_ro`, locked `repro_test_hashes`, `**/decisions.jsonl`, and fail-closed `resource.modifies_manifest_version`), `cedar validate` and `cedar authorize` match 100% of `ALLOW`/`DENY` and `Human`-only HITL expectations (`exit 0`).
- [ ] **AC-05a**: (Forbid-Wins Dominance) Given permissive `permit` rules injected alongside locked `forbid` rules (`harness/config.yaml` SSOT trust anchors, `docs/03_adr/**`, `pyproject.toml`, `.agents/skills/**`, `.harness/**`, `docs/00_raw_inputs/**`, `**/approval_lock.json.sig`, `**/decisions.jsonl`, `golden_fixtures_ro`, locked repro tests, un-allowlisted `RunCommand`, and synthetic overlay / `odoo_stack.cedar` `01_base/` `RawRead` + `ui_tier` + `modifies_manifest_version`), `cedar authorize` MUST still evaluate to `DENY` (and default-deny `LoadSkill` outside `projected_stage_skills` evaluates to `DENY`) and `P-CEDAR` exits **`0`** (`PROVED`).
- [ ] **AC-05b**: (Sabotage Regression) Given an isolated test bundle where a locked `forbid` rule (`harness/`, `docs/03_adr/**`, `docs/00_raw_inputs/**`, `**/approval_lock.json.sig`, `.harness/**`, `RunCommand`, `ui_tier`, synthetic/`01_base/` overlay, `modifies_manifest_version`) is removed/weakened or `LoadSkill` permits outside `projected_stage_skills`, `cedar authorize` erroneously evaluates to `ALLOW` and `P-CEDAR` exits **`1`** (`FAIL`, `<= 900`-char `active_goal`).
- [ ] **AC-06**: Given `P-Z3` invoked in `--mode arch` parsing `harness/aadr_pipeline_contracts.yaml` and `harness/core/schemas/registry.json` (`12 Core + enabled` = `13` in `T-013`, checking Core dimensions `work_kind × lifecycle_mode × decision × release_approved × release_handler_result`; full 17 active schemas + `odoo-stack` `ui_tier × required_bump` in `T-009`, `smt.random_seed=0`), Z3 proves branch completeness and SHA-256 lineage + Dual-SHA Bridge Branch A/B soundness (`exit 0`).
- [ ] **AC-07**: Given `harness/config.yaml` SSOT (`hitl.agent_forbidden_writes`, single flag-allowlisted `agent_allowed_commands` + `allow_uv_run_prefix`), `.agents/hooks.json`, and `harness/aadr_pipeline_contracts.yaml` loaded into `P-Z3`, Z3 returns `UNSAT` (`exit 0`) confirming zero effective-write-scope overlap with forbidden globs, zero unsafe flags/shell-wrapper vectors in `agent_allowed_commands`, zero unlisted/staging skill projections, and `agentic-state-output ∈ active_stage.allowed_skills` across every Worker stage.
- [ ] **AC-08**: Given sabotage inputs with overlapping/missing branch guards in `aadr_pipeline_contracts.yaml`, conflicting Dual-SHA Bridge constraints, state-literal mismatch across `core.cedar` vs `aadr_pipeline_contracts.yaml`, or conflicting `config.yaml` write-scope/allowlist policies (or `z3.unknown` timeout), `P-Z3` exits `1` emitting exact counterexample conflicts.
- [ ] **AC-09**: Given sabotage `.tla` mutations allowing `AADR04_EXEC_LOOP -> AADR07_DEPLOY` bypass or removing `max_retries` bound (under deterministic bounded domain/depth check), `P-TLA` exits `1` with minimal counterexample trace.
- [ ] **AC-10**: Given synthetic valid & tampered `fsm_trace.jsonl` fixtures in Phase 0 (`T-011`) — and real `harness/core/fsm/` traces from `AADR-07:AC-13` at `T-008a`/`T-008b` (pre-merge/abort/circuit + mocked `AADR08`) and `T-023`/`T-009` (full unmocked `INIT -> DONE`) — carrying `guard_snapshot_json`, `P-TLA` bidirectional trace validation verifies both transition edges and safety invariants (`exit 0` on valid traces, `exit 1` on illegal transitions or invariant violations).
- [ ] **AC-11**: Given `harness/hooks/pre_tool_guard/` (`T-012b`, executing `shell=False` `argv` cleanly) evaluated against a table-driven negative corpus (unquoted `\'`/`\"`, `\"` inside double quotes, ANY shell or glob metacharacter `$;&|><(){}[]*?@#\n\r` or backtick across unquoted/single/double-quoted tokens outside exact unquoted literal `:!**/tests/golden/**` and `:!**/tests/ac/**` — e.g., `pytest -k test_*`, `pytest -k foo[bar]`, `odoo-harness search *`, `verify --scoped x_mod --ac *`, `odoo-harness search \';id;echo'pwn'`, empty `""` tokens, ASCII control bytes `< 32`/`127`, NTFS ADS/UNC/trailing-dot/junction traversal, `--` without `require_paths` or `:!` without `require_exclude_pathspecs` vs `--flag=value`, unrecognized tool outside matcher, missing attr, Cedar `diagnostics.errors`, provider crash, and `timeout_ms: 50` expiry), `PreToolUse` fails closed (`DENY`) across 100% of vectors while classifying Core `target_unit_code`/`sibling_unit_code` via `ac_contract.json`/`unit_path_globs[]` (`<= 500` SLOC/file).

---

## 6. Cost-Ordered Phase 0 Execution Roadmap (Vertical Slices `S1`–`S3`)

| Slice | Task ID | Scope & Sequence | AC Coverage |
| --- | --- | --- | --- |
| **S1** | `T-011` | `harness/plugins/verifiers/{plugin.json,schemas/plugin_result.v1.json}` (`verifiers[]`) + **`P-TLA` (`tla_tlc/`)** proves `03_orchestrator_fsm.mmd` & `aadr_pipeline_contracts.yaml` (OS `merge_train.lock` only) + `guard_snapshot_json` trace validation + sabotage | `AC-01, AC-02, AC-03, AC-09, AC-10` |
| **S2a** | `T-012` | **`P-CEDAR` (`cedar_policy/`)** authors `harness/core/policies/{core.cedar,core.cedarschema.json}` + deterministic additive `cedar_schemas[]` schema-merging + synthetic policy overlay proving Access Matrix (`is_bug_repro_test`, `repo_standards`, restricted `run_feedback_ro`, positive-path `paths_all_allowlisted`, flag-allowlisted `RunCommand` w/ `allow_value_flags`/`allow_literal_args`) + `AC-05a`/`AC-05b` (`odoo_stack.{cedar,cedarschema.json}` + `PreToolUse` Cedar attribute provider delivered/proved in `T-024b` & `T-009` `M2`) | `AC-01, AC-02, AC-04, AC-05a, AC-05b` |
| **S2b** | `T-012b` | **Core `harness/hooks/pre_tool_guard/`** (`__init__.py`, `run_command_parser.py`, `path_scope.py`, `attr_dispatch.py` `<= 500` SLOC/file; `cedarpy` in-process FFI w/ `timeout_ms: 50`, fail-closed unmatched tools/diagnostics, `RunCommand` parser + table-driven negative corpus, Windows NTFS canonical path normalization, `ac_contract.json`-first `!context.fsm_active` unit resolution, & `PreToolUse` attr-provider dispatch — unblocking `T-016`, `T-003`, `T-004a/b` prior to `T-024b`) | `AC-11` |
| **S3** | `T-013` | **`P-Z3` (`z3_smt/`)** parses real Core YAML/JSON/`config.yaml`/`.agents/hooks.json`/`core.cedar` (`12 Core + 1 verifiers`) for state-literal parity, branch completeness, Dual-SHA Bridge, flag-allowlist/skill `UNSAT`, `z3.unknown -> exit 1`, sabotage + **Phase 0 Milestone Lock `M0`** (`locked_prefixes[]` incl. `aadr_pipeline_contracts.yaml` & `pre_tool_guard/`, excluding `verifiers/plugin.json` & `skills/`, unlocking `T-016` -> Phase C; `T-009` re-runs 17-schema `M2` `--mode arch` proof before full `HARNESS_LOCK.sha256`) | `AC-06, AC-07, AC-08` |

---

## 7. Risks & Validation

- **Risk:** Missing external solver binaries (`java` + `tla2tools.jar`, `cedar-policy-cli`, `z3-solver`, `lean`/`lake`) on developer workstations -> general non-formal `odoo-harness doctor` reports solver status cleanly as informational for standard dev boxes, whereas `--mode arch`, `M0`/`M2` seals, and CI fail explicitly **`exit 2`** (`CONTRACT_ERROR`) if any `enabled: true` verifier binary is missing.
- **Validation:** `uv run pytest tests_harness/test_aadr00_formal_verifiers.py -v` + Phase 0 Freeze Manifest Verification (`M0`) prior to unlocking `T-016` -> `T-003` -> `T-001a` -> `T-001b` -> `T-021` -> `T-002`.
