# ADR-0005: AADR-03 Core Boundary Integrity, Dependency DAG, Anti-Spaghetti Layering & Exact Minimal Dependencies

## Status

Proposed (2026-12-10) — Phase B specification ready at [`docs/04_plans/active/aadr-03-core-boundary-dep-dag.md`](../04_plans/active/aadr-03-core-boundary-dep-dag.md).

## Context

- Existing `ODOO19-ED-001` and `ODOO19-ARCH-001` check license/edition leaks and `apps` vs `custom` imports on individual modules, and `pre_tool_guard/` blocks agent writes to `01_base/`.
- Without additional deterministic controls, three failure modes remain possible across custom addons (`02_modules/custom/`):
  1. **Circular deadlocks** across `__manifest__.py` `depends` (`A -> B -> A`).
  2. **Acyclic spaghetti** where sibling `custom` feature modules chain horizontally or form mega-hubs instead of factoring shared contracts downward (`core`) or cross-feature glue upward (`bridge`).
  3. **Dependency bloat / redundant `depends`** (duplicate entries, listing `'base'` alongside non-base dependencies, declaring unused dependencies with zero AST/XML/CSV/JS footprint, or hiding `self.env['...']` coupling outside declared `depends`), plus missing `01_base/` checksums and unapproved third-party PyPI packages.

## Decision

1. **Core Read-Only Integrity & Dual-Container Worktree Topology (`DEP-001`):** `odoo-harness check-deps` resolves `plugins.odoo_stack.core_base_dir: "01_base"` from the primary repository root (`git rev-parse --git-common-dir`, never copied into `.worktrees/<tid>/`), uses **Dual-Container Topology** in S3 (Worker unmounts `01_base/`; Kernel mounts `01_base:ro` & serves `ICodeSearch` over IPC) and `init-base --lock-ro` locally, verifies `01_base/<edition>/` via **Mode A** (nested `git status`) or **Mode B** (`.harness/core_baseline.json`, `(size, mtime_ns)` per AC & full SHA-256 at `AADR-03`/End-of-Task), and records digests in Core-neutral `dep_manifest.json` (`stack_extensions.odoo_stack`).
2. **Addon Dependency DAG & Tier Isolation (`DEP-002`, `DEP-003`):** Parse `__manifest__.py` via `ast.literal_eval` across `02_modules/{apps,custom}/`, verify zero circular dependencies across the full addon graph via 3-color DFS/Tarjan, and strictly enforce `apps` never depends on `custom`.
3. **Human-Locked Dependency Whitelist (`DEP-004`):** Cross-check `external_dependencies.python` AND `external_dependencies.bin` (with PyPI-to-import alias mapping & PEP 440 specifier syntax in Stage 1; installed package version verification in Stage 2 Docker runtime) against Git-tracked `harness/plugins/odoo-stack/approved_dependencies.json` (Worker-immutable via `harness/**`, sealed in `M2`); unlisted Python/binary dependencies fail `AADR-03` (`exit 1`) and transition to `CIRCUIT_OPEN` (`exit 20`) for `HITL-3` whitelist approval.
4. **Architectural Sub-Layering (`DEP-006`, `P = 1.0` Anti-Spaghetti):** Deterministically resolve every addon's `module_role ∈ {"core", "feature", "bridge"}` across ALL `02_modules/` siblings (`docs/02_specs/<addon>/ac_contract.json` takes precedence when present; fallback order: `*_bridge` -> `bridge`, `02_modules/apps/*` & `*_core` -> `core`, else `feature`) and enforce downward-only edges plus `02_modules/*`-only fan-out caps (`core <= 3`, `feature <= 6`, `bridge <= 8`, excluding standard `01_base/` addons):
   - `core` may depend only on `01_base` or `core` (never `feature` or `bridge`).
   - `feature` may depend only on `01_base` or `core` (**forbidden** from depending on another `feature` or `bridge`).
   - `bridge` glues `>= 2` custom `feature` modules OR declares non-empty `external_dependencies.{python,bin}` (populated into minimal `new` scaffold on `AADR03_DEP_GATE` entry from optional `ac_contract` `allowed_external_dependencies`), must have zero incoming dependents (`role_in_degree == 0`), and cannot define standalone persistent `models.Model` `_name` models (exempting `TransientModel` wizards and `AbstractModel` mixins).
5. **End-of-Task Minimal Dependency Closure & Subset Lock (`DEP-007`, `DEP-008`, `DEP-009`):**
   - **Soundness (`DEP-007`):** Every Python `odoo.addons.<mod>` import, `_inherit`/`_inherits`/`comodel_name`, inherited field access via core index, static `self.env['model']`, `env.ref()`, `has_group()`, `ir.model.access.csv` `model_id`/`group_id`, XML/CSV refs, and JS `@<mod>/` import outside self or transitive `depends` emits **`ERROR`** (`dynamic non-literal self.env[expr]` emits informational **`WARN`** telemetry).
   - **End-of-Task Zero Redundancy (`DEP-008`):** Deterministically reject duplicate entries and `'base'` alongside other dependencies at pre-flight; at **End-of-Task** (`MORE_AC == No`, entering `AADR-05` Full Tier), reject any declared `D ∈ depends` (exempting standalone `depends == ["base"]`) whose AST/field/XML/CSV/ACL/JS footprint is empty unless `D` carries a signed waiver (`DEC-YYYY-NNN` with `waiver_kind: "side-effect-dep"` AND non-empty `scope_target == D` validated by `odoo-stack` in per-unit `docs/02_specs/<unit>/decisions.jsonl`), and re-emit `.harness/runs/<tid>/dep_manifest.json` (`transitive_dep_paths` included) prior to `static_gate.json (post_commit)`.
   - **Subset Contract Lock (`DEP-009`):** Require **`set(manifest.depends) <= set(allowed_depends)`** locked at `HITL-1:spec` (`approval_lock_sha256`), blocking unauthorized additions while allowing unused dependencies to be pruned cleanly.

## Consequences

- Untrusted Workers cannot introduce circular addon dependencies, horizontal `feature -> feature` spaghetti, redundant or dead `depends` entries, hidden `self.env[...]` coupling, `01_base/` edits, or unapproved Python packages.
- `declared depends` equals the exact, minimal, justified dependency set at `P = 1.0`, while `dep_manifest.json` pins `approval_lock_sha256` and feeds `AADR-04` and `AADR-05` deterministically.
