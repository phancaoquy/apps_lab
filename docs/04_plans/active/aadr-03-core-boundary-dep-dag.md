# Execution Plan & Spec: AADR-03 Core Boundary, Dependency DAG, Anti-Spaghetti Layering & Minimal Dependencies

- **Module / Target**: `harness/plugins/odoo-stack/dep_pkg/{base_integrity,graph,layering,footprint,runner}.py` (`<= 500` SLOC/file) + `harness/core/schemas/dep_manifest.v1.json` + `harness/plugins/odoo-stack/schemas/approved_dependencies.v1.json` (process branch `AADR-03`)
- **Risk Tier**: `T2` (blocks `01_base/` edits, `__manifest__.py` cycles, horizontal spaghetti, redundant/hidden `depends`, and unapproved third-party Python packages)
- **Authoritative Spec / ADR**: [`docs/01_requirements/agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md), [`ADR-0005`](../../03_adr/ADR-0005-aadr-03-core-boundary-dep-dag.md)
- **Handoff Gate**: 0 Open Questions; Phase C begins once Human approves `ADR-0005` (`Accepted`) and this spec.

## Outcome

1. Guarantee `01_base/{community,enterprise}/` (resolved from primary repo root via `plugins.odoo_stack.core_base_dir: "01_base"`, mounted/locked read-only) and `docs/00_raw_inputs/` remain 100% unmodified via Nested-Git check (Mode A) or full-tree `.harness/core_baseline.json` manifest (Mode B) (`DEP-001`).
2. Statically analyze `__manifest__.py`, Python AST, XML/CSV, and JS across `02_modules/{apps,custom}/` to enforce: acyclic DAG (`DEP-002`), `apps` &not;&rarr; `custom` isolation (`DEP-003`), strict `core` / `feature` / `bridge` downward layering (`DEP-006`), runtime coupling closure (`DEP-007`), **end-of-task zero redundant `depends` with per-unit `decisions.jsonl` `side-effect-dep` waivers (`DEP-008`)**, and **subset parity `set(manifest.depends) <= set(allowed_depends)` (`DEP-009`)**.
3. Validate `external_dependencies.python` AND `external_dependencies.bin` against git-tracked `harness/plugins/odoo-stack/approved_dependencies.json` (`DEP-004`, sealed at `M2`) and emit `.harness/runs/<tid>/dep_manifest.json` bound to `approval_lock_sha256` (`DEP-005`) and sealed in `proof_state.v1.json` (`dep_manifest_sha256`).

## Scope & Non-Goals

- **In scope**: `harness/plugins/odoo-stack/schemas/approved_dependencies.v1.json`, `harness/core/schemas/dep_manifest.v1.json`, modular `harness/plugins/odoo-stack/dep_pkg/` (reusing `docs_pkg/facts.py` symbol extraction & consolidating `DEP-003` with `ODOO19-ARCH-001`), CLI `odoo-harness check-deps`, static AST/XML/CSV/JS usage-footprint analyzer for `DEP-007..008`, and role-based DAG validator for `DEP-006`.
- **Non-goals**: Installing pip/system packages or running online `pip audit` inside the Inner Loop.

---

## 1. File Layout & CLI

```text
.harness/core_baseline.json                                    # Pinned HEAD SHA / full-tree SHA-256 baseline for 01_base/
.harness/runs/<tid>/dep_manifest.json                          # Output contract AADR-03
harness/core/schemas/dep_manifest.v1.json                      # Core schema (+ transitive_dep_paths + stack_extensions)
harness/plugins/odoo-stack/approved_dependencies.json          # Git-tracked human whitelist (python+bin+DEC, Worker-RO via harness/**, sealed M2)
harness/plugins/odoo-stack/schemas/approved_dependencies.v1.json
harness/plugins/odoo-stack/dep_pkg/{base_integrity,graph,layering,footprint,runner}.py  # CLI: uv run odoo-harness check-deps <mod> [--end-of-task] [--json] (Kernel adds --task-id ID; under ODOO_HARNESS_AGENT=1 or without --task-id, runs read-only to stdout without writing .harness/runs/<tid>/dep_manifest.json) + init-base [--lock-ro] via odoo-stack cli_commands[]
```

Exit codes: `0` PASS, `1` violation of `DEP-001..009`, `2` `__manifest__.py` parse error or missing `approval_lock.json`.

## 2. Data Contracts (JSON Schema Draft 2020-12, `additionalProperties: false`)

### 2.1 `harness/plugins/odoo-stack/approved_dependencies.json` (`approved_dependencies.v1.json`)
```json
{
  "schema_version": 1,
  "approved_by": "phancaoquy",
  "python_packages": [
    {"name": "openpyxl", "specifier": "==3.1.5", "decision_id": "DEC-2026-001"},
    {"name": "pydantic", "specifier": ">=2.0,<3.0", "decision_id": "DEC-2026-002"}
  ],
  "bin_packages": [{"name": "wkhtmltopdf", "decision_id": "DEC-2026-002"}]
}
```

### 2.2 `.harness/runs/<tid>/dep_manifest.json` (`harness/core/schemas/dep_manifest.v1.json`)
```json
{
  "schema_version": 1,
  "task_id": "T-101",
  "target_unit": "sale_custom_x",
  "approval_lock_sha256": "sha256:...",
  "status": "PASS",
  "circular_dependencies": [],
  "layer_violations": [],
  "hidden_coupling_violations": [],
  "redundant_dependencies": [],
  "contract_drift_dependencies": [],
  "transitive_dep_paths": ["02_modules/custom/sale_core"],
  "stack_extensions": {
    "odoo_stack": {
      "module_role": "feature",
      "core_sources": {
        "community_release_sha256": "sha256:...",
        "enterprise_enabled": false,
        "enterprise_sha256": null
      },
      "core_modified_files": [],
      "module_dependencies": {
        "sale_custom_x": ["sale", "account"]
      },
      "allowed_depends": ["sale", "account"],
      "dependency_footprints": {
        "sale": ["_inherit:sale.order", "xml_ref:sale.view_order_form"],
        "account": ["env:account.move", "xml_ref:account.view_move_form"]
      },
      "tier_violations": [],
      "python_packages_approved": ["openpyxl"],
      "unapproved_packages_detected": []
    }
  }
}
```

## 3. Rule Gate (`DEP-001..009`, `P = 1.0`)

| Rule | Violation Condition (`ERROR`) |
| --- | --- |
| `DEP-001` | **Core RO Integrity & Dual-Container Worktree Topology:** Verify `01_base/<edition>` (resolved from primary repo root via `plugins.odoo_stack.core_base_dir: "01_base"` and `git rev-parse --git-common-dir`, never copied into `.worktrees/<tid>/`) and `docs/00_raw_inputs/` have zero mutations: **Mode A (Nested Git Checkout)** `git -C 01_base/<edition> status --porcelain --untracked-files=all == ""` AND `rev-parse HEAD == .harness/core_baseline.json[edition].pinned_head_sha`; **Mode B (Unpacked Tree Fallback)** compare against full-tree `.harness/core_baseline.json` (`init-base`; use `(size, mtime_ns)` fast-stat in per-AC checks and full SHA-256 once at `AADR-03` & End-of-Task `AADR-04->05` Outer Fence so NTFS stays fast). In S3 containers, enforce **Dual-Container Topology**: Worker container runs with `01_base/` unmounted (`READ-AST-001` `P = 1.0`), while Trusted Kernel / Test container mounts `-v <repo>/01_base:/workspace/01_base:ro` (serving `ICodeSearch` over IPC); locally apply `init-base --lock-ro`. |
| `DEP-002` | Dependency cycle detected across `__manifest__.py` `depends` within `02_modules/` (3-color DFS / Tarjan). |
| `DEP-003` | Module under `02_modules/apps/` declares a dependency on a module under `02_modules/custom/` (consolidated with `ODOO19-ARCH-001` via shared rule helper). |
| `DEP-004` | `external_dependencies.python` OR `external_dependencies.bin` lists a Python or system binary dependency absent from `harness/plugins/odoo-stack/approved_dependencies.json` (excluding Python stdlib), using canonical PyPI-to-import alias mapping (`PIL`->`Pillow`, `yaml`->`PyYAML`, etc.) and PEP 440 specifier syntax check in Stage 1 (installed package version verification executes strictly in Stage 2 Docker runtime). |
| `DEP-005` | Missing `approval_lock.json` or mismatched `approval_lock_sha256`. |
| `DEP-006` | **Anti-Spaghetti Layering:** Deterministically resolve `module_role` across ALL `02_modules/` addons (check each addon's `docs/02_specs/<addon>/ac_contract.json` `module_role` if present; fallback order: `*_bridge` -> `bridge`; `02_modules/apps/*` & `*_core` -> `core`; else `feature`) and fail on violations: (a) `core` depends on `feature`/`bridge`; (b) `feature` depends on `feature`/`bridge`; (c) any module depends on `bridge` (`in_degree > 0`); (d) `bridge` lacks `>= 2` custom `feature` deps AND lacks non-empty `external_dependencies.{python,bin}`, OR defines standalone persistent `models.Model` `_name` models (exempting `TransientModel` wizards and `AbstractModel` mixins; must glue via `_inherit`/views); or (e) custom `02_modules/*` dependency fan-out exceeds budget (`core <= 3`, `feature <= 6`, `bridge <= 8`, excluding standard `01_base/` addons). |
| `DEP-007` | **Runtime Coupling Closure:** Python AST `self.env['model']`, field access on inherited models resolved via `core_index`, `comodel_name=`, `odoo.addons.<mod>`, `_inherit`/`_inherits`, `env.ref()`, `has_group()`, `ir.model.access.csv` `model_id`/`group_id`, XML/CSV `mod.xml_id` / `groups=` / `t-inherit`, or JS `@<mod>/` references targeting a model, field, or XML ID outside self and transitive `depends` → **`ERROR`** (`exit 1`); dynamic non-literal `self.env[expr]` emits informational **`WARN`** telemetry in `REVIEW_REPORT.md`. |
| `DEP-008` | **End-of-Task Zero Redundant `depends`:** Any of: (a) duplicate addon name in `depends`; (b) explicit `'base'` listed when `len(depends) > 1`; (c) at **End-of-Task** (`MORE_AC == No` / `AADR-05` Full Tier entry), any declared `D ∈ depends` (exempting standalone `depends == ["base"]`) lacking an active `waiver_kind: "side-effect-dep"` record with `decision.scope_target == D` in per-unit `docs/02_specs/<unit>/decisions.jsonl` (validated by `odoo-stack` against its 7 canonical waiver tokens `"sudo" | "auth-review" | "csrf-review" | "sql-review" | "multi-company-exempt" | "check-company-exempt" | "side-effect-dep"`, requiring non-empty `scope_target == D` for `side-effect-dep`) whose AST/field-extension/XML/CSV/ACL/JS footprint is empty; or (d) `D ∈ transitive_depends(other_dep)` with zero direct footprint and no active matching `scope_target == D` waiver. |
| `DEP-009` | **Subset Contract Lock:** Target `__manifest__.py` `depends` contains any dependency outside `stack_extensions.odoo_stack.allowed_depends` locked at `HITL-1:spec` — must satisfy **`set(manifest.depends) <= set(allowed_depends)`** (`contract_drift_dependencies != []`). |

> **Design Note (`lifecycle_mode: "new"` Scaffold, Baseline Commit `B`, & `DEP-008` Re-Emission):**
> - **Pre-`B` Scaffold (`AADR03_DEP_GATE`):** When `lifecycle_mode == "new"`, `odoo-stack`'s `AADR-03` handler (`dep_pkg/runner.py:run_stage`) — not Core `harness/core/fsm/` — runs minimal `scaffold --target-unit <unit> --depends <allowed_depends>` (forwarding `allowed_external_dependencies.{python,bin}` into `__manifest__.py`, validated by `DEP-004`) BEFORE `check-deps`; on `validate AADR-03 PASS`, Core commits `B` (`pre_exec_base_sha`). Missing dependencies require `fsm abort` and re-running `AADR-01` + `HITL-1`.
> - **Mid-Loop vs. End-of-Task `DEP-008`:** At `AADR-03` pre-flight and per-AC Stop Hook (`MORE_AC == Yes`), enforce `DEP-001..007`, `DEP-009`, and duplicate/`base` checks only; at **End-of-Task** (all ACs passing), `dep_pkg` enforces full `DEP-008` (honoring `DEC-YYYY-NNN` `side-effect-dep` + `scope_target == D` waivers in `decisions.jsonl` and standalone `["base"]`) and re-emits `dep_manifest.json` before `static_gate.json (post_commit)` & `proof_state.json`.
> *(Git-tracked `harness/plugins/odoo-stack/approved_dependencies.json` is sealed at `M2` and immutable to `Agent::"worker"` via `harness/**`, making it available consistently across external worktrees and Stage 1/2 CI.)*

## 4. Acceptance Criteria

- [ ] **AC-01**: Given clean `01_base/` and valid acyclic addon manifest matching `ac_contract.allowed_depends` and `module_role` with whitelisted dependencies and non-empty footprints, when running `check-deps`, then exit `0` and `dep_manifest.json` validates against `dep_manifest.v1.json`.
- [ ] **AC-02**: Given a modified or untracked file inside `01_base/community/`, when running `check-deps`, then `DEP-001` fails (`exit 1`) and populates `core_modified_files`.
- [ ] **AC-03**: Given addon A depends on addon B and addon B depends on addon A, when running `check-deps`, then `DEP-002` fails (`exit 1`) and lists the cycle in `circular_dependencies`.
- [ ] **AC-04**: Given addon in `02_modules/apps/` depends on addon in `02_modules/custom/`, when running `check-deps`, then `DEP-003` fails (`exit 1`).
- [ ] **AC-05**: Given manifest declares `external_dependencies: {"python": ["unapproved_pkg"]}` or unapproved `"bin": ["unapproved_bin"]`, when running `check-deps`, then `DEP-004` fails (`exit 1`) and lists `"unapproved_pkg"` / `"unapproved_bin"` in `unapproved_packages_detected`.
- [ ] **AC-06**: Given agent attempts to edit `harness/plugins/odoo-stack/approved_dependencies.json`, when `pre_tool_guard` runs, then decision is `deny`.
- [ ] **AC-07**: Given unchanged repository, when running `check-deps` twice consecutively, then both `dep_manifest.json` outputs are byte-identical.
- [ ] **AC-08**: Given malformed `__manifest__.py` (syntax error), when running `check-deps`, then exit `2` without writing `dep_manifest.json`.
- [ ] **AC-09**: Given a `feature` module in `02_modules/custom/` depends on another `feature` module (or a `bridge` declares standalone `_name` models, or is depended upon), when running `check-deps`, then `DEP-006` fails (`exit 1`) and populates `layer_violations`.
- [ ] **AC-10**: Given Python runtime code calls `self.env['other.model']` where `other.model` is absent from transitive `depends`, when running `check-deps`, then `DEP-007` fails (`exit 1`) and populates `hidden_coupling_violations`.
- [ ] **AC-11**: Given `__manifest__.py` lists duplicate `depends`, explicit `'base'` alongside `'sale'`, or at End-of-Task (`MORE_AC == No`) a dependency `D` with zero AST/XML/CSV/JS footprint lacking an active `DEC-YYYY-NNN` `side-effect-dep` waiver with `scope_target == D` in per-unit `decisions.jsonl` (or carrying only a waiver targeting another addon `other_dep`), when running `check-deps --end-of-task`, then `DEP-008` fails (`exit 1`) and populates `redundant_dependencies`; when `D` has an active `DEC-YYYY-NNN` `side-effect-dep` waiver with `scope_target == D`, `DEP-008` passes.
- [ ] **AC-12**: Given `__manifest__.py` adds an unauthorized dependency outside `allowed_depends`, when running `check-deps`, then `DEP-009` fails (`exit 1`) and populates `contract_drift_dependencies`; removing an unneeded dependency so `set(depends) <= set(allowed_depends)` is permitted without Catch-22 failure.

## 5. Approach (Vertical Slices)

| # | Slice | AC |
| --- | --- | --- |
| S1 | `T-004a`: Schemas `harness/plugins/odoo-stack/schemas/approved_dependencies.v1.json` & `harness/core/schemas/dep_manifest.v1.json` + freeze protection | AC-01, AC-06 |
| S2 | `T-004a`: `harness/plugins/odoo-stack/dep_pkg/{base_integrity,graph,runner}.py` (`DEP-001` Mode A/B + `:ro` worktree check, `OuterFence` `run_outer_fence` & `EndOfTask` `run_end_of_task`, `DEP-002..005` + Tarjan cycles + consolidated `ODOO19-ARCH-001`) + CLI `check-deps` | AC-01..05, AC-07, AC-08 |
| S3 | `T-004a`: `dep_pkg/{layering,footprint}.py` (reusing `docs_pkg/facts.py`): Role layering (`DEP-006`), AST/field-ext/XML/CSV/ACL/JS footprint + `env[]` closure (`DEP-007`), End-of-Task `DEP-008` re-emission + `waiver_kind: "side-effect-dep"` + standalone `["base"]`, `DEP-009` | AC-09..12 |
| S4 | `T-004b`: `odoo-stack` `scripts/{ba_hooks,scaffold,detect_version}.py` (`AADR-01` `BA-ENUM-001`/`BA-DEP-001` hooks & minimal `new` scaffold) | `AADR-01:AC-04` |

## 6. Risks & Validation

- **Risk:** `01_base/` is gitignored so plain `git status` skips it and `git worktree add` omits it → resolve via `plugins.odoo_stack.core_base_dir` from `git rev-parse --git-common-dir`, enforce Mode A (nested git) / Mode B (`.harness/core_baseline.json` full-tree SHA-256) + `:ro` container/host permissions.
- **Risk (`DEP-008` False Positives):** A dependency `D` might extend a core model or provide SCSS/asset bundles (`web_enterprise`) → footprint analyzer maps models + field/method extensions AND honors `waiver_kind: "side-effect-dep"` waivers (`DEC-YYYY-NNN` in per-unit `decisions.jsonl`).
- **Validation:** `uv run pytest tests_harness/test_aadr03_dep_checker.py -v`.
