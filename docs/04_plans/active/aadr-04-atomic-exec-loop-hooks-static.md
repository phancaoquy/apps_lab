# Execution Plan & Spec: AADR-04 Atomic Execution Loop, Hooks, Hygiene & Outer Diff Fence

- **Module / Target**: `harness/core/{outer_fence.py,checks/{anti_gaming,loc_budget}.py}` + `harness/plugins/odoo-stack/checks/{hygiene,anti_gaming,ui_rules_xml,ui_rules_scss,read_ast,verify_fast}.py` (`<= 500 SLOC`/file modular package) + `harness/core/schemas/static_gate.v1.json` (process branch `AADR-04`)
- **Risk Tier**: `T2` (enforces `PreToolUse`, `.agents/hooks.json` `PostToolUse` dispatching single-file `"VerifyFast"` hooks, `VerifyFast`, code hygiene, and Outer Tree-Diff Fence)
- **Authoritative Spec / ADR**: [`docs/01_requirements/agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md), [`ADR-0006`](../../03_adr/ADR-0006-aadr-04-atomic-exec-loop-hooks-static.md)
- **Handoff Gate**: 0 Open Questions; Phase C begins once Human approves `ADR-0006` (`Accepted`) and this spec.

## Outcome

1. When `work_kind == "bugfix"`, enforce `AADR04_DEBUG_GATE` reaching `READY_TO_FIX` (`OPEN -> RED -> seal repro_test_hashes/repro_test_nodes + READY_TO_FIX -> AADR04_EXEC_LOOP` turn re-projection; rejecting hygiene violations via `VerifyFast` pre-seal & import/syntax/0-test errors) prior to production edits — full state lifecycle, ephemeral ORM staging, and `tests/__init__.py` retention live in [`§1`](#1-data-contracts-json-schema-draft-2020-12-additionalproperties-false) & [`FENCE-SCOPE-001`](#2-new-rules-in-aadr-04).
2. `.agents/hooks.json` `PostToolUse` (`post_edit_lint.py`) dispatches registered `"VerifyFast"` hooks in single-file AST mode (`context["edited_path"]`) and emits `.harness/runs/<tid>/static_gate.json` (`stage: "post_edit"`, sealed by Thin FSM to `stage: "post_commit"` after Outer Fence + `git commit`).
3. Enforce hygiene, AST-first reading, and anti-gaming across `02_modules/` and `01_base/`: `READ-AST-001`, `CODE-COMMENT-001`, `CODE-DOCSTRING-001`, `CODE-HYG-*` (type hints, banned `random`/`uuid4` in `domain/`, no swallowed `except`), `SCSS-STD-001..005`, `XML-LAYOUT-001..010`, `TEST-GAMING-001`/`003`, and LOC caps (`file <= 500`, `func <= 60` SLOC) per [`§2`](#2-new-rules-in-aadr-04).
4. After Worker stops, FSM executes **Outer Tree-Diff Fence** (`changed_files ⊆ write_scope.allowed_paths` and `01_base/` Mode A/B baseline clean) prior to `git commit`.

## Scope & Non-Goals

- **In scope**: `static_gate.v1.json`, extensions to `pre_tool_guard/`, `post_edit_lint.py`, stack-agnostic `harness/core/checks/{anti_gaming,loc_budget}.py` (`TEST-GAMING-001/003` golden/ac file-read, import, frame/GC, & tautology/empty-assertion checks + `check-loc` budget guard for Core `debug repro` & non-Odoo Branch A), modular `harness/plugins/odoo-stack/checks/{hygiene,anti_gaming,ui_rules_xml,ui_rules_scss,read_ast,verify_fast}.py` (`odoo`-specific mocks, `code_org`, `odoo19_structural`), and `harness/core/outer_fence.py`.
- **Non-goals**: Running Odoo runtime / PostgreSQL (`AADR-05`).

---

## 1. Data Contracts (JSON Schema Draft 2020-12, `additionalProperties: false`)

### 1.1 `.harness/runs/<tid>/static_gate.json` (`harness/core/schemas/static_gate.v1.json`)
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "Two-Stage Static Gate Contract",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "schema_version", "task_id", "stage", "commit_sha",
    "dep_manifest_sha256", "harness_lock_valid", "outer_fence_valid",
    "status", "tiers", "violations"
  ],
  "properties": {
    "schema_version": { "const": 1 },
    "task_id": { "type": "string", "minLength": 1 },
    "stage": { "type": "string", "enum": ["post_edit", "post_commit"] },
    "commit_sha": { "type": ["string", "null"], "pattern": "^[a-f0-9]{7,40}$" },
    "dep_manifest_sha256": { "type": ["string", "null"], "pattern": "^sha256:[a-f0-9]{64}$" },
    "harness_lock_valid": { "type": "boolean" },
    "outer_fence_valid": { "type": ["boolean", "null"] },
    "status": { "type": "string", "enum": ["PASS", "FAIL"] },
    "tiers": {
      "type": "object",
      "additionalProperties": false,
      "required": ["fast_ast", "unit_pytest", "plugin_hooks"],
      "properties": {
        "fast_ast": { "type": "string", "enum": ["PASS", "FAIL", "SKIP"] },
        "unit_pytest": { "type": "string", "enum": ["PASS", "FAIL", "SKIP"] },
        "plugin_hooks": { "type": "string", "enum": ["PASS", "FAIL", "SKIP"] }
      }
    },
    "violations": {
      "type": "array",
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": ["rule_id", "path", "line", "severity"],
        "properties": {
          "rule_id": { "type": "string", "minLength": 1 },
          "path": { "type": "string", "minLength": 1 },
          "line": { "type": "integer", "minimum": 1 },
          "severity": { "type": "string", "enum": ["ERROR", "WARN"] }
        }
      }
    }
  },
  "allOf": [
    {
      "if": { "properties": { "stage": { "const": "post_edit" } } },
      "then": { "properties": { "commit_sha": { "type": "null" }, "outer_fence_valid": { "type": "null" } } }
    },
    {
      "if": { "properties": { "stage": { "const": "post_commit" } } },
      "then": {
        "properties": {
          "commit_sha": { "type": "string" },
          "outer_fence_valid": { "const": true },
          "status": { "const": "PASS" },
          "harness_lock_valid": { "const": true },
          "tiers": {
            "properties": {
              "fast_ast": { "enum": ["PASS", "SKIP"] },
              "unit_pytest": { "enum": ["PASS", "SKIP"] },
              "plugin_hooks": { "enum": ["PASS", "SKIP"] }
            }
          },
          "violations": { "items": { "properties": { "severity": { "const": "WARN" } } } }
        }
      }
    }
  ]
}
```
- **Lifecycle Rule (Unified Execution Timeline across `02`/`03`/`04`):**
  - **Baseline Commit `B` (`pre_exec_base_sha`):** Before `AADR-04` entry (`AADR03_DEP_GATE`), registered `AADR-03` stage handlers (e.g. `odoo-stack` `dep_pkg/runner.py:run_stage`) run idempotent minimal `new` scaffold ahead of `check-deps`. Upon `validate AADR-03 PASS`, Core `fsm/` commits unit BA/Design/scaffold inputs (`docs/01_requirements/<unit>.md`, `docs/02_specs/<unit>/`, `tests/golden/`, optional `tests/ac/`, plus minimal `__manifest__.py` + `readme/` when `new`, keeping `<git-common-dir>/.harness/cache/*_design_base.json` host-cache-only) as `B`.
  - **Per-AC `PostToolUse` & `VerifyFast`:** On each edit, `.agents/hooks.json` `PostToolUse` (`post_edit_lint.py`) dispatches `"VerifyFast"` hooks in single-file AST mode (`context["edited_path"]` + `context["state"]`, skipping `DOCS-004/005` during `AADR04_DEBUG_GATE` or whenever `context.get("edited_path") is not None`) and writes `static_gate.json` (`stage: "post_edit"`, `commit_sha: null`, `outer_fence_valid: null`, `dep_manifest_sha256` nullable if `AADR-03` unregistered). Whole-module `VerifyFast` Stop hook + pure `domain/` `pytest` run per AC without cumulative `commit_hard_loc: 500` throttling. Mid-run Human waivers run `uv run odoo-harness decisions append <unit> --tid <tid> ...`, updating `<worktree>/docs/02_specs/<unit>/decisions.jsonl` and `tasks.decisions_sha256`.
  - **Outer Fence, End-of-Task & Squashed Commit `W` (`parent(W) == B`):**
    - Once ALL ACs pass, Core `outer_fence.py` enforces `git diff --name-only B` + `git status --porcelain --untracked-files=all -z` `⊆ effective_write_scope` (any `agent_forbidden_writes ∪ enabled_plugins.forbidden_writes[]` edit -> `TAMPER_ABORT exit 30`), verifies immutable `B` files (excluding `new` scaffold and exempting `decisions.jsonl` matching `tasks.decisions_sha256`), checks `projected_skills.sha256` & `HARNESS_LOCK.sha256` (`locked_prefixes[]`), and runs `OuterFence` hooks (`01_base/` Mode A/B, sibling `02_modules/`). Breach resets (`git reset --hard B && git clean -fd`, `exit 30`).
    - Next, `EndOfTask` hooks receive `context["target_env"]` & `context["deployed_baseline"]` (`DEP-008`, `docs check` when `required_bump == "none"` or `docs release --dry-run` otherwise, optional `odoo-i18n`): non-tamper failures exit `1` -> retry/trip `CIRCUIT_OPEN`, while `CONTRACT_ERROR exit 2` opens `CIRCUIT_OPEN (baseline_or_contract_error, exit 20)` without consuming retries.
    - Finally Core `check-loc` (`loc_budget.py`) verifies `pr_hard_loc: 1000` (`update`) / `feature_hard_sloc: 4000` (`new`), Kernel verifies `decisions.jsonl == tasks.decisions_sha256` before staging `W` (`git reset --soft B` if `HEAD != B`), and seals `static_gate.json` (`stage: "post_commit"`, `commit_sha: W`, `status: "PASS"`, `harness_lock_valid: true`, `outer_fence_valid: true`, `tiers.* ∈ {PASS, SKIP}`, `0` `ERROR` violations). `validate-contract --stage AADR-05` rejects missing `post_commit` / `commit_sha != W`.
  - **Loop-Back Reset:** On any bounce from `AADR05_KERNEL_PROOF` or `AADR06_WAIT_REVIEW` to `AADR04_EXEC_LOOP`, Trusted Kernel runs `git reset --soft B`, clears `approved_worktree_sha = null`, and sets `current_ac_id = first_failing_ac_or_dag_root` so every re-committed `W'` keeps `parent(W') == B`.
  - **`AADR04_DEBUG_GATE` (`OPEN -> READY_TO_FIX`):**
    - On entry, Kernel sets `debug_gate_state = "OPEN"` (autonomous `debug_gate_state ∈ {"OPEN", "READY_TO_FIX", null}`), allowing repro writes strictly to newly added `B`-relative `repro_test_globs[]` files (pre-existing `repro_test_globs[]` in `B` stay immutable) and zero-positional-argument `odoo-harness debug repro` (accepting strictly zero positional arguments, resolving `task_id` via `Path.cwd()` / worktree root against `SQLITE_TASKS.worktree_path`, `exit 2` if unmatched) while `state == "AADR04_DEBUG_GATE" && debug_gate_state == "OPEN"`.
    - Before `"DebugRepro"`, `debug repro` runs `AADR04_DEBUG_GATE` `OuterFence` + `TEST-GAMING-001/003` (banning relative/sibling `tests/*` imports inside repros) + pre-seal `VerifyFast` (`CODE-*`/Ruff via `plugin_loader` directly, skipping `DOCS-004/005`; hygiene fail exits `1` keeping `OPEN`). `"DebugRepro"` classifies files using `aadr-05 §2`'s transitive local import closure classifier against `stack_test_import_prefixes[]` (`["odoo"]`), running ORM repros via Stage 2 `odoo-bin` (ephemeral `tests/__init__.py` copy) and zero-match / Core `T-022b` repros via pure `pytest`, rejecting `collected == 0` / import / syntax errors (`exit 2..5`).
    - Strictly upon confirmed assertion/exception RED, `debug repro` writes worktree `tests/__init__.py` (ORM only), seals normalized unit-relative POSIX paths (`tests/test_bug_*.py`) in `tasks.repro_test_hashes` & `repro_test_nodes` (anchored to `<target_unit_path>/` when expanded as `<locked_repro_tests>`), and sets `debug_gate_state = "READY_TO_FIX"` (`core.cedar` immediately denies further repro edits/`debug repro` in that turn). At turn end, Thin FSM transitions `AADR04_DEBUG_GATE -> AADR04_EXEC_LOOP` and refreshes `<worktree>/.agents/skills/` + `projected_skills.sha256` (`tests/__init__.py` stays writable for AC tests, `VerifyFast` checks `from . import test_bug_*` retention for ORM repros, and `AADR-05` enforces `repro_test_nodes <= passed_test_nodes[]`).

## 2. New Rules in `AADR-04`

| Rule ID | Surface | Violation Condition (`ERROR`) |
| --- | --- | --- |
| `READ-AST-001` | `PreToolUse` on `01_base/` & cross-module reads | **Local S1+S2 Host:** `PreToolUse` advisory steering hook intercepts `read_file` on `01_base/**/*.{py,xml,js,scss}` or source outside `write_scope` → `DENY` (`exit 2`), routing to `ICodeSearch` (`ast_outline` / `code_stripped`, `advisory_containment`; direct shell readers remain blocked by default-deny `Action::"RunCommand"`). *(Container / S3 dual-container IPC proxy where `01_base/` & `harness/` are unmounted is deferred to `T-019`.)* |
| `CODE-COMMENT-001` | Python `02_modules/` *(excluding human-locked `**/tests/ac/**`)* | Any `tokenize.COMMENT` outside: (a) optional line-1 shebang (`#!...`) / PEP 263 coding cookie (`# -*- coding: ... -*-`) and a contiguous top-of-file `#` block matching case-insensitively on an OCA/SPDX marker (`Copyright`, `License`, `SPDX-License-Identifier`, `LGPL`, `AGPL` — any length), (b) explicit `# type: ignore[<error-code>]`, (c) `# pragma: no cover` strictly on `if TYPE_CHECKING:` or `Protocol` stubs, or (d) `# WAIVER(<kind>): DEC-YYYY-NNN` (`active` in per-unit `docs/02_specs/<unit>/decisions.jsonl` matching `decision.target_unit == current_unit`, `decision.waiver_kind == <kind>` validated by `odoo-stack` against its 7 canonical waiver tokens `"sudo" | "auth-review" | "csrf-review" | "sql-review" | "multi-company-exempt" | "check-company-exempt" | "side-effect-dep"`, AND `decision.scope_file == relpath` when set; cuts over from legacy `# sudo:` at `T-005`). |
| `CODE-DOCSTRING-001` | Python `02_modules/` *(excluding human-locked `**/tests/ac/**`)* | Check ONLY standalone `ast.Expr(ast.Constant(str))` statements (never triple-quoted literals inside `ast.Call` such as `SQL("""...""")`, `ast.Assign`, `ast.Return`, or containers). Allow single-line (`end_lineno == lineno`, `<= 88` chars) ONLY at `body[0]` of `ast.Module`, `ClassDef`, `FunctionDef`/`AsyncFunctionDef` (including `_`-prefixed Odoo ORM helpers `_compute_*`, `_onchange_*`, `_constrains_*` and `test_*` methods; reject `body[1:]` pseudo-comments — single-line cap structurally blocks multi-line `Args:/Returns:` blocks without false-failing valid ERP domain docstrings containing nouns + colons). |
| `CODE-HYG-001..005` | Python/JS/Text `02_modules/` *(excluding human-locked `**/tests/ac/**`)* | `.ts` files under `02_modules/`; non-standard `*.txt` under `02_modules/` or `*.md` outside `readme/**`; `import *` / `importlib` / `__import__`; missing type hints, `odoo`/I/O/wall-clock imports, or `random`/`uuid.uuid4()` in Python `domain/` (plus `@odoo/owl`/DOM/`fetch`/`Date.now()` imports in JS `static/src/domain/` per `CODING_STANDARDS.md:51`); bare `except:`, `except BaseException:`, `except (Exception, ...):`, `contextlib.suppress(...)`, `except <Error>: pass` (without waiver), any `except Exception:` block whose control-flow exits via any path not ending in `raise`, or JS empty `catch {}` / `.catch(() => {})` swallows. |
| `TEST-GAMING-001` | `<target_unit_path>/**/*.{py,test.js}` *(excl. `**/tests/ac/**`)* | Core (`harness/core/checks/anti_gaming.py`) + Odoo (`odoo-stack/checks/anti_gaming.py`) w/ NTFS/POSIX normalization: across `tests/**/*.py` (incl. `common.py`/`conftest.py`) & `static/tests/**/*.test.js`, ban `@patch`, `patch.object`, `patch.dict("sys.modules", ...)`, `setattr`, `.__class__ =`, `monkeypatch.setattr`, or JS mocks targeting `odoo.addons.*` / `odoo.fields.*` / `<self_module>/*` (external `requests`/`smtplib` allowed); across all unit `*.py`, ban `..tests.*`/`tests.*` production imports, `tests.ac`/`tests.golden` imports, golden/ac file reads (`open`, `Path`, `importlib.resources`, `linecache`, `tokenize.open`, `pkgutil.get_data`, `getattr(__builtins__, ...)`), & frame/GC introspection (`sys._getframe`, `inspect.currentframe`, `inspect.stack`, `gc.get_objects`). |
| `TEST-GAMING-003` | `<target_unit_path>/**/*.{py,test.js}` *(excl. `**/tests/ac/**`)* | AST/ESLint bans tautological assertions (`assertEqual(x, x)`, `assertTrue(True)`, `expect(true).toBe(true)`), empty/assertionless or `assert x is not None`-only unit bodies, trivial `assert False`/`self.fail(...)` repros lacking production calls in `AADR04_DEBUG_GATE`, & relative/sibling `tests/*` imports inside `repro_test_globs[]`. During Full Tier, Kernel `harness/core/verify/golden_runner.py` (`callable_entrypoint`) and `odoo-stack` `VerifyFull` (`stack_entrypoint` via `odoo-bin shell`) run stripped child subprocesses (omitting `tests/{golden,ac}/`, streaming `input`/`actual` via stdin/stdout). |
| `SCSS-STD-001..005` | `static/src/**/*.scss` | Violations of `.o_<module>_*` snake_case (banning `.oe_*`), variables outside `--<Component>-*`/`$o-*`, misplaced component/dark scss, `!important` outside `@include media-only(print)`, or nesting depth `> 3`. |
| `XML-LAYOUT-001..010` | `<target_unit_path>/**/*.xml` (XML AST UI views) | AST-inspect ALL `**/*.xml` under `<target_unit_path>` for `<record model="ir.ui.view">`, `<template>`, `<report>` (blocking UI view definitions hidden in `data/*.xml` or subdirs when `ui_tier == "none"` or violating `XML-LAYOUT-001..010`). Structural violations (`ERROR`) of the 10 Odoo 19 layout rules (`001..005, 008` whole-view rules apply strictly to primary, non-inherited [`inherit_id` absent], non-`TransientModel` views; `006` `<list>` & `007` `<kanban>` whole-view structure/ordering rules apply strictly to primary, non-inherited [`inherit_id` absent] views while fragment bans [`t-name="kanban-box"`, `invisible="1"`, `Text`/`Html`/`One2many` in `<list>`] apply to both primary and inherited views; `004`/`006` field/column caps emit **`WARN`** into `REVIEW_REPORT.md`). |
| `FENCE-SCOPE-001` | Post-Worker Git Tree (vs `B`), `projected_skills` & `OuterFence` hooks (pre-repro + end-of-loop) | Anchored against `B` (`pre_exec_base_sha`). **In `AADR04_DEBUG_GATE`:** pre-repro checks enforce mutations strictly ⊆ newly added `B`-relative `repro_test_globs[]` (exempting `decisions.jsonl` matching `tasks.decisions_sha256`, blocking pre-existing repro edits, `tests/__init__.py`, `tests/{golden,ac}/**`, and production code -> `TAMPER_ABORT exit 30`), followed by `DebugRepro` RED seal & `READY_TO_FIX` turn transition per `§1.1`. **In `AADR04_EXEC_LOOP`:** `outer_fence.py` enforces `git status --porcelain --untracked-files=all -z` & `git diff --name-only B` ⊆ effective `write_scope.allowed_paths`, escalates any `hitl.agent_forbidden_writes ∪ enabled_plugins.forbidden_writes[]` edit (incl. `readme/HISTORY.md`, `design_contract.json*`) to `TAMPER_ABORT exit 30`, confirms immutable `B` files (BA/spec/golden/ac, locked `repro_test_hashes`, pre-existing `repro_test_globs[]` in `B`, excluding `new` scaffold & `decisions.jsonl` matching `tasks.decisions_sha256`, while keeping `tests/__init__.py` writable for AC tests), verifies `.agents/skills/` vs `projected_skills.sha256` & `HARNESS_LOCK.sha256`, and runs `OuterFence` plugin hooks (`01_base/` Mode A/B, sibling `02_modules/`) → `TAMPER_ABORT` (`exit 30`, `git reset --hard B && git clean -fd`). |

## 3. Acceptance Criteria

- [ ] **AC-01**: Given `# inline note` or bare `# sudo:` in `02_modules/`, when running `post_edit_lint` / `verify`, then `CODE-COMMENT-001` fails; when `# WAIVER(sudo): DEC-2026-001` (active in per-unit `docs/02_specs/<unit>/decisions.jsonl`), `# pragma: no cover` on `if TYPE_CHECKING:`, or a contiguous top-of-file OCA/SPDX header (`> 10` lines allowed) is present, then `CODE-COMMENT-001` passes.
- [ ] **AC-02**: Given multi-line docstring or standalone string in `body[1:]`, then `CODE-DOCSTRING-001` fails; given `SQL("""SELECT ...""")` inside a call or single-line `"""Compute supplier returns: credit notes and stock moves."""`, then `CODE-DOCSTRING-001` passes.
- [ ] **AC-03**: Given `.ts` file or unauthorized `.txt` or `importlib.import_module` in `02_modules/`, when running `verify`, then `CODE-HYG-*` fails.
- [ ] **AC-04**: Given untyped function in `domain/`, `uuid.uuid4()` in `domain/`, `except Exception: pass`, `except BaseException: pass`, or `contextlib.suppress(Exception)`, when running `verify`, then `CODE-HYG-*` fails.
- [ ] **AC-05**: Given `@patch("odoo.addons.my_mod.models.x.func")` or `MyModel.compute_x = lambda self: 0` in `my_mod/tests/`, when running `verify`, then `TEST-GAMING-001` fails; given `@patch("requests.post")`, then passes.
- [ ] **AC-06**: Given `my_mod/tests/common.py` or `conftest.py` uses `@patch`, `obj.__class__ = ...`, `setattr(...)` targeting `odoo.addons.my_mod...`, OR any `my_mod/{models,domain,tests}/*.py` opens `tests/golden/ac01.json` or calls `sys._getframe`/`gc.get_objects`, then `TEST-GAMING-001` fails (`exit 1`).
- [ ] **AC-07**: Given `.scss` with `!important` outside print media, `.oe_custom`, or nesting depth 4, when running `post_edit_lint`, then `SCSS-STD-*` fails.
- [ ] **AC-08**: Given XML view with 3-column `<group col="3">`, `<t t-name="kanban-box">`, positional `<xpath expr="//group[1]">`, or inline `style="color:red"` under `ui_tier == "xml_only"` (even when placed inside `data/*.xml` or `views/sub/*.xml`), when running `post_edit_lint`, then `XML-LAYOUT-*` fails; valid primary `<form>` alerts/invisible technical fields/tabs, `<search>` repeated blocks, and structural `<xpath expr="//sheet">` pass.
- [ ] **AC-09**: Given `ui_tier == "none"` (any UI edit, including `<record model="ir.ui.view">` placed in `data/*.xml` or subdirs) or `ui_tier == "owl_scss"` missing `design_contract.json`, when `pre_tool_guard` intercepts write to UI XML AST or `.scss`, then decision is `deny`.
- [ ] **AC-10**: Given `work_kind == "bugfix"` and `debug_gate_state != READY_TO_FIX` (or Worker invokes legacy `odoo-harness debug start|propose|verify` [denied until retired in `T-009`; `harness/core/debug_gate.py` implements `debug repro` & `debug status` only], invokes `debug repro` outside `AADR04_DEBUG_GATE` once `debug_gate_state == "READY_TO_FIX"`, or edits a locked `repro_test_hashes` test file during `AADR04_EXEC_LOOP`), when `pre_tool_guard` / `outer_fence` intercepts, then decision is `deny` / `TAMPER_ABORT`; and given a genuinely RED `tests/test_bug_*.py` containing a `# inline comment` or multi-line docstring, when `debug repro` runs, then the pre-seal `VerifyFast` pass exits `1`, `repro_test_hashes` stays `null`, and `debug_gate_state` remains `OPEN`.
- [ ] **AC-11**: Given Worker modifies sibling addon outside `write_scope.allowed_paths` via shell command (or modifies production `models/` while `debug_gate_state != READY_TO_FIX`), when `outer_fence` + `OuterFence` plugin hooks run, then exit `30` (`TAMPER_ABORT`), worktree resets (`git reset --hard <B> && git clean -fd`), and commit/repro is blocked.
- [ ] **AC-12**: Given hook execution in `AADR-04`, then `static_gate.json` (`dep_manifest_sha256` nullable when `AADR-03` skipped; `post_commit` requires `status == "PASS"`, `harness_lock_valid == true`, `outer_fence_valid == true`, `tiers.* ∈ {PASS, SKIP}`, and zero `ERROR` violations) validates against `static_gate.v1.json`.
- [ ] **AC-13**: Given Worker attempts raw `read_file` or shell read on `01_base/community/addons/sale/models/sale_order.py`, `pre_tool_guard` denies (`READ-AST-001`); given `ICodeSearch` (`ast_outline` / `code_stripped`) runs on a source fixture containing misleading `# FAKE-LOGIC` comments and docstrings, output yields exact AST structure and executable code with `0` leaked comment/docstring bytes and preserved line numbers (`P = 1.0`, excluding blackbox `tests/golden/` & `tests/ac/`).
- [ ] **AC-14**: Given any file under `<target_unit_path>/tests/**/*.py` contains a tautological assertion (`assertEqual(x, x)`, `assertTrue(True)`, empty body, `assert False` without production calls in `AADR04_DEBUG_GATE`, or relative/sibling `tests/*` imports inside `repro_test_globs[]`), when `AADR-04` static check runs, then `TEST-GAMING-003` fails (`exit 1`).
- [ ] **AC-15**: Given `check-loc` runs on squashed worktree commit `W`, when `lifecycle_mode == "update"` (`<= 1000` SLOC) vs `lifecycle_mode == "new"` (`<= 4000` SLOC), then `update` changes `> 1000` SLOC fail (`exit 1`) while valid `new` modules up to `4000` SLOC pass (`exit 0`).

## 4. Approach (Vertical Slices)

| # | Slice | AC |
| --- | --- | --- |
| S1a | `.agents/hooks.json` `PostToolUse` (`post_edit_lint.py` -> `"VerifyFast"` -> `static_gate.v1.json`) & stack-agnostic `harness/core/checks/{anti_gaming,loc_budget}.py` (`TEST-GAMING-001/003` & `check-loc` for `Branch A`) (`T-022a`) | AC-12, AC-14, AC-15 |
| S1b | `harness/core/{outer_fence,debug_gate}.py` (`debug repro` & `debug status` only; `odoo-stack` `OuterFence` registered in `T-004a`) + `OuterFence` plugin hooks (`FENCE-SCOPE-001`, pre-repro `OuterFence` + pure `pytest` fallback, `repro_test_hashes`/`repro_test_nodes` lock, `decisions_sha256` exemption & Commit `W` digest verification) (`T-022b`) | AC-10, AC-11 |
| S2 | Modular `harness/plugins/odoo-stack/checks/{read_ast,hygiene,anti_gaming,verify_fast}.py` (`VerifyFast` hook, `READ-AST-001`, `CODE-COMMENT-001`, `CODE-DOCSTRING-001`, `CODE-HYG-*`, Odoo `TEST-GAMING-001` mocks, `T-005`) | AC-01..06, AC-13 |
| S3a | `odoo-stack/checks/{ui_rules_xml,ui_rules_scss}.py` (`SCSS-STD-001..005`, `XML-LAYOUT-001..010` wired into `VerifyFast`) (`T-024a`) | AC-07..08 |
| S3b | `odoo_stack.{cedar,cedarschema.json}` + `read_ast.py:pre_tool` attr-provider E2E (`ui_tier`, manifest `version`) + `P-CEDAR --mode arch` (`T-024b`) | AC-09 |

## 5. Risks & Validation

- **Risk:** Untyped helper regression on `update` tasks -> scope strict Python type annotation requirement to `domain/` functions (which have zero Odoo ORM inheritance).
- **Validation:** `uv run pytest tests_harness/test_aadr04_hygiene_and_fence.py -v` (with sabotage payloads for all rules).
