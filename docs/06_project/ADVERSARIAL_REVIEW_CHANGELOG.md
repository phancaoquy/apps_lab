# Agentic Harness Architecture & Specs: Adversarial Review Changelog

Chronological log of all `16` adversarial review phases, locked architectural invariants, and the root-cause retrospective for `r11..r23` oscillation.

- **Scope:** Requirements, ADRs (`ADR-0002..ADR-0012`), specs (`aadr-00..aadr-10`), diagrams (`01..06` + splits), [`AGENTS.md`](../../AGENTS.md), [`harness/config.yaml`](../../harness/config.yaml), [`tasks.json`](tasks.json), and [`ste80-humanizer`](../../.agents/skills/ste80-humanizer/SKILL.md).
- **Traceability:** [`agentic_arch/README.md`](../05_workflows/agentic_arch/README.md), [`test_arch_spec_contracts.py`](../../tests_harness/test_arch_spec_contracts.py), [`test_arch_run_command_and_scope.py`](../../tests_harness/test_arch_run_command_and_scope.py), [`test_arch_fsm_and_verify.py`](../../tests_harness/test_arch_fsm_and_verify.py).

## 1. Chronological Review Phases

| Phase | Trigger & Scope | Verdict / Counts | Outcome |
| --- | --- | --- | --- |
| **Phase 1 (`AR-01..AR-18`)** | Pre-`T-000` architecture review (Waves 1 to 4) | `18` findings resolved | Dual-SHA (`W -> M -> R`), atomic `AADR08_MERGE_RELEASE`, `target_unit` micro-kernel, `T-000`, AST-safe `CODE-DOCSTRING-001`/`CODE-COMMENT-001`, `Module Initiate Grace`, S1+S2 vs S3 boundary. |
| **Phase 2 (`AR2-01..AR2-21`)** | Crypto/mechanical audit of Waves 1 to 4 | `11B / 9M / 1m` resolved | Fixed `R` preimage circularity, OS `.harness/merge_train.lock`, `HITL-4/5` fold, Core skills + `.agents/skills/` projection, Core `T-020` / `M0..M2` locks, `design_contract.v1.json` cleanup, Branch A passthrough, `XML-LAYOUT` scope. |
| **Phase 3 (`r1..r23`)** | Clean `agy` 3-lens loop (`Skeptic`, `Architect`, `Minimalist`) | `10B/18M/5m` to `bc=0` (`r11..r22`, exc. `r16` `bc=1`) | Binary `RunCommand` parser, `AADR04_DEBUG_GATE`, retry bounds, `VerifyFull..VerifyValidate` `try/finally`, SSH `.sig`, stripped `golden_runner.py`, rollback `prev_version` exclusion. |
| **Phase 4 (`r24..r25`)** | TDD reference proofs in `test_arch_spec_contracts.py` | `r24`: `BLOCKED` (`bc=1`); `r25`: `PASS` (`0B/0M/5m`) | Replaced prose edits with executable reference proofs + cross-doc tests (`ARCH-01..04`, `M-01..05`). |
| **Phase 5 (`QA-01..QA-19`)** | External `gemini-4-hydrogen-high` cold review | `BLOCKED` (`5B/13M/1m`) | Found 3 diagram/`AGENTS.md` regressions plus Core/Windows/rollback/spec gaps. |
| **Phase 6 (`F-01..F-09`)** | `ste80-humanizer` quarantined intake audit | `BLOCKED` as `P=1.0` (`5B/3M/1m`) | Unpatched `ste_check.py` broke 4/5 templates; ported `ste80-humanizer` as Guide-Only Soft Rule (`P < 1.0`) and retired `check-ste`/`OUT-STE-001`. |
| **Phase 7 (Freeze & TDD)** | Close `QA-01..QA-19` & `F-01..F-09` via TDD | Green (`17/17`, `8/8`, `5/5`, `STATE-*` `0` errors) | Synced Complete+Split diagrams (`split ⊆ complete`), deduplicated prose to SSOT, split `T-012b`, `T-020a/b`, `T-025a/b`, added `[a-z]?` task-ID regex. |
| **Phase 8 (`QA8-01..QA8-19`)** | Post-Phase-7 `agy_cli` 3-lens review | `BLOCKED` (`6B/11M/2m`), **Resolved** | Fixed `ACTIVE_PIPELINE` + `LR`/`TB` in 14 `.mmd` files, `tasks.json` typos, `12` Core + `1` verifiers count, `!context.fsm_active` Cedar mode, `--deployed-baseline none` isolation, Branch A rollback SHA. |
| **Phase 9 R1 (`R1-01..R1-12`)** | Bounded loop Round 1 (`agy_cli`) | `BLOCKED` (`1B/9M/2m`, `1` FP), **Resolved** | Aligned `READY_TO_FIX`, `!context.fsm_active` rules, `AADR-05` & `ui_quantitative` checks, Core stripped `pytest`, `T-018` sync, nested `smoke_probes`, split `pre_tool_guard/` & `validate_contract/`. |
| **Phase 9 R2 (`R2-01..R2-12`)** | Bounded loop Round 2 (`agy_cli`) | `BLOCKED` (`1B/6M/5m`), **Resolved** | Split interactive `in_write_scope` from `!hitl1_locked`, dropped `projected_stage_skills` from `RawRead`, excluded `current_task_id` from rollback guard, `--untracked-files=all -z`, `probe_profile` nullability. |
| **Phase 9 R3 (`R3-01..R3-17`)** | Bounded loop Round 3/3 (`agy_cli`) | `0B` (`9M/8m`; `qa_edge_cases_checked: false`) | Zero blockers across all 3 lenses; logged remaining non-blocking items ahead of `T-000..T-012b`. |
| **Phase 10 (`QA10-01..QA10-38`)** | Cross-family review (`claude-sonnet-5-5-high` + `gemini-4-hydrogen-high`) | `BLOCKED` (`1B/24M/13m`, `1` FP), **Resolved** | Added `AADR-00:AC-11` (`T-012b`), Cedar FFI `timeout_ms: 50`, TOCTOU check, TLC deadlock, fail-closed `exit 2`, `ac_contract` scope/DAG, `TEST-GAMING`, `requires_debug_open`, `receipt_seq`, `INIT --> CIRCUIT_OPEN`. |
| **Phase 11 (`QA11-01..QA11-16`)** | Post-`QA10` `agy_cli` check (Claude 429) | `BLOCKED` (`3B/9M/4m`), **Resolved** | Added `unit_path_globs[]`, `debug repro` `requires_debug_open: true`, `pwsh` splat block, `ui_rules_{xml,scss}.py` split, `repro_test_globs[]` locking, SQLite `next_receipt_seq()`, locked system reqs. |
| **Phase 12 (`QA12-01..QA12-14`)** | Post-`QA11` `agy_cli` check | `0B` (`7M/7m`), **Resolved** | Moved `loc_budget.py`/`AC-15` to Core (`T-022`), hardened validators, split `T-001a/b`, `T-004a/b`, `T-024a/b`, added `hitl.hash_requirements_md`, trimmed spec lines `<= 1350` chars. |
| **Phase 13 (`QA13-01..QA13-09`)** | Post-`QA12` `agy_cli` check (429 at line 62) | `BLOCKED` (`1B/6M/2m`), **Resolved** | Fixed bare `**/tests/{ac,golden}/**` glob, `forbid_rev_args`, POSIX `test_node`, ORM `stack_entrypoint` XOR, split `T-022a/b` & `T-008a/b`, `allow_unit_arg`, `aadr-09` retained keys. |
| **Phase 14 (`QA14-01..QA14-16`)** | 3-lens `cold_subagent` (`research`, `pro`) | `BLOCKED` (`2B/8M/6m`), **Resolved** | Registered `OuterFence` & `ReviewRender`/`ReviewValidate`, hardened `RunCommand` quoting/globs/trailing dots, expanded `agent_forbidden_writes`, split arch tests into 3 `<= 500`-SLOC modules. |
| **Phase 15 (`QA15-01..QA15-15`)** | Final `cold_subagent` check (Round 3/3) | `BLOCKED` (`1B/5M/9m`), **Resolved** | Class-level `shell=False` + glob ban, `(task_id, target_env)` `deploy_receipt.<target_env>.json`, Core vs `01_base/**` split, unit-relative `repro_test_hashes`, `git show <R\|M>:...`, dirty-tree guard (`29/29` pytest). |
| **Phase 16 (`QA16-01..QA16-08`)** | `round2_delta` via `REVIEW_BASELINE.json` (`17` paths) | `0B/3M/5m`, **Resolved (Option A)** | Synced `SKILL.md` to `work_kind`, `qa_review.{pre_tdd,post_code}.r<N>.json`, `blocker + major`, `null` on `post_code`; replaced `/grill-me` with `[GAP \| AMBIGUITY]`; added req/spec paths to rollback subset (`29/29` pytest). |

## 2. Core Architectural Invariants Locked

### Micro-Kernel & Sequencing (`QA-01`, `QA-08`, `QA-09`, `QA-18`)

- **Core `pre_tool_guard/` ownership (`T-012b`):** Houses `cedarpy` FFI, `run_command_parser.py`, and attr dispatch ahead of `T-016`/`T-003`/`T-004`; `T-024` keeps only `odoo_stack.{cedar,cedarschema.json}` and Odoo attr-provider.
- **Interactive separation (`R2-01`):** `!context.fsm_active` separates `target_unit_code` (`in_write_scope && !is_locked_repro_test`) from `!context.hitl1_locked` spec lock.
- **Schema registry (`QA-07`):** `qa_review.v1.json` lives in Core (`12` Core schemas, `17` active S1+S2 total) with `spec_bundle_sha256` on `pre_tdd`.
- **Stack-neutral policy & clean splits:** `core.cedar` uses `docs/02_specs/**/*.sig`; Phase C splits keep tasks inside PR/Commit caps (`T-020a/b`, `T-012b`, `T-025a/b`).

### FSM Safety, Windows Containment & Diagram Parity (`QA-02..05`, `QA-13`, `QA-16`)

- **Complete FSM edges:** `03_orchestrator_fsm.mmd` models `--> CIRCUIT_OPEN` (`9` failable states), `--> TAMPER_ABORT` (`10` active + `CIRCUIT_OPEN`), and `--> ABORTED` (`12` non-terminal states) with `split ⊆ complete`.
- **Sequence & ERD parity:** `04_inner_loop_sequence.mmd` runs `QAReview pre_tdd -> HITL-1` before `B` and `AADR04_DEBUG_GATE` before `AADR04_EXEC_LOOP`; `05b` restores `AADR00_PLUGIN_RESULT` and optional `AADR10_I18N_REPORT`.
- **Tamper containment:** [`aadr-00`](../04_plans/active/aadr-00-phase0-formal-verifier-plugins.md#L109) aligns with [`aadr-07`](../04_plans/active/aadr-07-idempotent-deploy-contracts-thin-fsm.md#L152-L157): unconditional `merge_train.lock` release, ancestry-guarded `pre_merge_main_sha` clear, retain non-null on mismatch (`--keep-main`).
- **Path normalization & retry reset:** `RunCommand` requires `paths_all_allowlisted` (`>= 1` path), NTFS/POSIX normalization, and `:(...)` magic rejection; `pre_exec_stage_attempts` resets on each forward stage exit.

### Rollback, Migrations & Anti-Gaming (`QA-10..12`, `QA-14`, `QA-15`)

- **Rollback fail-closed:** Any failure during `operation == "rollback"` records `ROLLBACK_FAILED` and opens non-unlockable `rollback_failed`.
- **`prev_version` lookup:** Reads latest prior receipt (`task_id != current_task_id`); zero receipts fail closed (`exit 2`) when `prior_releases >= 1`.
- **Migration & NULL checks:** `DOCS-006` requires `migrations/<new_version>/` for new schema breaks; `AADR-05:AC-12` checks stored columns only with mandatory `tests/ac/pre_upgrade_seed.json` (`migrations_checked: null` on `initial_uninstalled`).
- **Anti-gaming & plugin hooks:** `TEST-GAMING-001` blocks `..tests.*` imports and `linecache`/`tokenize.open`/`pkgutil.get_data`/`getattr(__builtins__, ...)`; `odoo-i18n` uses `priority: 30`.

### Skills, Diagrams & Anti-Loop Gate (`QA-06`, `F-01..F-09`, `Phase 16`)

- **Guide-only `ste80-humanizer`:** Retired `P = 1.0` `check-ste`/`OUT-STE-001`/`ste_lint.py`; `state_output.py` / `stop_gate.py` enforce `OUT-STATE-001..004` only.
- **Mermaid orientation standard:** `01`/`02`/`06` use `flowchart TD`; `03`/`03a`/`03c`/`05`/`05a`/`05b` use `direction TB`; `03b` uses `direction LR`; `DONE` stays outside `ACTIVE_PIPELINE`.
- **Anti-loop gate (`AADR-10:AC-08`):** `adversarial-review` emits `REVIEW_BASELINE.json` (`round1_full`/`round2_delta`), dispatches by `work_kind`, defines `blocking_count` as unresolved `blocker + major` on `qa_review.{pre_tdd,post_code}.r<N>.json`, caps loops at `2` rounds, and triggers Hard Stop `[GAP | AMBIGUITY]` on Round-2 blockers/majors.

## 3. Root-Cause Retrospective: Why `r11..r23` Oscillated

Contract rules were duplicated verbatim across `5` files (`agentic-harness-requirements.md`, `docs/03_adr/`, `docs/04_plans/active/`, `agentic_arch/README.md`, and ~`1,800`-char `tasks.json` titles). Every single-file edit created immediate parity drift in the other `4` files.

1. **Add executable reference contracts:** Moved logic assertions (`prev_version`, `RunCommand`, FSM graph, DAG) into pytest (`test_arch_spec_contracts.py`), eliminating prose speculation.
2. **Deduplicate to single-home SSOT (`QA-17`):** Keep detailed flags/schemas strictly in `docs/04_plans/active/aadr-*.md`; keep overview tables and `tasks.json` titles concise (`<= 140` chars).
