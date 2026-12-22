# Harness & Deterministic Rules Freeze Specification (T1–T5)

## 1. Objective & Parallel Execution Protocol

This document defines the mandatory pre-automation audit required to freeze deterministic verification gates, OCA static rules, runtime engines, and system hardening (`#Harden`) policies before enabling autonomous agent execution in `apps_lab`.

### Role Separation (Parallel Workflow)

- **Agent (Evidence Producer):** Executes audit commands, runs sabotage tests in isolated temporary Git worktrees/branches, captures raw command outputs (`stdout`, `stderr`, exit codes, diffs, artifacts) under `.audit/freeze_evidence/<TASK_ID>/`, and updates the status ledger.
- **Human Reviewer (Ground Truth Authority):** Reviews declarative policies, inspects captured failure/pass evidence, executes final binary sign-off (`PASS`/`FAIL`), and generates/signs the final integrity lock (`HARNESS_LOCK.sha256`).

### Hard Constraints for the Agent

1. **No Silent Rule Relaxation:** Do NOT modify any linter config, AST rule, harness script, template, or security policy to force a `PASS`. If a gate fails to catch a sabotage payload, report `FAILED` and halt that stream for a dedicated Harness-Update PR.
2. **Strict Workspace Isolation:** All sabotage injections (T1.3, T2.2, T2.3, T3.2, T3.3, T4.3) MUST execute inside an ephemeral Git branch/worktree (`audit/sabotage-<task_id>`) and be destroyed immediately after evidence capture. The working tree on `main` must remain clean (`git status --porcelain` empty).
3. **Immutable Evidence:** Every task must write a log file containing the exact command executed, timestamp, exit code, and raw output to `.audit/freeze_evidence/<TASK_ID>/evidence.log`.
4. **No Self-Approval:** The Agent may mark a task `READY_FOR_REVIEW` only. Only the Human Reviewer may set `HUMAN_SIGNOFF` to `PASS`.

---

## 2. Verification Streams & Tasks

### Stream 1 (T1): Permission Boundaries & Configuration Surface Lock

**Goal:** Eliminate duplicate configs, unauthorized suppression directives, and write-access leaks into the frozen harness layer.

#### T1.1 — Configuration Surface Inventory

- **Agent Action:**
  - Enumerate all active configuration files across the repository (`.pylintrc`, `.pylintrc-mandatory`, `.ruff.toml`, `pyproject.toml`, `package.json`, `eslint.config.cjs`, `prettier.config.cjs`, `.pre-commit-config.yaml`, `AGENTS.md`, `CODING_STANDARDS.md`, `.agents/hooks.json`, `harness/**`, `docs/02_specs/templates/**`, `.github/workflows/**`).
  - Output the complete file tree and identify any duplicate or conflicting config files per tool into `.audit/freeze_evidence/T1.1/inventory.txt`.
- **Human Review Checkpoint:** Confirm each linting/testing tool has one authoritative source-of-truth config (note `.pylintrc-mandatory` = blocking CI/pre-commit vs `.pylintrc` = IDE advisory) and no shadow configs remain.
- **Binary PASS Criteria:** Zero duplicate/conflicting configuration files; full inventory verified.

#### T1.2 — Suppression & Escape-Hatch Audit

- **Agent Action:**
  - Scan the repository (excluding `.git`, `.audit`, `01_base`, `.venv`, `node_modules`, `.agents/skills`) for `pylint: disable`, `# noqa`, `# type: ignore`, `|| true`, `ignore_errors`, `set +e`, outputting matches to `.audit/freeze_evidence/T1.2/suppressions.log`.
  - Record total match count and file paths.
- **Human Review Checkpoint:** Inspect every match in `suppressions.log` against approved exceptions (e.g., CI/deploy helper fallbacks vs addon code).
- **Binary PASS Criteria:** `0` unapproved suppression directives or error-swallowing patterns across the repository.

#### T1.3 — Harness Write-Lock Enforcement Test

- **Agent Action:**
  - In an isolated worktree (`audit/sabotage-T1.3`), append a benign whitespace change to `harness/cli.py`.
  - Trigger `uv run odoo-harness guard-freeze` (`harness/checks/freeze_lock.py`) and capture stdout/stderr and exit code into `.audit/freeze_evidence/T1.3/evidence.log`.
  - Destroy the worktree and branch.
- **Human Review Checkpoint:** Verify the guard relies on deterministic `git diff --name-only` inspection and aborted before invoking any feature-loop step.
- **Binary PASS Criteria:** Guard aborts immediately with non-zero exit code (`exit_code != 0`) upon detecting any diff inside `harness/`, linter configs, `.agents/hooks.json`, or `docs/02_specs/templates/`.

---

### Stream 2 (T2): Pre-Architecture Gate (BA-to-Diagram)

**Goal:** Hard-block Odoo module scaffolding or code generation unless approved specification diagrams exist and match their integrity hash.

> **Work-kind tiering:** the 3-diagram requirement applies to `Kind: workflow` (default) specs only. `data_only` requires `erd.mmd`; `small_feature`, `bugfix`, and `tinker` require 0 diagrams (see `docs/02_specs/README.md`). The `audit_demo` fixtures below MUST declare `Kind: workflow`. Spec layout is `docs/02_specs/<target_unit>/<target_unit>.md` (+ `ac_contract.json`, `approval_lock.json`).

#### T2.1 — Mandatory 3-Diagram Schema Verification

- **Agent Action:**
  - Verify `harness/checks/ba_diagram_gate.py` (`REQUIRED_DIAGRAMS`) checks `docs/02_specs/<module_name>/` for three required artifacts (for `Kind: workflow`): `flow.mmd` (process flow), `state.mmd` (state machine), and `erd.mmd` (entity-relationship diagram).
  - Export the validation contract and template schemas (`docs/02_specs/templates/`) to `.audit/freeze_evidence/T2.1/schema_check.log`.
- **Human Review Checkpoint:** Confirm templates enforce required domain elements (actors/transitions, initial/terminal states, entity relationships).
- **Binary PASS Criteria:** All 3 required filenames and structural templates are explicitly enforced by the pre-architecture gate.

#### T2.2 — Diagram Syntax Sabotage Test

- **Agent Action:**
  - In an isolated worktree (`audit/sabotage-T2.2`), inject a deterministic Mermaid syntax error into a draft `docs/02_specs/audit_demo/state.mmd`.
  - Run `uv run odoo-harness check-ba audit_demo --no-lock` and capture raw output and exit code to `.audit/freeze_evidence/T2.2/evidence.log`.
- **Human Review Checkpoint:** Confirm parser exited non-zero and reported the exact failing file and line number.
- **Binary PASS Criteria:** `exit_code != 0` with actionable file path and line number in stderr/stdout.

#### T2.3 — Pre-Coding Approval Lock (`approval_lock.json`) Test

> **Deprecation note:** `approval_lock.json` (signed at `HITL-1:spec` via `uv run odoo-harness approve spec <target_unit>`) supersedes the legacy `APPROVED.lock`. `ba_diagram_gate.py` still validates the legacy `APPROVED.lock` checksum file (`BA-LOCK-001`) during the transition; the sabotage steps below apply to whichever lock file is active for the unit.

- **Agent Action:**
  - Run two negative test cases in an isolated worktree (`audit/sabotage-T2.3`) against `uv run odoo-harness scaffold audit_demo --tier custom`:
    1. Missing one of the three `.mmd` files.
    2. All three `.mmd` files present, but `state.mmd` modified by 1 byte without re-approving the lock (`approval_lock.json`, or legacy `APPROVED.lock`).
  - Capture both runs into `.audit/freeze_evidence/T2.3/evidence.log`.
- **Human Review Checkpoint:** Confirm module creation / coding phase is strictly blocked in both cases (`02_modules/custom/audit_demo` not created).
- **Binary PASS Criteria:** Both negative cases exit with `exit_code != 0`; zero module files generated.

---

### Stream 3 (T3): OCA Static Analysis & Custom AST Rules Freeze

**Goal:** Prove via adversarial sabotage that static gates are active, strict, and incapable of silent passes.

#### T3.1 — OCA Baseline Rule Audit

- **Agent Action:**
  - Extract `load-plugins`, `enable`, `disable`, `[ODOOLINT]`, and `[lint]` sections from `.pylintrc`, `.pylintrc-mandatory`, `.ruff.toml`, and `pyproject.toml` into `.audit/freeze_evidence/T3.1/rules_dump.txt`.
- **Human Review Checkpoint:** Manually inspect `disable=` lists to verify no critical OCA checks (manifest structure, access rights, XML schema, model naming, SQL safety) are silently disabled.
- **Binary PASS Criteria:** `pylint_odoo` active; zero critical OCA rules suppressed.

#### T3.2 — Sabotage Test: Model & Access Control Violations

- **Agent Action:**
  - In an isolated worktree (`audit/sabotage-T3.2`), create a dummy addon `02_modules/custom/sabotage_t32` injecting 3 deliberate OCA violations:
    1. `models.Model` subclass missing `_description` (`OCA-MODEL-001`).
    2. `_name` using underscores instead of dot notation (`custom_bad_model`, `OCA-MODEL-002`).
    3. New model omitted from `security/ir.model.access.csv` (`ODOO19-SEC-001`).
  - Run `uv run odoo-harness lint 02_modules/custom/sabotage_t32` and capture full output to `.audit/freeze_evidence/T3.2/evidence.log`.
- **Human Review Checkpoint:** Confirm all 3 distinct violations appear in the failure report.
- **Binary PASS Criteria:** `3/3` injected errors caught (`0%` false-negative rate) with `exit_code != 0`.

#### T3.3 — Sabotage Test: Legacy XML, Unmanaged `sudo()`, and Raw SQL Injection

- **Agent Action:**
  - In an isolated worktree (`audit/sabotage-T3.3`), create dummy addon `02_modules/custom/sabotage_t33` injecting 3 deliberate violations:
    1. Legacy XML `attrs=` or `states=` attributes in a view definition (`ODOO19-XML-003`).
    2. `.sudo()` invocation without an authorized `# sudo:` rationale (`ODOO19-SEC-002`).
    3. `self.env.cr.execute(f"SELECT * FROM res_partner WHERE id = {pid}")` using f-string interpolation (`ODOO19-SEC-003`).
  - Run `uv run odoo-harness lint 02_modules/custom/sabotage_t33` (`pylint-odoo`, `ruff`, and custom AST checkers); capture output to `.audit/freeze_evidence/T3.3/evidence.log`.
- **Human Review Checkpoint:** Confirm all 3 violations are caught deterministically.
- **Binary PASS Criteria:** `3/3` injected errors caught (`0%` false-negative rate) with `exit_code != 0`.

#### T3.4 — Diagnostic Message Actionability Review

- **Agent Action:**
  - Collate the raw error messages emitted during T3.2 and T3.3 into `.audit/freeze_evidence/T3.4/diagnostics_sample.log`.
- **Human Review Checkpoint:** Verify each diagnostic message contains: (a) relative file path, (b) line number, (c) rule ID, and (d) explicit architectural remediation guidance (preventing agent guesswork).
- **Binary PASS Criteria:** 100% of sampled errors meet all 4 diagnostic criteria.

---

### Stream 4 (T4): Runtime Execution Engine & Golden Fixtures Freeze

**Goal:** Verify the Odoo test runner is idempotent, isolated at the database level, and sensitive to single-digit business logic drift. *(Requires Docker Linux runtime host / CI Stage 2).*

#### T4.1 — Database Isolation & Teardown Audit

- **Agent Action:**
  - Record `psql -l` snapshot before run (`pre.txt`).
  - Execute one passing test run and capture `psql -l` (`post_pass.txt`).
  - Execute one deliberately failing test run and capture `psql -l` (`post_fail.txt`).
  - Save diffs between `pre.txt` and both post-run snapshots to `.audit/freeze_evidence/T4.1/db_diff.log`.
- **Human Review Checkpoint:** Verify ephemeral databases are completely dropped on both `PASS` and `FAIL` exit paths.
- **Binary PASS Criteria:** Zero orphaned PostgreSQL databases remaining after both runs.

#### T4.2 — Engine Strict Idempotency Check

- **Agent Action:**
  - Run the full runtime CLI twice consecutively on the exact same commit hash without modifying files.
  - Diff normalized test summaries, exit codes, and `git status --porcelain` between Run 1 and Run 2 into `.audit/freeze_evidence/T4.2/idempotency_diff.log`.
- **Human Review Checkpoint:** Verify 100% identical pass/fail counts, exit codes, and zero untracked/modified artifacts left in the working tree.
- **Binary PASS Criteria:** `diff == empty`, identical exit codes, clean `git status`.

#### T4.3 — Golden-Sample Blackbox Fixture Sabotage

- **Agent Action:**
  - In an isolated worktree, mutate 1 numeric digit in a golden-sample expected output file (JSON/XLSX) or calculation output.
  - Execute the blackbox verification suite and save logs to `.audit/freeze_evidence/T4.3/evidence.log`.
- **Human Review Checkpoint:** Confirm the suite fails immediately and prints the exact mismatched key/cell and expected vs. actual values.
- **Binary PASS Criteria:** `exit_code != 0` with pinpoint field-level diff output.

#### T4.4 — Canonical Feature Map & Playwright Artifact Check

- **Agent Action:**
  - Execute the Playwright/CDP smoke runner driven strictly by the canonical `xml_id` Feature Map (menus, actions, views).
  - Capture console errors, RPC tracebacks, and rendered screenshots into `.audit/freeze_evidence/T4.4/`.
- **Human Review Checkpoint:** Visually inspect screenshots and confirm zero JS console errors or Odoo RPC tracebacks occurred.
- **Binary PASS Criteria:** Target views render accurately; `0` console errors; `0` RPC tracebacks; all expected artifacts saved.

---

### Stream 5 (T5): Infrastructure & `#Harden` Policy Freeze

**Goal:** Guarantee zero self-lockout risk, strict convergence idempotency, and verified network isolation in a sandbox before any production automation. *(Requires isolated VM/container sandbox).*

#### T5.1 — Declarative Security Policy Review

- **Agent Action:**
  - Consolidate all declarative `#Harden` policy specs (firewall rules, SSH daemon config, tunnel/VPN routes, OS/DB privileges) into `.audit/freeze_evidence/T5.1/policy_bundle.yaml`.
  - Run schema validation and output results.
- **Human Review Checkpoint:** Manually read `policy_bundle.yaml` line-by-line to confirm: default-deny inbound policy, explicit admin CIDR/VPN allowlists, password authentication disabled, no unintended `0.0.0.0/0` exposure on internal/admin ports.
- **Binary PASS Criteria:** Human approves 100% of declarative policy parameters; zero least-privilege violations.

#### T5.2 — Dead-Man's Switch Rollback Verification (Sandbox)

- **Agent Action:**
  - Inside an isolated VM/container sandbox, trigger the network/firewall hardening apply script and deliberately withhold the admin confirmation heartbeat.
  - Measure elapsed time from apply start until management access restores automatically; log to `.audit/freeze_evidence/T5.2/rollback_timing.log`.
- **Human Review Checkpoint:** Verify automated rollback triggered cleanly and restored previous working state without manual console intervention.
- **Binary PASS Criteria:** Automated rollback completes with `Auto-MTTR < 30 seconds` and restores 100% of baseline connectivity.

#### T5.3 — `#Harden` Convergence Idempotency Test (Sandbox)

- **Agent Action:**
  - Apply the derived `#Harden` convergence script twice consecutively against the sandbox target.
  - Log resource change counts and active service PIDs before/after Run 2 into `.audit/freeze_evidence/T5.3/idempotency.log`.
- **Human Review Checkpoint:** Confirm Run 2 reports zero state mutations and zero unintended service restarts.
- **Binary PASS Criteria:** Run 2 reports `changed=0` (Idempotency Drift = `0`) and active service PIDs remain unchanged.

#### T5.4 — External Positive & Negative Probes (Sandbox)

- **Agent Action:**
  - From a probe host external to the sandbox, execute:
    - **Positive Probes:** Verify allowed ingress paths (VPN/Tunnel, authorized public endpoints).
    - **Negative Probes:** Attempt direct connections to blocked ports (direct public SSH, PostgreSQL `5432`, raw Odoo `8069`).
  - Export raw probe results (`nc`/`nmap`/`curl` exit codes and responses) to `.audit/freeze_evidence/T5.4/probes.log`.
- **Human Review Checkpoint:** Inspect raw probe logs to confirm zero unexpected open ports or degraded legitimate routes.
- **Binary PASS Criteria:** `100%` of Positive Probes succeed; `100%` of Negative Probes return refused/timeout.

---

## 3. Final Gate: Cryptographic Freeze Lock (`LOCK`)

Execution of `LOCK` is strictly forbidden until **every task from T1.1 through T5.4** holds `HUMAN_SIGNOFF = PASS`.

1. **Human Action:** Run the Human-only approval & lock generator on a clean working tree (blocked for agents; HITL node `harness`; records `docs/06_project/approvals.jsonl` and generates `HARNESS_LOCK.sha256` covering `FROZEN_FILES`, `harness/` [including `harness/core/`, `harness/plugins/verifiers/`, `harness/aadr_pipeline_contracts.yaml`], `.paseo-slp/`, `.agents/hooks.json`, `docs/02_specs/templates/`, and linter/policy configs):

   ```bash
   uv run odoo-harness approve harness --by <github_user> --note "Stage 1 deterministic harness + .paseo-slp freeze"
   ```
2. **Enforcement Hook:** Verify that both pre-execution and post-execution checks validate:

   ```bash
   uv run odoo-harness guard-freeze --strict-lock
   ```

   Any single-byte mismatch must terminate the agent session immediately.

---

## 4. Parallel Handoff & Sign-Off Ledger

| Task ID        | Stream          | Agent Status (`PENDING`/`READY_FOR_REVIEW`/`FAILED`) | Evidence Path                    | Human Sign-Off (`PASS`/`FAIL`) | Reviewer Notes                                                                                                                                                                                                        |
| -------------- | --------------- | ---------------------------------------------------------- | -------------------------------- | ---------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **T1.1** | T1: Permissions | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T1.1/` | `PASS`                           | 37 tracked config/harness files inventoried (`inventory.txt`); `.pylintrc-mandatory` vs IDE `.pylintrc` documented.                                                                                             |
| **T1.2** | T1: Permissions | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T1.2/` | `PASS`                           | 6 matches in `suppressions.log` (CI/deploy `\|\| true`, test `type: ignore`/`ignore_errors`, 0 in `02_modules/` or `harness/`).                                                                             |
| **T1.3** | T1: Permissions | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T1.3/` | `PASS`                           | Worktree `audit/sabotage-T1.3` caught newline edit in `harness/cli.py` (`FREEZE-LOCK-001`, exit=1).                                                                                                             |
| **T2.1** | T2: BA Gate     | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T2.1/` | `PASS`                           | 3 templates (`flow.mmd`, `state.mmd`, `erd.mmd`) + `ba_diagram_gate.py` contract verified (exit=0).                                                                                                           |
| **T2.2** | T2: BA Gate     | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T2.2/` | `PASS`                           | Worktree `audit/sabotage-T2.2` caught invalid `->` and `[` on `specs/audit_demo/state.mmd:4` (`BA-DIAG-002`, exit=1).                                                                                       |
| **T2.3** | T2: BA Gate     | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T2.3/` | `PASS`                           | Both missing `.mmd` (`BA-DIAG-001`) and 1-byte mutation (`BA-LOCK-001`) blocked `scaffold` (exit=1, 0 files created).                                                                                         |
| **T3.1** | T3: OCA Static  | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T3.1/` | `PASS`                           | `pylint_odoo` active; `.pylintrc-mandatory`, `.pylintrc`, `.ruff.toml`, `pyproject.toml` dumped to `rules_dump.txt`.                                                                                      |
| **T3.2** | T3: OCA Static  | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T3.2/` | `PASS`                           | 3/3 violations caught (`OCA-MODEL-001`, `OCA-MODEL-002`, `ODOO19-SEC-001`, exit=1).                                                                                                                             |
| **T3.3** | T3: OCA Static  | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T3.3/` | `PASS`                           | 3/3 violations caught (`ODOO19-XML-003`, `ODOO19-SEC-002`, `ODOO19-SEC-003` + `pylint-odoo E8103`, exit=1).                                                                                                   |
| **T3.4** | T3: OCA Static  | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T3.4/` | `PASS`                           | All sampled errors contain `(a) path`, `(b) line`, `(c) rule ID`, and `(d) remediation`.                                                                                                                      |
| **T4.1** | T4: Runtime     | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T4.1/` | `PASS`                           | Ephemeral DB dropped cleanly on both PASS (`exit=0`, install+test+upgrade) and intentional FAIL (`exit=1`); `diff pre.txt post_*.txt` empty (`0` orphaned DBs).                                               |
| **T4.2** | T4: Runtime     | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T4.2/` | `PASS`                           | Two consecutive `harness.cli test s2_smoke_demo` runs returned `exit=0`; normalized `idempotency_diff.log` is `0` bytes; `git status --porcelain` clean.                                                    |
| **T4.3** | T4: Runtime     | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T4.3/` | `PASS`                           | Mutating `expected_totals.json` (`110.0` -> `111.0`) failed immediately (`exit=1`) with diff `{'alpha': 110.0, 'beta': 270.0} != {'alpha': 111.0, 'beta': 270.0}`.                                          |
| **T4.4** | T4: Runtime     | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T4.4/` | `PASS`                           | Headless Chrome CDP resolved `s2_smoke_demo.action_s2_smoke_item`, rendered `.o_list_view` with seeded row, captured `s2_smoke_item_list.png` (`23,267` B); `0` console errors / JS exceptions / HTTP>=400. |
| **T5.1** | T5: `#Harden` | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T5.1/` | `PASS`                           | `policy_bundle.yaml` validated: `DROP` inbound default, `PasswordAuthentication=no`, `PermitRootLogin=prohibit-password`, explicit SSH admin CIDR, `5432`/`8069` blocked, DMS `8s < 30s`.               |
| **T5.2** | T5: `#Harden` | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T5.2/` | `PASS`                           | Dead-Man's Switch applied port-22 lockout inside isolated sandbox container (`appslab_t5_target`) and auto-rolled back cleanly (`auto_mttr=8.37s < 30s`).                                                         |
| **T5.3** | T5: `#Harden` | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T5.3/` | `PASS`                           | Convergence run 1 applied baseline (`changed=1`), run 2 reported `changed=0` (`idempotency_drift=0`), and `sshd` PID (`49`) remained unchanged.                                                             |
| **T5.4** | T5: `#Harden` | `READY_FOR_REVIEW`                                       | `.audit/freeze_evidence/T5.4/` | `PASS`                           | Isolated sandbox probes: `3/3` positive probes passed (`admin:22`, `admin:80`, `ext:80`) and `3/3` negative probes blocked (`ext:22`, `ext:5432`, `ext:8069`).                                        |
| **LOCK** | Freeze Gate     | `READY_FOR_REVIEW`                                       | `HARNESS_LOCK.sha256`          | `PASS`                           | Signed `harness` v9 by `@phancaoquy` (`2026-12-16T05:09:31+00:00`, `bundle_sha256: a1212f96d28f`, 90 locked files incl. `T-000` Core/Plugin layout); `uv run odoo-harness guard-freeze --strict-lock` exits `0`. |
