---
name: adversarial-review
description: Adversarial spec and code review using independent reviewer lenses (Skeptic, Architect, Minimalist) via Antigravity CLI (agy) or isolated cold subagent, producing a synthesized verdict and deterministic qa_review.{pre_tdd,post_code}.r<N>.json output. Triggers on "adversarial review" or pre-TDD / post-code QA gates (PLUG-003).
metadata:
  owner_layer: dev-pipeline
  portability: generic+agy
  language: en
---

# Adversarial Review (`PLUG-003`, `qa_review.v1.json`)

Challenge specifications, AC contracts, or diffs from independent critical lenses grounded in repository standards. The deliverable is a deterministic synthesized verdict and JSON gate record — reviewers must **never** modify production or test code during review.

**Hard Isolation Constraint:** Reviewers must execute with **zero shared generation history** from the author/coder session. Never delegate review back onto the same active conversation context.

## Step 1 — Load Authoritative Repository Standards

Read the repository principles and applicable specs before dispatching reviewers:
- `AGENTS.md` (authority boundaries, non-negotiable gates, tool routing)
- `CODING_STANDARDS.md` (determinism, hygiene, LOC & structural rules)
- `docs/WORKFLOW.md` (4 enforcement levels and scope discipline)
- Target unit spec / `ac_contract.json` (`docs/02_specs/<unit>/`) or active ADR (`docs/03_adr/`)

## Step 2 — Determine Phase, Scope, and Stated Intent

Identify the review mode:
- **`pre_tdd` (`phase: "pre_tdd"`):** Audit `ac_contract.json` + spec + `.mmd` diagrams for missing negative security ACs, unhandled edge cases, ambiguous boundaries, or cycle/contract gaps **before** writing tests or code.
- **`post_code` (`phase: "post_code"`):** Challenge implementation diffs against the locked intent and `ac_contract.json`.

State the **author's intent** explicitly before dispatching reviewers (challenge *how well and safely* the artifact achieves the intent, not unrelated wishes).

Dispatch lenses deterministically by `work_kind` (never diff-LOC thresholds or 2-lens tiers):
- `work_kind == "tinker"`: **1 lens** (`Skeptic`).
- All other `work_kind` values (and architecture/spec reviews): **3 lenses** (`Skeptic` + `Architect` + `Minimalist`).

Read `references/reviewer-lenses.md` for full lens definitions.

## Step 2.5 — Emit `REVIEW_BASELINE.json` (Cold Memory Without Context Contamination)

Before dispatching reviewers, write `<out_dir>/REVIEW_BASELINE.json` containing strictly factual coordination metadata:
- `abstraction_level`: `"architecture_spec"` or `"implementation_diff"` (tells cold lenses not to demand unimplemented runtime artifacts during spec-only reviews).
- `review_mode`: `"round1_full"` (initial full audit) or `"round2_delta"` (bounded verification of fixes and changed paths).
- `settled_decisions`: locked Human / HITL architectural choices that reviewers MUST accept rather than relitigate (unless a patch contradicts them).
- `round1_dispositions`: closed blocker/major IDs and exact `changed_paths[]` when `review_mode == "round2_delta"`.
- `minor_backlog_deferred`: `true` (non-blocking minors are recorded without re-triggering review loops).

## Step 3 — Dispatch Independent Reviewers (Antigravity / `agy`)

Create an isolated output directory under `.harness/runs/<task_id>/qa_review/` (for task-scoped runs) or a temporary scratch directory for ad-hoc reviews, naming each lens output `skeptic.md`, `architect.md`, `minimalist.md`.

Build each reviewer prompt from `references/reviewer-prompt.md` and dispatch reviewers exclusively through Antigravity (`agy`) — never invoke external third-party agent CLIs:

1. **Tier 1 — `agy` CLI Headless Session (Preferred):**
   - Run `agy models` to list available models and select an opposing model family from the author's active model.
   - Launch read-only headless sessions in parallel using exact flag ordering:
     `agy --mode plan --model <model> -p "<reviewer_prompt>" > <out_file>`
   - **Verified `agy` CLI constraints:**
     - Always place `--mode plan` **before** `-p` (passing `-p --mode plan` fails because `-p` consumes the next token as the prompt).
     - Never combine `--disable-slash-commands` with `--mode plan` (disables plan mode).
     - Instruct each reviewer to use read-only file inspection tools only (no edits and no shell commands) so headless `--mode plan` executes cleanly without `--dangerously-skip-permissions`.
   - If an opposing model returns `RESOURCE_EXHAUSTED` (quota limit, exit `3`), fall back to another distinct model from `agy models` or Tier 2, and record the exact `isolation_mode` (`agy_cli (<model>)` or `cold_subagent`) honestly in the verdict.
2. **Tier 2 — `agy` Isolated Cold Subagent (Fallback):**
   - Spawn a fresh read-only `research` subagent via `invoke_subagent` with zero prior conversation context (`Role: "Adversarial <Lens> Reviewer"`), explicitly marking `isolation_mode: "cold_subagent"` in the review output so reviewers never mask missing multi-model diversity.

## Step 4 — Verify Outputs and Synthesize Verdict

Confirm every dispatched lens produced a non-empty output file (`skeptic.md`, `architect.md`, `minimalist.md`). Never silently drop a failed reviewer; record missing outputs as a `blocker` finding.

Deduplicate overlapping findings across lenses, map each finding to severity (`blocker` | `major` | `minor`) matching `qa_review.v1.json`, and assemble the verdict using `references/verdict-format.md`.

## Step 5 — Lead Judgment & Deterministic `qa_review.{pre_tdd,post_code}.r<N>.json` Gate

Apply lead judgment against the stated intent and repository standards:
- Accept genuine bugs, contract gaps, security flaws, or missing edge cases (`resolution: "added_ac_edge_case"` or `"must_fix"`).
- Reject false positives or style nitpicks (`resolution: "rejected_false_positive"` with one-line rationale).

Emit `.harness/runs/<tid>/qa_review.{pre_tdd,post_code}.r<N>.json` strictly matching `qa_review.v1.json`:
- `qa_edge_cases_checked`: `true` on `pre_tdd` once all accepted edge cases are locked in `ac_contract.json`; `null` on `post_code`.
- `blocking_count`: exact count of unresolved `blocker` + `major` findings (`minor` notes stay non-blocking).
- `status`: `"PASS"` only when `blocking_count == 0` and (`qa_edge_cases_checked == true` on `pre_tdd`, or `null` on `post_code`); otherwise `"BLOCKED"` (FSM `PLUG-003` halts progression).

## Step 5.5 — Anti-Derivative 3-Gate Fix Protocol (Before Any Patch / Re-Review)

Before modifying files or launching Round 2 verification, enforce all three gates:
1. **Ambiguity Gate:** If a finding exposes an unchosen design trade-off or missing policy requirement, **STOP** and request human clarification via `[GAP | AMBIGUITY]` (`.agents/skills/agentic-state-output/SKILL.md`) before writing patches.
2. **Class-Level Structural Fix:** Fix the entire **class of bug** structurally (e.g., global metacharacter ban + `shell=False`, strict canonical path anchor, single key granularity) — never patch single examples or grow ad-hoc denylists.
3. **Cross-Surface Blast Radius + TDD Verification:** Audit coupled specs, schemas, `.mmd` diagrams, and executable TDD contracts under `tests_harness/` (or module `tests/`), and pass all tests and linters before re-review.

## Step 6 — Hard Convergence Exit Gate (Max 2 Rounds, `0B/0M`)

- **Hard 2-Round Cap:** Bound every adversarial review loop to **Round 1 (`round1_full`) -> Patch (`Step 5.5`) -> Round 2 (`round2_delta` with `REVIEW_BASELINE.json`)**.
- **Convergence Threshold (`0B/0M`):** A review passes once verified `blocker == 0` AND `major == 0` (`blocking_count == 0`). Record `minor` findings in `qa_review.{pre_tdd,post_code}.r<N>.json` / changelog without triggering extra review rounds.
- **HARD STOP & Escalate:** Never launch an unbounded Round 3 loop. If Round 2 returns `>= 1` verified `blocker` or `major`, **HARD STOP** and escalate to the user via `[GAP | AMBIGUITY]`.
