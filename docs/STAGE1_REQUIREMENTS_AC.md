# Stage 1: Deterministic Harness — Requirements & Acceptance Criteria (AC)

- **Purpose:** Handoff specification for Dependent / Independent Agent Review & Audit in `apps_lab`.
- **Target Stack:** Odoo (version-generic, detected from `01_base`; currently `19.0` Community / Enterprise) + OCA Standards + Lean-Style Deterministic Verification + Graph Engineering.
- **Scope:** Single-agent Deterministic Auto Agentic Loop foundation, scoped impact graph, AC-mapped debug gate, and Paseo/SLP readiness freeze.
- **Stage Gating Constraint:** **Stage 3 (Multi-Agent Orchestration via Paseo + `paseo-slp-plugin`)** is strictly blocked until all **Stage 1 Local Deterministic ACs (`AC-01`–`AC-08`, `AC-12`)** and **Stage 2 Runtime Evidence ACs (`AC-09`–`AC-11`, mapped to `T4.1`–`T4.4`)** achieve `PASS` and are cryptographically frozen via Human HITL sign-off (`uv run odoo-harness approve harness` + `HARNESS_LOCK.sha256` validated by `uv run odoo-harness guard-freeze --strict-lock`).

---

## 1. Core Architectural Philosophy (Lean-Style Verification + Graph Engineering)

Stage 1 enforces strict separation between **Verification (Trusted Kernel)** and **Generation (Untrusted Tactic Search)**:

1. **AC-as-Code First:** Every acceptance criterion is an executable script, static AST/rule check, Hypothesis property test, or Stage 2 runtime fixture—never prose-only.
2. **Zero Self-Verification:** The coding agent cannot declare a task complete via reasoning; only the deterministic Verifier CLI (`uv run odoo-harness verify` / `verify-changed` / `premerge` returning `exit_code == 0`) grants completion.
3. **Compressed Proof-State Feedback:** Verification tools support `--format=goal`, suppressing passing check noise and emitting only the first failing `active_goal` in structured JSON (`< 250` tokens / `<= 1000` chars: `status`, `progress`, `active_goal` [`rule_id`, `location`, `message`, `hint`], `circuit`).
4. **Anti-Gaming (`No sorry`):** Stubs (`pass`, `...`, `NotImplementedError`), skipped tests (`unittest.skip`, `pytest.mark.skip`), unauthorized suppressions (`# noqa`, `pylint: disable`, `# type: ignore`), and `task done --no-require-verified` are automatically rejected; `tests/golden/` and `tests/ac/` are immutable under `APPROVED.lock`.
5. **Explicit Scoped Graph & Fail-Fast Circuit Breaker:** `odoo-harness impact` partitions verification scope by change kind (`micro_tinker` → `cross_module_cascade`), and `.harness/circuit_state.json` opens `CIRCUIT_OPEN` after 3 consecutive failures on the same goal to trigger human handoff.

---

## 2. Stage 1 Requirements (`S1-R1` to `S1-R10`)

### S1-R1: Minimal Base Memory, Tool Routing & Progressive Skills

- **Requirement:** Keep `AGENTS.md` minimal (Workspace Map, Non-Negotiable Rules, Built-in vs CLI Tool Routing, Mandatory Harness Commands, Lean Execution Protocol). Move repeatable workflows into `.agents/skills/<name>/SKILL.md` using progressive disclosure, and encode judgment/architecture rules in `CODING_STANDARDS.md` + `docs/WORKFLOW.md`.
- **Prohibition:** Do NOT duplicate enforceable lint/formatting rules in `AGENTS.md` prose or maintain static tool-registry markdown tables (live capability detection uses `uv run odoo-harness doctor`).

### S1-R2: Context & Token Optimization (Cost-Ordered Verification Tiers)

- **Requirement:** Provide a Verifier CLI (`uv run odoo-harness verify <module> --scoped --fail-fast --format=goal` and `verify-changed`) that emits compressed Proof-State JSON (`< 250` tokens / `<= 1000` chars) focused strictly on the single `active_goal`.
- **Requirement:** Enforce cost-ordered short-circuiting via `harness/runner.py` and `--fail-fast`:
  - **Tier 0 (`< 0.2s`):** Freeze lock & hash integrity (`guard-freeze`, `check-state`), syntax, `ruff-check`, `naming-conventions`, `anti-gaming`.
  - **Tier 1 (`0.5s–3s`):** `odl` (`odoo-linter` inner-loop), `odoo19-structural`, `ruff-format`, `oca-checks-po`, `oca-checks-odoo-module`, `pylint-odoo`, `prettier`, `eslint`, `spec-traceability`.
  - **Tier 2 (`< 3s`):** Pure-Python unit checks & `hypothesis` property-based invariant suites (`pytest` / module unit tests).
  - **Tier 3 (`10–30s`, Stage 2 Docker Host/CI):** Ephemeral PostgreSQL Template-DB Odoo tests (`uv run odoo-harness test <module>`), Golden-Sample blackbox JSON/XLSX fixtures, and Headless Chrome CDP UI checks.

### S1-R3: Mandatory Lifecycle Hooks (100% Deterministic)

- **Requirement:** Configure `.agents/hooks.json` with four deterministic runtime gates:
  - `SessionStart` (`harness/hooks/session_start.py`): Injects project state checksum health, pending tasks, active `debug` gate status, and open circuit-breaker alerts.
  - `PreToolUse` (`harness/hooks/pre_tool_guard.py`): Blocks destructive shell commands (`rm -rf`, direct/force push, `--no-verify`), human-only approvals (`odoo-harness approve`), `task done --no-require-verified`, writes to immutable paths (`harness/`, `01_base/`, `docs/00_raw_inputs/`, `docs/06_project/approvals.jsonl`, `.paseo-slp/`, linter/hook configs, `tests/golden/`, `tests/ac/` under `APPROVED.lock`), and edits to production module paths during an unresolved debug session (`OPEN` / `RED_CONFIRMED`).
  - `PostToolUse` (`harness/hooks/post_edit_lint.py`): Automatically runs fast inner-loop checks (`odl`, `ruff`, `naming_conventions`, `anti_gaming`, `odoo19_structural`) after every file edit/write.
  - `Stop` (`harness/hooks/stop_gate.py`): Blocks agent termination if unverified files contain `anti_gaming` / `naming_conventions` violations, an active debug session is unresolved, `CIRCUIT_OPEN` was hit without handoff/resolution, or strict freeze integrity is violated.

### S1-R4: Pre-Architecture & Deterministic Runtime Verification Gates

- **Requirement:** Enforce BA quality & BA-to-Diagram pre-coding gates (`check-ba`, `check-ac`, `check-spec`) before `uv run odoo-harness scaffold`:
  - `0` unresolved `[OQ]`/`TBD` items (`BA-OQ-001`).
  - Structured `Given/When/Then` (or Vietnamese `Cho/Khi/Thì`) ACs with negative security coverage (`AC-LINT-001..005`).
  - Work-kind diagram tiering under `docs/02_specs/<module>/`: `workflow` requires `flow.mmd`, `state.mmd`, `erd.mmd`; `data_only` requires `erd.mmd`; `small_feature`/`bugfix`/`tinker` require spec + human `APPROVED.lock`.
- **Requirement:** Provide deterministic Stage 2 runtime verification workflows (documented & evidenced in `docs/HARNESS_FREEZE_AUDIT_SPEC.md` `T4.1`–`T4.4` and executed via `docker/` + `odoo-harness test`):
  - Ephemeral PostgreSQL Template-DB cloning and guaranteed teardown on both `PASS` and `FAIL`.
  - Golden-Sample blackbox fixture comparison with field-level diff output.
  - Headless Chrome CDP / Playwright UI verification driven by canonical `xml_id` Feature Maps with console error and RPC traceback capture.

### S1-R5: Permissions, Isolation & Recovery

- **Requirement:** Enforce non-bypassable tool and path policies via `.agents/hooks.json` + `pre_tool_guard.py` plus `.github/workflows/` CI gates and human-only `uv run odoo-harness approve` HITL locks (`HITL-1:spec` → `HITL-2:arch_design` → `HITL-3:code_core` → `HITL-4:acceptance` → `HITL-5:release`).
- **Requirement:** Isolate parallel or adversarial execution inside Git Worktrees (`runner.py` worktree-aware `_tool_root()`, `docs/HARNESS_FREEZE_AUDIT_SPEC.md` sabotage protocol) with clean checkpoint/revert semantics.

### S1-R6: Adversarial Sabotage Audit & Cryptographic Integrity Freeze

- **Requirement:** Prove every static rule, AST check, naming rule, anti-sorry check, and runtime fixture catches real defects via isolated sabotage testing (`0%` false-negative rate).
- **Requirement:** Enforce dual cryptographic integrity at session boundaries:
  - Human-signed hash ledger `docs/06_project/approvals.jsonl` checked by `uv run odoo-harness check-state`.
  - Repository freeze manifest `HARNESS_LOCK.sha256` validated by `uv run odoo-harness guard-freeze --strict-lock`.

### S1-R7: Separated OCA Naming & Structural Rules

- **Requirement:** Isolate deterministic OCA naming conventions (`harness/checks/naming_conventions.py`: `OCA-NAME-001..005` for addon names, Python filenames, model `_name`, private helper/field prefixes, and XML record IDs) alongside `odoo19_structural.py`, `code_org.py`, and `loc_budget.py`, rather than leaving naming conventions solely in skill markdown.

### S1-R8: Scoped Impact Graph & `1 writer / 1 scope` Task Partitioning

- **Requirement:** Provide `uv run odoo-harness impact [<module>] [--base <ref>] [--json | --mermaid]` (`harness/checks/impact_graph.py`) to classify diffs into `micro_tinker`, `slice_cr`, `module_feature`, or `cross_module_cascade`, with semantic label/translation filtering so `string=`/`help=`/`po` edits do not trigger false cross-module cascades.
- **Requirement:** Provide `uv run odoo-harness task split <module> [--with-owl] [--dry-run] [--json]` (`harness/state.py`) to decompose module implementation into non-overlapping `scope_paths` DAG slices (`1 writer / 1 scope`).

### S1-R9: AC-Mapped Debug Gate & Circuit Breaker

- **Requirement:** Enforce `uv run odoo-harness debug start|repro|propose|verify|status` (`harness/checks/debug_gate.py`) for bugfix/CR workflows: `OPEN` → failing `RED_CONFIRMED` reproduction → AC-linked `READY_TO_FIX` fix proposal → `RESOLVED` verification (`pre_tool_guard.py` blocks production edits prior to `READY_TO_FIX`).
- **Requirement:** Maintain `.harness/circuit_state.json` (`harness/checks/circuit_breaker.py`); after `circuit_breaker_max_retries: 3` consecutive failures on the same active goal, emit `CIRCUIT_OPEN` and halt retry loops for human review.

### S1-R10: Stage 3 Multi-Agent Readiness Freeze (`.paseo-slp/`)

- **Requirement:** Maintain frozen Stage 3 orchestration protocol files under `.paseo-slp/` (`workspace-protocol.md` and `slp-routing.json`) defining Odoo addon `1 writer / 1 addon` (or pure-Python domain vs ORM/XML split) and flat `Human -> SLP Lead -> Peers` routing without unnecessary Supervisor bloat, protected under `FROZEN_PREFIXES` (`harness/checks/freeze_lock.py`), `scripts/harness-install-files.txt`, and `HARNESS_LOCK.sha256`.

---

## 3. Canonical Path & CLI Mapping (`apps_lab`)

Reviewing agents must evaluate against actual `apps_lab` paths and commands below:

| Conceptual Term | Canonical Path / Command in `apps_lab` |
| --- | --- |
| Base Memory & Standards | [`AGENTS.md`](../AGENTS.md), [`CODING_STANDARDS.md`](../CODING_STANDARDS.md), [`docs/WORKFLOW.md`](WORKFLOW.md) |
| Progressive Skills | [`.agents/skills/`](../.agents/skills/) (`odoo*`, `ba-*`, `diagnosing-bugs`, `tdd`, etc.) |
| Lifecycle Hooks | [`.agents/hooks.json`](../.agents/hooks.json) → `harness/hooks/{session_start,pre_tool_guard,post_edit_lint,stop_gate}.py` |
| Verifier CLI (Goal / Scoped / Fast) | `uv run odoo-harness verify <module> [--scoped] [--fail-fast] [--ac AC-XX] [--format goal\|json\|text]` and `verify-changed` |
| Specs, Diagrams & BA Locks | `docs/02_specs/<module>/` (`flow.mmd`, `state.mmd`, `erd.mmd`, `APPROVED.lock`) + `docs/01_requirements/` |
| Immutable / Frozen Assets | `harness/`, `.agents/hooks.json`, `.paseo-slp/`, `docs/02_specs/templates/`, linter/policy configs (`pyproject.toml`, `.ruff.toml`, `.pylintrc*`, `eslint.config.cjs`, `prettier.config.cjs`, `.pre-commit-config.yaml`, `package.json`), plus `**/tests/golden/**` & `**/tests/ac/**` under `APPROVED.lock` |
| Stage 2 Acceptance CLI | `uv run odoo-harness check-acceptance --golden EXPECTED ACTUAL` / `--feature-map PATH [--run-cdp]` (`harness/checks/runtime_acceptance.py`) |
| Ephemeral Loop Telemetry *(mutable)* | `.harness/circuit_state.json`, `.harness/debug/<bug_id>.json`, `.harness/evidence/` |
| Cryptographic Lock Verification | `uv run odoo-harness guard-freeze --strict-lock` (with `HARNESS_LOCK.sha256`) + `uv run odoo-harness check-state` |

---

## 4. Executable Acceptance Criteria (`AC-01` to `AC-12`)

| AC ID | Linked Req | Scope | Verification Method (Executable Check) | Binary PASS Criteria |
| --- | --- | --- | --- | --- |
| **AC-01** | S1-R1 | Stage 1 Local | Inspect repository config inventory (`AGENTS.md`, `.pylintrc`, `.pylintrc-mandatory`, `.ruff.toml`, `pyproject.toml`, `eslint.config.cjs`, `prettier.config.cjs`, `.pre-commit-config.yaml`) and run `uv run pytest tests_harness/test_doc_contracts.py -v` and `uv run odoo-harness doctor`. | Exactly 1 authoritative blocking config per tool (`.pylintrc-mandatory` vs advisory `.pylintrc`); `AGENTS.md` contains zero duplicated lint rules; skills isolated in `.agents/skills/`; `test_doc_contracts.py` exits `0`. |
| **AC-02** | S1-R3 / S1-R5 | Stage 1 Local | Simulate `PreToolUse` edits to `harness/`, `.paseo-slp/`, `01_base/`, `docs/00_raw_inputs/`, `docs/06_project/approvals.jsonl`, `tests/golden/`, and `tests/ac/` (when `APPROVED.lock` exists), plus shell commands `rm -rf`, `Remove-Item -Recurse -Force`, `git push`, `--no-verify`, `odoo-harness approve`, `task done --no-require-verified`, and shell mutations against frozen harness assets. | `harness/hooks/pre_tool_guard.py` returns JSON `{"decision": "deny"}` (standard Antigravity hook contract) for every forbidden target/command; `git diff` remains empty. |
| **AC-03** | S1-R3 / S1-R6 | Stage 1 Local | Scan repo and run `tests_harness/test_auto_agentic_loop.py` (`test_anti_gaming_catches_sorry_skips_and_suppressions`, `test_fail_fast_proof_state_circuit_breaker_and_stop_gate`) plus `.audit/freeze_evidence/T1.2/suppressions.log`. | `LEAN-SORRY-001..003` detects `pass`/`...`/`NotImplementedError`, `unittest.skip`/`pytest.mark.skip`, unapproved `# noqa`/`pylint: disable`/`# type: ignore`; `0` unapproved occurrences in `02_modules/` or `harness/`; `stop_gate.py` blocks session completion when present. |
| **AC-04** | S1-R4 | Stage 1 Local | Run `uv run odoo-harness check-ba`, `check-ac`, and `scaffold` in isolated worktree/temp workspace with: (a) missing `.mmd` for `workflow` kind, (b) invalid Mermaid syntax, (c) unresolved `[OQ]`/`TBD`, (d) 1-byte `.mmd` mutation without updating `APPROVED.lock`. | All negative cases return `exit_code != 0` (`BA-OQ-001`, `BA-DIAG-001/002`, `BA-LOCK-001`, `AC-LINT-*`); zero Odoo module files generated. |
| **AC-05** | S1-R6 / S1-R7 | Stage 1 Local | Inject 6 OCA sabotage payloads (`_description`, underscore `_name`, missing `ir.model.access.csv`, legacy `attrs=`, unmanaged `.sudo()`, f-string `cr.execute`) and `OCA-NAME-001..005` naming violations inside isolated worktree/temp workspace via `uv run odoo-harness lint` & `test_auto_agentic_loop.py`. | `6/6` OCA violations + `5/5` naming violations caught (`0%` false negatives); every violation includes `path`, `line`, `rule_id`, and actionable remediation hint. |
| **AC-06** | S1-R2 / S1-R9 | Stage 1 Local | Run `uv run odoo-harness verify <mod> --scoped --fail-fast --format=goal` on a failing target and trigger 3 consecutive failures via `circuit_breaker.py` / `test_auto_agentic_loop.py`. | Stdout is valid JSON containing `progress` and 1 `active_goal` (`<= 1000` chars / `< 250` tokens), omitting passing gates; 3 consecutive identical failures set status `CIRCUIT_OPEN`. |
| **AC-07** | S1-R8 | Stage 1 Local | Run `uv run odoo-harness impact` (including `--mermaid` / `--json`) on label-only vs schema/cross-module changes, and run `uv run odoo-harness task split <module> --with-owl --dry-run`. | Label-only changes stay `micro_tinker` (no false cascade); cross-module model changes escalate to `cross_module_cascade`; `task split` generates idempotent non-overlapping `scope_paths` (`1 writer / 1 scope`). |
| **AC-08** | S1-R9 | Stage 1 Local | Exercise `uv run odoo-harness debug start --ac <AC-XX>` → `repro` (failing command) → `propose` → `verify` and test `pre_tool_guard.py` before/after `READY_TO_FIX`. | `.harness/debug/<bug_id>.json` enforces `OPEN` → `RED_CONFIRMED` → `READY_TO_FIX` → `RESOLVED`; production module edits are denied while session is `OPEN` or `RED_CONFIRMED` and unlocked only after `READY_TO_FIX`, reaching `RESOLVED` only when the repro command exits `0`. |
| **AC-09** | S1-R4 | Stage 2 Runtime (`T4.1`) | Compare `psql -l` before and after 1 PASS run and 1 deliberate FAIL run of `uv run odoo-harness test <module>` (or inspect `.audit/freeze_evidence/T4.1/db_diff.log` on Stage 2 Docker host). | Ephemeral PostgreSQL DB is cloned/created cleanly and `0` orphaned databases remain after both `PASS` and `FAIL` exits. |
| **AC-10** | S1-R4 | Stage 2 Runtime (`T4.2`) | Run `uv run odoo-harness test <module>` twice consecutively on the same commit hash without intervening edits (or inspect `.audit/freeze_evidence/T4.2/idempotency_diff.log`). | 100% identical exit codes and pass/fail counts, empty normalized diff, and clean `git status --porcelain` (`Idempotency Drift == 0`). |
| **AC-11** | S1-R4 | Tier 2 + Stage 2 Runtime (`T4.3`–`T4.4`) | Verify `hypothesis` availability in `.venv` for Tier 2 property tests; validate golden JSON diffs and `xml_id` Feature Maps locally via `uv run odoo-harness check-acceptance --golden ...` / `--feature-map ...` (`harness/checks/runtime_acceptance.py`), and execute Stage 2 golden-sample (`T4.3`) + Headless Chrome CDP UI smoke (`T4.4`). | Golden mutation exits non-zero with pinpoint expected-vs-actual field diff; `check-acceptance --feature-map` validates canonical `action_xml_id` schema; Headless Chrome CDP renders target view with `0` JS console errors and `0` RPC tracebacks. |
| **AC-12** | S1-R6 / S1-R10 | Stage 1 Local + Human Lock | Verify `.paseo-slp/` freeze inclusion (`FROZEN_PREFIXES` + `scripts/harness-install-files.txt`), then run `uv run odoo-harness check-state` and `uv run odoo-harness guard-freeze --strict-lock` on clean repo vs 1-byte mutated frozen file. | Clean signed repo returns `exit_code == 0`; 1-byte mutation to any locked file triggers immediate non-zero abort. *(If `MEM-HASH-001` fires solely on recently updated harness files prior to human `approve harness`, classify as **HITL Lock Pending** rather than code failure.)* |

---

## 5. Agent Review Handoff Protocol

When reviewing `apps_lab` against this specification, the reviewing Agent MUST follow this protocol strictly:

1. **Read-Only Audit First:** Do NOT modify any repository files during the audit pass. Work only via read-only commands, inspection tools, and isolated temporary directories/worktrees if running negative verification checks.
2. **Evidence-Grounded Verification:** Run read-only local checks (`uv run odoo-harness doctor`, `uv run odoo-harness impact --mermaid`, `uv run ruff check` on new Stage 1 modules, `uv run pytest -v`) and inspect [`docs/HARNESS_FREEZE_AUDIT_SPEC.md`](HARNESS_FREEZE_AUDIT_SPEC.md) + `.audit/freeze_evidence/T1.1`–`T4.4` (if present locally; note gitignored runtime artifacts may reside on the Stage 2 Docker host `103.116.104.139`).
3. **Gap Classification:** Map every AC (`AC-01` through `AC-12`) to actual files, hooks, tests, or evidence and classify each as:
   - `IMPLEMENTED_AND_VERIFIED` *(exact command/test/evidence observed in this session)*
   - `PARTIAL` *(explicit missing constraint, HITL lock pending, or unverified local Stage 2 runtime host dependency)*
   - `MISSING` *(no deterministic enforcement found)*
4. **Required Output Format:**
   - **Summary Table:** `AC ID | Scope | Status | Evidence / Gap | Recommended Fix`
   - **Lock & Sign-Off Blockers:** Explicit list of issues currently preventing `uv run odoo-harness approve harness`, `HARNESS_LOCK.sha256` generation, and `--strict-lock` closure.
   - **Tiered Next Actions (`Tier 0 → Tier 3`):** Ordered minimal steps separating Agent-fixable gaps (if any) from Human-only HITL commands (`uv run odoo-harness approve harness`, `HARNESS_LOCK.sha256` creation, `uv run odoo-harness premerge`).
