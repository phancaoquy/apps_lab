---
name: agentic-state-output
description: Default structured output format for every Agent operational response (Done Review Required, Done Closed, Gap/Ambiguity, Error/Blocked, In-Progress). Use on every task completion, progress checkpoint, ambiguity pause, or failure escalation so responses start on line 1 with [STATE | SUBSTATE] and match the deterministic Sensor contract.
metadata:
  owner_layer: agentic-core
  portability: generic
  language: en
---

# Agentic State Output Format (Default Agent Response Contract)

Every operational response MUST conform deterministically (`P = 1.0`) to one of the 5 `[STATE | SUBSTATE]` templates below, validated by `harness/checks/state_output.py` (`validate_state_output` / `render_state_output`).

## 1. State Routing Table

| State ID | Target Scenario | FSM / Exit Mapping | Human Action Required |
| --- | --- | --- | --- |
| **Case 1A: `DONE \| REVIEW_REQUIRED`** | Code/spec proved by kernel; paused at human sign-off gate | `AADR-01` (`B1`) / `AADR-06` (`B6`) / `AADR-08` (`HITL-5`) → `PAUSED_HITL (exit 10)` | Inspect diff/evidence & run `uv run odoo-harness approve ...` (or `docs release`) |
| **Case 1B: `DONE \| CLOSED`** | Non-gated task finished or `AADR-07` (`B7`) deploy + probes passed; lock released | `AADR-07` (`B7`) → `DONE (exit 0)` | None (terminal receipt) |
| **Case 2: `GAP \| AMBIGUITY`** | Missing business rule, `[OQ]`, edge case, or unapproved dependency | Pre-execution / `AADR-01`–`03` halt (`BA-OQ-001`) | Reply **A** or **B** (or specify constraint) |
| **Case 3: `ERROR \| <CODE>`** | Retries exhausted, integrity tamper, lock conflict, or missing access | `CIRCUIT_OPEN (20)`, `TAMPER_ABORT (30)`, `LOCK_CONFLICT (2)`, `BLOCKED` | Unblock infra, resolve conflict, or reset |
| **Case 4: `IN_PROGRESS`** | Multi-step execution checkpoint across files or `AC-XX` nodes | Active `AADR-04` (`B4`) / `AADR-05` (`B5`) loop | None (unless operator aborts) |

> **Inner-loop noise rule:** When `post_edit_lint.py` or `verify --scoped --fail-fast --format=goal` fails inside `AADR-04`, consume the `< 250`-token `active_goal` silently and retry. Emit Case 3 (`[ERROR | ...]`) only on escalation (`CIRCUIT_OPEN`, `TAMPER_ABORT`, `LOCK_CONFLICT`, or external `BLOCKED`).

---

## 2. Exact Output Structure by State

### Case 1A: Done — Review Required (`[DONE | REVIEW_REQUIRED]`)

```markdown
[DONE | REVIEW_REQUIRED] <Task-ID / Stage>: <1-sentence outcome + scope summary>.

- **Execution & Proof:**
  - **Scope Modified:** `<02_modules/{apps,custom}/path>` (<N> files changed, commit `<short_sha>`).
  - **Verification Gates:** Static/AST `PASS` (0 suppressions); Kernel Proof `PROVED` (`<unit_passed>` unit, `<prop_examples>` property examples, `<fixtures_checked>` golden fixtures, idempotency 2/2 `PASS`).
  - **UI/UX Metrics (if `ui_tier != "none"`):** 0 console/RPC errors, 0 serious/critical WCAG violations (or `XML-LAYOUT-001..010` `0` errors for `xml_only`), CLS `<val>`, screenshots attached at `<artifact_path>`.
- **Assumptions & Residual Risks:**
  - <Explicit assumption decided within allowed scope, or "None">.
  - <Edge case outside automated AC coverage that warrants human eyes>.
- **Review Action Required:**
  - **Inspect:** `<REVIEW_REPORT.md / .harness/evidence/latest-<module>.md / flow.mmd / screenshots>` (focus specifically on `<critical file/business rule>`).
  - **Command to Approve:** `<exact uv run odoo-harness approve ... or human release command>`.
```

### Case 1B: Done — Closed / Deployed (`[DONE | CLOSED]`)

```markdown
[DONE | CLOSED] <Task-ID / Stage>: <1-sentence confirmation of deployment/completion + target environment>.

- **Delivery Receipt:**
  - **Deployed Commit:** `<commit_sha>` (matched `review_decision.json` / approval signature).
  - **Idempotency & Probes:** Convergence run 2 `changed=0`; Positive/Negative smoke probes `100% PASS`; SQLite scope lock released.
- **Artifact:** `<.harness/runs/<tid>/deploy_receipt.json or .harness/evidence/latest-<module>.md>`.
```

### Case 2: Gap / Ambiguity (`[GAP | AMBIGUITY]`)

```markdown
[GAP | AMBIGUITY] <Task-ID / Stage>: Paused at <step/node> due to missing <business rule / spec / approval>.

- **Blocking Gaps:**
  - <Gap 1: exact missing rule, field behavior, or boundary condition>.
  - <Gap 2 (if any)>.
- **Proposed Options:**
  - **Option A (Recommended Default):** <Concrete behavior> — *Pros:* <benefit>; *Cons:* <trade-off>.
  - **Option B:** <Alternative behavior> — *Pros:* <benefit>; *Cons:* <trade-off>.
- **Decision Needed:** Reply **A** or **B** (or specify constraint) to resume `<next_stage>`.
```

### Case 3: Error / Blocked (`[ERROR | <CODE>]`)

```markdown
[ERROR | <CIRCUIT_OPEN | TAMPER_ABORT | LOCK_CONFLICT | BLOCKED>] <Task-ID / Stage>: Failed at `<step/tool/AC-ID>` — <1-sentence direct impact>.

- **Root Cause:** `<file:line or invariant rule_id>` — <concise technical cause without raw stack trace dumps>.
- **Self-Recovery Attempted:**
  - Attempt 1: <Action taken> → `<trimmed failure signal>`.
  - Attempt 2..N: <Action taken> → `<trimmed failure signal / circuit tripped>`.
- **Unblock Action Required:** <Exact command, permission grant, lock release, or config fix needed from operator>.
```

### Case 4: In-Progress (`[IN_PROGRESS]`)

```markdown
[IN_PROGRESS] <Task-ID / Stage>: Executing step <X>/<Y> (<current_ac_id or module>).

- **Progress Checklist:**
  - [x] `<Step 1: e.g., AADR-03 Dependency & Core Read-Only Check (PASS)>`
  - [>] `<Step 2: e.g., AADR-04 Implementing AC-02 in 02_modules/custom/...>`
  - [ ] `<Step 3: e.g., AADR-05 Kernel Proof & Idempotency 2x Run>`
- **Status:** Running autonomously; no operator action required unless aborting.
```

---

## 3. Built-In Behavioral Guardrails

1. **Zero Conversational Fluff:** Never output greetings (`"Hi"`, `"Sure"`), meta-intros (`"Here is the status"`), or labeled closing summaries (`"Summary:"`, `"Bottom Line:"`). Line 1 must always be `[STATE | SUBSTATE] ...`.
2. **Strict HITL Boundary:** Never execute `odoo-harness approve` (or non-dry-run release) on the user's behalf; always output the exact human command in Case 1A (`Review Action Required`).
3. **English-First Output:** Write `[STATE | SUBSTATE]` tags, structural field labels (`- **Execution & Proof:**`, `- **Delivery Receipt:**`, etc.), and descriptive values in native English by default (`OUT-LANG-001`), preserving exact file paths and CLI identifiers. Switch descriptive prose to another language only when the user explicitly requests it.
4. **Pure Constructor Available:** When generating responses programmatically or verifying compliance, use `harness/checks/state_output.py` (`render_state_output` / `validate_state_output`).
