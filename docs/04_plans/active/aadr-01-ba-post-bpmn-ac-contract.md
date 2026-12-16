# Execution Plan & Spec: AADR-01 BA Post-BPMN Intake, AC Contract & HITL-1 Freeze

- **Module / Target**: `harness/plugins/ba-pipeline/` (`kind: "ba"`, `depends_on: []` — isolated stack-agnostic BA plugin layer for `AADR-01`)
- **Risk Tier**: `T2` (precondition gate for downstream execution, stack plugins, and `HITL-1:spec` immutability lock)
- **Authoritative Spec / ADR**: [`docs/01_requirements/agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md), [`ADR-0003`](../../03_adr/ADR-0003-aadr-01-ba-post-bpmn-ac-contract.md)
- **Handoff Gate**: 0 Open Questions; Phase C execution begins once Human approves `ADR-0003` (`Accepted`) and this spec.

> Placed under `docs/04_plans/active/` because this specifies a Harness component (avoiding `STATE-FEAT-003` in `docs/02_specs/`).

## Outcome

1. BA intake accepts only finalized **post-BPMN** inputs from `docs/00_raw_inputs/` (READ-ONLY) to normalize into a Requirement (`docs/01_requirements/<target_unit>.md`) and Spec + Diagrams (`docs/02_specs/<target_unit>/`). On `update` / CR iterations, `ba-brd` and `ba-cr` preserve superseded rules inline with date and source provenance (`BA-SUPERSEDE`) and block unresolved stakeholder contradictions via `[OQ-XX]`.
2. Every task emits a valid `docs/02_specs/<target_unit>/ac_contract.json` matching JSON Schema Draft 2020-12 (`additionalProperties: false`), with an acyclic `acceptance_criteria[]` DAG (`max_retries` bounded `1..3`) and unified metadata (`target_unit`, `work_kind`, `lifecycle_mode`, `feature_id`, verified `BA-SCOPE-001`; task-level formal fields remain deferred to `T-014`).
3. At `HITL-1:spec`, Human runs `odoo-harness approve spec <target_unit> [--tid <tid>] --by <github_user>` (resolving the active task worktree automatically via `--tid <tid>` or `SQLITE_SCOPE_LOCKS` `unit:<unit>`) to emit `docs/02_specs/<target_unit>/approval_lock.json` (+ detached SSH signature `docs/02_specs/<target_unit>/approval_lock.json.sig`, retiring/absorbing legacy `APPROVED.lock`) sealing SHA-256 digests of `spec.md`, `.mmd`, `ac_contract.json`, `qa_pre_tdd_sha256` (`string | null`: `null` strictly when no `"QAReview"` hook is registered (`!has_hook("QAReview")`), mandatory non-null SHA-256 of `qa_review.pre_tdd.r<N>.json` across all `work_kind` values when `has_hook("QAReview")`), and `tests/golden/` (executed **before** `AADR-02`, with zero circular dependencies). Note: on `lifecycle_mode == "update"` tasks, Trusted Kernel `INIT` (`fsm start`) deletes any stale inherited `approval_lock.json*` (`task_id != active_task.task_id`) inside the new task worktree ahead of `AADR01_WAIT_APPROVAL`.

## Scope & Non-Goals

- **In scope**: `ac_contract.v1.json` & `approval_lock.v1.json` schemas, AC DAG cycle detection (Kahn topological sort), `tests/golden/` lock verification, and `check-ba` / `check-ac` / `approve spec` integration.
- **Non-goals**: Pre-BPMN discovery or drawing raw BPMN; auto-generating golden fixtures without human sign-off.

---

## 1. File Layout (Isolated `ba-pipeline` Plugin Layer)

```text
docs/00_raw_inputs/                     # READ-ONLY: Post-BPMN / To-Be process inputs
docs/01_requirements/<unit>.md          # Normalized requirement (0 open questions)
docs/02_specs/<unit>/
├── <unit>.md                           # Spec + Given/When/Then ACs
├── flow.mmd | state.mmd | erd.mmd      # Required per work_kind (workflow/data_only/...)
├── ac_contract.json                    # Generic AC, ui_probe & write_scope contract (+ stack_extensions)
├── approval_lock.json                  # Signed SHA-256 lock (HITL-1:spec; absorbs APPROVED.lock)
└── approval_lock.json.sig              # Detached SSH signature (Git-tracked, immutable to workers)
<target_unit_path>/tests/ac/            # Optional human-locked blackbox harness tests (hashed by HITL-1; ORM tests executed by stack VerifyFull or pure-Python Core fallback)
<target_unit_path>/tests/golden/        # Immutable golden fixtures locked at HITL-1 (enforced by TEST-GAMING-003)

harness/
├── core/schemas/
│   ├── ac_contract.v1.json             # Generic core + namespaced stack_extensions (Core SSOT)
│   └── approval_lock.v1.json           # Core SSOT
└── plugins/ba-pipeline/                # Zero stack imports; depends_on: []
    ├── plugin.json                     # kind: "ba", hook_handlers AADR-01 (priority 10), cli_commands [check-ba, check-ac]
    ├── skills/{ba-brd,ba-gap,ba-cr,ba-ask,ba-activity-swimlane}/
    ├── scripts/{ba_diagram_gate.py,ac_lint.py}
    └── templates/{flow.mmd,state.mmd,erd.mmd}
```

## 2. CLI Contract

| Command | Operator | Behavior |
| --- | --- | --- |
| `uv run odoo-harness check-ba <module> [--require-lock] [--json]` | Agent / CI | Executes all registered `(priority, plugin_id)`-ordered `hook_handlers["AADR-01"]` (`priority: 10` `ba-pipeline` → `priority: 20` `odoo-stack`, matching `validate-contract --stage AADR-01` identically so `BA-ENUM-001` & `BA-DEP-001` are never bypassed; `ba-pipeline`'s `check-ba` CLI entrypoint invokes Core `plugin_loader`'s ordered `hook_handlers["AADR-01"]` dispatcher directly rather than importing `odoo-stack`). Checks `BA-OQ-001` (0 open-question markers), required `.mmd` files per `work_kind`, Mermaid syntax, and `ac_contract.json` schema + DAG acyclicity; with `--require-lock` (used by `validate-contract --stage AADR-01`), exits `10` (`PAUSED_HITL`) if `approval_lock.json` is absent while always checking `BA-LOCK-002` (`exit 1`) whenever `approval_lock.json*` is present (`INIT` strips inherited `T_prev` locks on `update` tasks so pre-`HITL-1` `check-ba` succeeds cleanly without `--require-lock`). |
| `uv run odoo-harness check-ac <module> [--json]` | Agent / CI | Validates `Given/When/Then` structure, named actors, negative security ACs, and 1-to-1 mapping with `ac_contract.json`; when `qa_review.pre_tdd` requires edge-case ACs, `adversarial-review` emits `status: "BLOCKED"` (`blocking_count >= 1`, `qa_edge_cases_checked: false`) on `r<N>` so the author updates `ac_contract.json` and runs `r<N+1>` `PASS` (which signs exact byte-identical `qa_review.ac_contract_sha256 == sha256(ac_contract.json)` and lists added IDs in `edge_cases_added` verified by `check-ac`). |
| `uv run odoo-harness approve spec <unit> [--tid <tid>] --by <github_user>` | **Human Only** (`HITL-1:spec`) | Resolves active worktree via `--tid` / `SQLITE_SCOPE_LOCKS` (`unit:<unit>` -> `worktree_path`), signs detached `approval_lock.json` + `.sig` (`odoo-harness-spec`, absorbing `APPROVED.lock`, bound to `active_task.task_id`), sealing `spec.md`, `.mmd`, `ac_contract.json`, `qa_pre_tdd_sha256`, `tests/golden/`, optional `tests/ac/`, and `docs/01_requirements/` (per `hitl.hash_requirements_md`). Never mutated by `HITL-2`. |

- **`HITL-1` Lock & Stage 1 / Stage 2 Parity Rules:**
  - `qa_pre_tdd_sha256` (`string | null`): null strictly when `!has_hook("QAReview")`; when `has_hook("QAReview")`, mandatory non-null SHA-256 of `max(r<N>)` `qa_review.pre_tdd.r<N>.json` (`harness/core/schemas/qa_review.v1.json`) with `status: "PASS"`, `blocking_count: 0`, `qa_edge_cases_checked: true`, exact `ac_contract_sha256 == sha256(ac_contract.json)`, `spec_bundle_sha256`, and all `edge_cases_added` IDs present in `ac_contract.json`.
  - Stage 1 CI (`premerge`) verifies `approval_lock.json`, `.sig`, Git-tracked hashes, and `qa_pre_tdd_sha256` format; Stage 2 / `cd-deploy.yml` additionally verifies `sha256(max(r<N>) qa_review.pre_tdd.r<N>.json) == qa_pre_tdd_sha256`.
  - On `fsm resume` inside `AADR01_WAIT_APPROVAL`, Core skips re-invoking `"QAReview"` iff `max(r<N>)` already passed on identical `ac_contract_sha256` & `spec_bundle_sha256` without a `locked_spec_conflict` rebase invalidating BA/golden inputs.

Exit codes: `0` PASS, `1` BA/AC/DAG violation, `2` JSON/schema parse error, `10` `PAUSED_HITL` (missing `approval_lock.json`).

## 3. Data Contracts (JSON Schema Draft 2020-12, `additionalProperties: false`)

### 3.1 `harness/core/schemas/ac_contract.v1.json` (Core SSOT + Namespaced `stack_extensions`)
```json
{
  "schema_version": 1,
  "task_id": "T-101",
  "feature_id": "FEAT-SALE-01",
  "target_unit": "sale_custom_x",
  "work_kind": "workflow",
  "lifecycle_mode": "new",
  "raw_inputs": ["docs/00_raw_inputs/order_workflow.md"],
  "ui_probe": {
    "mode": "single_ui",
    "entry_target": "sale_custom_x.action_sale_custom_x"
  },
  "diagrams": {
    "flow": "docs/02_specs/sale_custom_x/flow.mmd",
    "state": "docs/02_specs/sale_custom_x/state.mmd",
    "erd": "docs/02_specs/sale_custom_x/erd.mmd"
  }, // properties nullable (string | null) or optional when required_diagrams_by_kind[work_kind] == []
  "write_scope": {
    "target_unit_path": "02_modules/custom/sale_custom_x",
    "allowed_paths": ["02_modules/custom/sale_custom_x/**"]
  },
  "acceptance_criteria": [
    {
      "ac_id": "AC-01",
      "type": "golden_fixture",
      "depends_on": [],
      "test_node": null,
      "callable_entrypoint": "02_modules/custom/sale_custom_x/domain/pricing.py:compute_discount",
      "fixture_path": "02_modules/custom/sale_custom_x/tests/golden/ac01_expected.json",
      "max_retries": 3
    }
  ],
  "stack_extensions": {
    "odoo_stack": {
      "module_role": "feature",
      "allowed_depends": ["sale", "account"],
      "allowed_external_dependencies": {"python": [], "bin": []},
      "ui_tier": "xml_only"
    }
  }
}
```
Strict constraints:
- **Top-Level Core Invariants (`additionalProperties: false`):**
  - `diagrams` (`{flow, state, erd}`: `string | null`, optional when `required_diagrams_by_kind[work_kind] == []`) and `raw_inputs` (`string[]`, `minItems: 1` when `lifecycle_mode == "new"` for `BA-POST-001`).
  - `ui_probe` (`mode ∈ {"single_ui", "full_flow", "backend_only"}`, `entry_target: string | null`): `backend_only` requires `entry_target == null` and zero `"ui_quantitative"` ACs; UI modes require non-empty `entry_target` and `contains: {"properties": {"type": {"const": "ui_quantitative"}}}` (`qa_edge_cases_checked` stays strictly in `qa_review.pre_tdd.r<N>.json`, zero hash cycle).
  - Non-Odoo projects pass `"stack_extensions": {}` (or their own plugin namespace), keeping `ba-pipeline` and Core decoupled from `stack_extensions.odoo_stack`, `dev-pipeline` (`precheck.py`/`verify_evidence.py`), and `review.py`.
- **`acceptance_criteria[]` Type Contracts (`minItems: 1`):**
  - `unit`, `property_invariant`, `stack_unit`: `"fixture_path": null`, `"callable_entrypoint": null`, `"stack_entrypoint": null`, and non-empty `"test_node"` (`<unit_rel_posix_path>::<Class>::<method>`, `<unit_rel_posix_path>::<func>`, or `<unit_rel_posix_path>::<suite>::<test>`, where `<unit_rel_posix_path>` is ALWAYS unit-directory-relative inside `<target_unit_path>` and never prefixed with `<target_unit_path>/`).
  - `golden_fixture`: `"test_node": null`, `"fixture_path"` inside `<target_unit_path>/tests/golden/**`, and `(callable_entrypoint != null) XOR (stack_entrypoint != null)` — Core `callable_entrypoint` (`<rel_py_path>:<func>` inside `<target_unit_path>/**` excluding `tests/**`) OR `stack_entrypoint` (`<model.name>:<method_name>` invoked by Kernel `VerifyFull` in `odoo-bin shell` + `cr.savepoint()` against `[{"id", "input", "expected"}]`).
  - `ui_quantitative`: `test_node: null`, `fixture_path: null`, `callable_entrypoint: null`, `stack_entrypoint: null`, and optional `"ui_selectors": string[]` enforced by `UI-SEL-001`.
- When `"odoo_stack"` is present under `stack_extensions`, `odoo-stack` validates `module_role` (`"core" | "feature" | "bridge"`), `allowed_depends` (subset-enforced via `DEP-009`: `set(manifest.depends) <= set(allowed_depends)`), optional `allowed_external_dependencies` (`{"python": [], "bin": []}` passed by Trusted Kernel into minimal `new` scaffold on `AADR03_DEP_GATE` entry so new `bridge` addons pass `DEP-006(d)` cleanly and checked against `DEP-004`), and `ui_tier` (`"owl_scss" | "xml_only" | "none"`), checking parity against top-level `ui_probe.mode` & `ui_probe.entry_target` (`side-effect-dep` dependency waivers resolve solely from per-unit `docs/02_specs/<unit>/decisions.jsonl`).
- `acceptance_criteria[].max_retries` enforces Draft 2020-12 `{"type": "integer", "minimum": 1, "maximum": 3}`. `work_kind`: `"workflow" | "data_only" | "small_feature" | "bugfix" | "tinker"` (diagram requirements derive directly from `required_diagrams_by_kind[work_kind]` — `[]` for `tinker`, `bugfix`, `small_feature`; `work_kind == "tinker"` dispatches `pre_tdd`/`post_code` `PLUG-003` via 1-lens `Skeptic` while all other `work_kind`s dispatch 3 lenses); `lifecycle_mode`: `"new" | "update"` (Draft 2020-12 `if/then` **forbids `work_kind ∈ {"bugfix", "tinker"}` paired with `lifecycle_mode == "new"`** — bugfix and tinker tasks operate strictly in `"update"` mode; task-level formal proof attributes remain deferred backlog with `T-014` `"formal_math"`).
- `acceptance_criteria[].type`: `"unit" | "property_invariant" | "golden_fixture" | "ui_quantitative" | "stack_unit"` (pure enum value in `acceptance_criteria[]`, NOT a separate top-level field in `ac_contract.v1.json`; `odoo-stack` maps `"stack_unit"` to `@odoo/hoot` JS tests under `static/tests/*.test.js`).

### 3.2 `harness/core/schemas/approval_lock.v1.json`
```json
{
  "schema_version": 1,
  "task_id": "T-101",
  "target_unit": "sale_custom_x",
  "approved_by": "phancaoquy",
  "approved_at": "2026-12-09T10:00:00Z",
  "ac_contract_sha256": "sha256:...",
  "qa_pre_tdd_sha256": "sha256:...",
  "artifact_hashes": {
    "docs/02_specs/sale_custom_x/sale_custom_x.md": "sha256:...",
    "docs/02_specs/sale_custom_x/ac_contract.json": "sha256:...",
    "docs/02_specs/sale_custom_x/flow.mmd": "sha256:...",
    "02_modules/custom/sale_custom_x/tests/golden/ac01_expected.json": "sha256:..."
  }
}
```
*(Whole-file integrity is guaranteed by `approval_lock.json.sig` and downstream `approval_lock_sha256` without a redundant internal self-digest.)*

## 4. Rule Gate (`AADR-01`)

| Rule | Violation Condition (`ERROR`) |
| --- | --- |
| `BA-POST-001` | Attempt to open pre-BPMN discovery or missing/empty `raw_inputs` (`docs/00_raw_inputs/` paths) when `lifecycle_mode == "new"`. |
| `BA-SCOPE-001` | Using canonical POSIX normalization (`\` -> `/`, rejecting `..`, absolute/drive paths, and symlinks) across `write_scope.target_unit_path`, `allowed_paths`, `fixture_path`, `callable_entrypoint`, `test_node`, and `raw_inputs`: `write_scope.target_unit_path` MUST bind cleanly to a concrete unit leaf ending in `/<target_unit>` (or equal to `<target_unit>`, rejecting broad containers like `02_modules/custom` or `.`); `write_scope.allowed_paths ⊆ {<target_unit_path>/**}` without targeting any protected subpath in `harness/config.yaml` `hitl.agent_forbidden_writes ∪ enabled_plugins.forbidden_writes[]`; every `ac.fixture_path` MUST stay inside `<target_unit_path>/tests/golden/**`, every `ac.callable_entrypoint` file path inside `<target_unit_path>/**` excluding `tests/**`, and every `ac.test_node` (`unit-directory-relative` `<unit_rel_posix_path>`) MUST resolve `<target_unit_path>/<unit_rel_posix_path>` cleanly inside `<target_unit_path>/**` (all omitted/protected `tests/ac/**` blackbox paths excluded from Worker `allowed_paths`); and every resolved `<target_unit_path>/<unit_rel_posix_path>` (`unit`/`property_invariant`/`stack_unit`) or (`work_kind == "bugfix"`) enabled `repro_test_globs[]` MUST appear in `write_scope.allowed_paths` (runtime effective writable scope = `allowed_paths \ (hitl.agent_forbidden_writes ∪ enabled_plugins.forbidden_writes[])`). |
| `BA-AC-DAG-001` | `acceptance_criteria[].ac_id` contains duplicates, `depends_on` contains duplicate entries or self-dependencies (`ac_id in depends_on`), or `acceptance_criteria[].depends_on` forms a cycle or references a non-existent `ac_id`. |
| `BA-LOCK-002` | `check-ba --require-lock` / `validate-contract --stage AADR-01` emits `PAUSED_HITL (exit 10)` if `approval_lock.json` is absent (`INIT` deletes inherited stale `T_prev` locks on `update` tasks); whenever `approval_lock.json*` IS present, fails `BA-LOCK-002 (exit 1)` if `approval_lock.task_id != active_task.task_id` or `ac_contract.task_id != active_task.task_id` (blocking stale lock reuse), if `approval_lock.ac_contract_sha256 != artifact_hashes["docs/02_specs/<unit>/ac_contract.json"]` or `!= sha256(ac_contract.json)`, if hashes for `ac_contract.json`, `spec.md`, `docs/01_requirements/<unit>.md` (when `hitl.hash_requirements_md: true`), required `.mmd`, or ANY non-bytecode file present on disk under `tests/golden/**` or `tests/ac/**` (excluding `__pycache__/**` and `*.pyc`) are missing from `artifact_hashes` (failing closed on unhashed extras as well as missing/modified entries), if `.sig` (`approval_lock.json.sig`) fails verification against `.github/allowed_signers`, or if 1-byte drift occurs after signing. |
| `BA-ENUM-001` *(delegated to `odoo-stack` `"AADR-01"` hook)* | When `stack_extensions.odoo_stack` is present: conflict between `ui_tier` and top-level `ui_probe.mode` / `ui_probe.entry_target` (`ui_tier == "none" => ui_probe.mode == "backend_only"`; `ui_tier in ["xml_only", "owl_scss"] => ui_probe.mode in ["single_ui", "full_flow"]` + non-empty `ui_probe.entry_target`, with computed CSS/WCAG/scroll/pixel checks scoped strictly to `owl_scss`). |
| `BA-DEP-001` *(delegated to `odoo-stack` `AADR-01` stage hook)* | When `stack_extensions.odoo_stack` is present: `module_role` / `allowed_depends` violates downward layering (`feature -> feature` / `apps -> custom`), lists duplicate/`base` shortcut dependencies, changes `allowed_depends` in `update` mode without spec justification, or (`work_kind == "bugfix"`) omits `<target_unit_path>/tests/__init__.py` from `write_scope.allowed_paths` (preserving Odoo `test_bug_*.py` registration). |

> **BA Authoring Policy (`BA-SUPERSEDE`, Guide-Only in `ba-brd` / `ba-cr`):** Confirmed business-rule changes preserve lineage inline (`~~<old rule>~~ superseded <YYYY-MM-DD> by <docs/00_raw_inputs/... or CR-id>`) for `HITL-1` auditability; unresolved stakeholder conflicts retain both attributed, dated positions behind a blocking `[OQ-XX]` enforced by `BA-OQ-001`.

## 5. Acceptance Criteria

- [ ] **AC-01**: Given post-BPMN spec with `raw_inputs` passing `BA-OQ-001` and `BA-SCOPE-001` (`allowed_paths ⊆ {<target_unit_path>/**}` without targeting `agent_forbidden_writes` subpaths), when running `check-ba`, then exit `0` and `ac_contract.json` passes `ac_contract.v1.json` (and exits `1` if `allowed_paths` escapes `<target_unit_path>` or names `tests/golden/`).
- [ ] **AC-02**: Given `acceptance_criteria` with cycle `AC-01 -> AC-02 -> AC-01`, when running `check-ba`, then exit `1` with `BA-AC-DAG-001`.
- [ ] **AC-03**: Given `work_kind == "tinker"` (with `required_diagrams_by_kind["tinker"] == []`), when running `check-ba`, then `.mmd` regeneration is skipped while `ac_contract.json` remains validated.
- [ ] **AC-04**: *(Enforced by `odoo-stack` `T-004b` hook)* Given `ui_tier == "none"` and `ui_probe.mode == "full_flow"` (or `ui_tier == "xml_only"` missing `ui_probe.entry_target`), when validating `ac_contract.json`, then `BA-ENUM-001` rejects it with exit `1`.
- [ ] **AC-05**: Given human runs `approve spec <mod> --by <user>`, when `docs/02_specs/<unit>/approval_lock.json` (+ `approval_lock.json.sig` under namespace `odoo-harness-spec`, bound to `approval_lock.task_id == ac_contract.task_id`) is written, then `spec.md`, `.mmd`, `ac_contract.json`, `qa_pre_tdd_sha256` (`string | null`: `null` allowed strictly when `!has_hook("QAReview")`, mandatory non-null `PASS` `qa_review.pre_tdd.r<N>.json` w/ exact `ac_contract_sha256` parity & verified `edge_cases_added` across all `work_kind` values whenever `has_hook("QAReview")`), all `tests/golden/*.json`, optional `tests/ac/` (+ `tests/ac/pre_upgrade_seed.json`), and linked `docs/01_requirements/` (per `hitl.hash_requirements_md`) SHA-256 digests are included, NO `AADR-02` files are included (non-circular), and Git-tracked `docs/06_project/approvals.jsonl` remains reserved exclusively for repo-level `main` approvals.
- [ ] **AC-06**: Given 1-byte edit to `tests/golden/ac01_expected.json` after `HITL-1:spec`, when running `check-ba` or `validate-contract`, then `BA-LOCK-002` fails with exit `1`.
- [ ] **AC-07**: Given agent attempts `approve spec` via shell, when `pre_tool_guard` intercepts, then decision is `deny`.
- [ ] **AC-08**: Given same inputs run twice through `check-ba --json`, then outputs are deterministic (`sort_keys=True`).
- [ ] **AC-09**: Given `--plugins ba-pipeline` installed standalone onto a generic non-Odoo repository without `odoo-stack` or `dev-pipeline`, when running `check-ba` and `approve spec` with `"stack_extensions": {}` (`qa_pre_tdd_sha256: null`), then validation passes (`exit 0`) with zero Odoo module imports.

## 6. Approach (Vertical Slices)

| # | Slice | AC |
| --- | --- | --- |
| S1 | `harness/plugins/ba-pipeline/` manifest (schemas `ac_contract.v1.json` & `approval_lock.v1.json` live in `harness/core/schemas/`) | AC-01, AC-05, AC-09 |
| S2 | Generic DAG cycle checker + `BA-POST-001` in `ba_diagram_gate.py` / `ac_lint.py` (`AC-04` `BA-ENUM-001` & `BA-DEP-001` are delivered and tested downstream in `odoo-stack` `T-004b` `scripts/ba_hooks.py`) | AC-01..03, AC-08 |
| S3 | Extend `approve spec` (`state.py` / `memory_lock.py`) to emit immutable `approval_lock.json` covering `qa_review.pre_tdd.r<N>.json`, `tests/golden/`, & optional `tests/ac/` | AC-05..07 |

## 7. Risks & Validation

- **Risk:** Enum drift between `plugins.ba_pipeline` (`harness/config.yaml`) and `ac_contract.v1.json` → enforce via unit test cross-checking `plugins.ba_pipeline` / Core contract enums.
- **Validation:** `uv run pytest tests_harness/test_aadr01_contracts.py -v` (including DAG cycle & golden-fixture tamper sabotage tests).
