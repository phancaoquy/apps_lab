# ADR-0012: AADR-10 Autonomous Skill Governance, Multi-Agent Portability, Adversarial Review Port, and Standalone Odoo i18n Plugin

## Status

Proposed (2026-12-10) — Phase B specification ready at [`docs/04_plans/active/aadr-10-skill-governance-and-odoo-i18n.md`](../04_plans/active/aadr-10-skill-governance-and-odoo-i18n.md).

## Context

- An audit of `.agents/skills/`, `scripts/harness-install-files.txt`, `.agents/hooks.json`, and `harness/runner.py` identified five structural gaps before starting Phase C execution:
  1. **Missing `adversarial-review` Contracted Skill:** No standalone `adversarial-review` skill is installed; importing `poteto/noodle`'s skill verbatim produces only a natural-language guide (`P < 1.0`) unless bound to a deterministic schema and FSM blocker (`PLUG-003`).
  2. **Missing Custom Non-Weblate Odoo i18n Layer:** `harness/runner.py` passively runs `oca-checks-po` only when `.po`/`.pot` files already exist, and `search_index.py` skips `.po`/`.pot`. Customized Odoo deployments do not use OCA Weblate and therefore lack `.pot` extraction, `msgmerge` synchronization, `msgfmt` compile checks, and translation completeness gates.
  3. **No Autonomous Skill Call Control or Layer Partition:** `.agents/skills/` mixes 70 skills (including ~40+ third-party or experimental workflow skills shipped blindly via `.agents/skills/**/*` in `harness-install-files.txt`), and `PreToolUse` / `P-CEDAR` enforces zero allowlist preventing Workers (`ODOO_HARNESS_AGENT=1`) from calling manual or non-official workflows.
  4. **Mixed Skill Languages:** Five BA skills (`ba-activity-swimlane`, `ba-ask`, `ba-brd`, `ba-cr`, `ba-gap`) contain Vietnamese instructional prose alongside minor Vietnamese text in `odoo-19.0` references.
  5. **Vendor-Locked Skill Framing:** Twenty skills hardcode runtime/vendor paths or terminology (`Claude Code`, `.claude/`, `CLAUDE.md`, `Cursor`, `Codex`, `git-guardrails-claude-code`, `claude-handoff`) instead of portable Open Agent Skills conventions compatible with Antigravity (`agy`), Claude Code, Codex, Cursor, and Paseo.

## Decision

1. **Skill Layer Partition, Tracked SSOT + Gitignored Projection & Semi-Open Staging Ratchet (`SKILL-GOV-002`, `SKILL-GOV-006`):**
   - **Tracked Core SSOT (`harness/core/skills/`):** Commit ONLY **Agentic Core Layer skills** (`agentic-state-output`, `encode-invariant`, `improve-harness`, `find-skills`, `writing-for-agents`, `no-prose`, `blast-radius`, `diagnosing-bugs`; `statechart` removed in favor of `AADR-00` plugins) under `harness/core/skills/`.
   - **Isolated BA Layer (`harness/plugins/ba-pipeline/skills/`):** All 5 English-native BA skills (`ba-brd`, `ba-gap`, `ba-cr`, `ba-ask`, `ba-activity-swimlane`) live inside `ba-pipeline` (`kind: "ba"`, `depends_on: []`) rather than Core or `odoo-stack`.
   - **Gitignored `.agents/skills/` Projection (`T-016`):** Domain/workflow skills reside inside `harness/plugins/<plugin_id>/skills/` (`plugin.json` `skills[]`), while **`.agents/skills/` becomes a gitignored runtime projection directory** populated by `odoo-harness sync-skills` / `install --plugins` (and verified in worktrees via `.harness/runs/<tid>/projected_skills.sha256` without triggering `Outer Tree-Diff Fence` or `HARNESS_LOCK.sha256` violations).
   - **Pruned Encylopedias & Third-Party / Deferred Workflows:** Non-official third-party skills, bloated/redundant encyclopedias (`statechart`, `odoo-19.0`, `odoo-owl`, duplicate `odoo*` skills), and deferred `doc-pipeline` `perfect-docs` (archived until `T-019`) are pruned/removed in `T-016` and replaced in `scripts/harness-install-files.txt` by explicit curated paths.
   - **Semi-Open Staging Ratchet (`F-07` Option A, `SKILL-GOV-006`):** Active skills (`harness/core/skills/**`, `harness/plugins/**/skills/**`, `.agents/skills/**`) are frozen under Milestone Locks; **`Agent::"worker"`** is unconditionally `forbid`den from writing `.harness/staging/skills/**` across ALL autonomous `AADR-01..08` stages, while offline human-initiated intake writes `find-skills` proposals solely into `.harness/staging/skills/` (never auto-loaded) and requires 3 filters before promotion. Direct-write `create-verification-skill` and `create-formal-verification-skill` are retired in `T-016`.
   - **Periodic "Bets Expire" Pruning & Post-`M2` Trajectory Evals:** Every soft guide or workaround is a temporary bet on model limitations. On major model upgrades or quarterly maintenance (prior to re-sealing `HARNESS_LOCK.sha256`), operators pair `improve-harness` / `no-prose` ablation with a post-`M2` 3–5 task trajectory smoke eval (turn count, tool-error retries, token cost, and ordering invariants) to retire expired soft rules without regressing reliability.

2. **Strict Autonomous FSM-Only Skill Dispatch (`SKILL-GOV-001` Honest Two-Tier Projection):**
   - Thin FSM isolates worktrees under external `worktree_root`, refreshes **only** `active_stage.allowed_skills` into `<worktree>/.agents/skills/` (computing recursive `projected_skills.sha256` & stripping Windows RO ACLs on removal), on `INIT` and every stage transition (local host = IDE auto-discovery isolation + external worktree + `PreToolUse`/`P-CEDAR`; Container/S3 sandbox = physical unmount of `harness/` & root `.agents/skills/` + Kernel IPC proxy for true `P = 1.0`).
   - `PreToolUse` (`pre_tool_guard/`) + in-process `P-CEDAR` (`forbid Action::"LoadSkill"` outside `active_stage.allowed_skills` and on `.harness/staging/skills/**`) act as secondary defense for runtimes supporting dynamic skill-load hooks.

3. **Native English, Multi-Agent Portability & Self-Reconciled Odoo Skill Pipeline (`SKILL-GOV-003..005`):**
   - Translate `ba-activity-swimlane`, `ba-ask`, `ba-brd`, `ba-cr`, and `ba-gap` into native English (`0` non-English prose, exempting fenced `.po` `msgstr` localization examples in `odoo-i18n/SKILL.md`).
   - Standardize all Agentic Core and plugin skills on portable YAML frontmatter, canonical `AGENTS.md` + `uv run odoo-harness` invocation, and vendor-agnostic tool language compatible across Antigravity (`agy`), Claude Code, Codex, Cursor, and Paseo.
   - Replace untrusted public third-party Odoo skill packs (`odoo-19.0` / `unclecatvn`) with the **Self-Reconciled Odoo Skill Pipeline** (`T-018`): branch-pinned Odoo + OCA docs crawl (`sync-standards` -> `--scope standards`) + existing **`odoo_<series>_core_index.json.gz`** / `ICodeSearch` (`P = 1.0`, no redundant 5th AST parser) + `skill-creator` authoring/evals + deterministic CI Reconcile (`reconcile_skills.py` / `SKILL-GOV-005`).

4. **Hardened `adversarial-review` Port (`dev-pipeline` + `qa_review.v1.json`):**
   - Port `poteto/noodle` `adversarial-review` to `harness/plugins/dev-pipeline/skills/adversarial-review/SKILL.md` (`"QAReview"` hook `scripts/qa_gate.py:run_qa` enabled in `T-016`), backed by Core `qa_review.v1.json` (`(task_id, phase, qa_round)`). Whenever `has_hook("QAReview")`, `PLUG-003` blocks `HITL-1` on `qa_edge_cases_checked != true` or `blocking_count > 0` (`pre_tdd`) and blocks `HITL-4/5` on `post_code` mismatches (`work_kind == "tinker"` uses 1-lens `Skeptic`; others 3 lenses; details in [`aadr-10 §3`](../04_plans/active/aadr-10-skill-governance-and-odoo-i18n.md)).

5. **Standalone Optional `odoo-i18n` Plugin (`harness/plugins/odoo-i18n/`):**
   - Package custom non-Weblate Odoo translation engineering as an optional plugin (`kind: "i18n"`, `depends_on: ["odoo-stack"]`, activated post-`M2` in `T-017` via `enabled_plugins`, registering `odoo-harness i18n sync <target_unit>`) implementing `I18N-001..005` and `i18n_report.v1.json` (`target_unit` keyed, respecting `default_branch` `Module Initiate Grace` for `I18N-003`, unconditional `ERROR` on `I18N-004`, and `patch` bumps for `.pot`/`.po`-only deltas per [`aadr-10 §4`](../04_plans/active/aadr-10-skill-governance-and-odoo-i18n.md)).

## Consequences

- Clean ordering: `T-015` (done) -> `T-000`/`T-020a`/`T-020b` (Foundation) -> Phase 0 (`T-011..T-012b..T-013` + Lock `M0`; `T-014` deferred) -> `T-016` (`harness/core/skills/` SSOT + gitignored `.agents/skills/` projection, sync `odoo-auto-develop/SKILL.md`, Staging Ratchet `SKILL-GOV-006`, `qa_review.v1.json`, Lock `M1`) -> Phase C (`T-001a..T-025b` -> `T-018` -> `T-009` + Lock `M2`) -> optional `T-017` (`odoo-i18n`).
- Consumer projects installed via `odoo-harness install` no longer inherit 70 mixed/unportable skills or vendor lock-in.
- Multi-language custom Odoo addons obtain deterministic `.pot`/`.po` verification without depending on OCA Weblate infrastructure.
