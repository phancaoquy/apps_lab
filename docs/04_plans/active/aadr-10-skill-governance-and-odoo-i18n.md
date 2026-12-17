# Execution Plan & Spec: AADR-10 Skill Governance, Multi-Agent Portability, Adversarial Review Port & Standalone Odoo i18n Plugin

- **Module / Target**: `harness/core/skills/` (Git-tracked Agentic Core SSOT) + `.agents/skills/` (gitignored runtime projection) + `harness/plugins/{ba-pipeline,dev-pipeline,odoo-stack,odoo-i18n,verifiers}/skills/` + `.harness/staging/skills/` + `harness/core/schemas/qa_review.v1.json` + `harness/plugins/odoo-i18n/schemas/i18n_report.v1.json`
- **Risk Tier**: `T3` (Trusted Kernel skill allowlist via stage-filtered projection / `PreToolUse` / `P-CEDAR`, deterministic QA review gate, 2-Zone SSOT/Projection, Staging Ratchet, 3-Source Odoo skill reconciliation, custom Odoo i18n verification)
- **Authoritative Spec / ADRs**: [`docs/01_requirements/agentic-harness-requirements.md`](../../01_requirements/agentic-harness-requirements.md), [`ADR-0012`](../../03_adr/ADR-0012-aadr-10-skill-governance-portability-and-odoo-i18n.md), [`ADR-0010`](../../03_adr/ADR-0010-aadr-09-micro-kernel-pluggable-architecture.md), [`ADR-0011`](../../03_adr/ADR-0011-aadr-00-phase0-formal-verifier-plugins.md)
- **Handoff Gate**: 0 Open Questions; `T-015` [done] -> `T-000` -> `T-020a/b` (Foundation) -> Phase 0 (`T-011..T-013` + `T-012b`, Milestone Lock `M0`; `P-LEAN` `T-014` deferred) -> `T-016` (Milestone Lock `M1`: `harness/core/skills/` SSOT + gitignored `.agents/skills/` projection + Staging Ratchet + `SKILL-GOV-001..006`) -> `T-018` -> `T-009` (Milestone Lock `M2`) -> optional `T-017` (`doc-pipeline` deferred to S3 `T-019`).

## Outcome

1. Partition skills strictly into **Agentic Core Layer** (`harness/core/skills/` SSOT, sealed in `HARNESS_LOCK.sha256` at `M1`) vs. **Plugin-Owned Skills** (`harness/plugins/<plugin_id>/skills/`) vs. **gitignored runtime projection** (`.agents/skills/`), removing all non-official third-party workflow skills and `doc-pipeline` (deferred to S3 `T-019`).
2. **Enforce strict autonomous FSM-only skill dispatch (`SKILL-GOV-001`)** via stage-filtered external worktree projection into `.worktrees/<tid>/.agents/skills/` (verified by full recursive `.harness/runs/<tid>/projected_skills.sha256`, clearing read-only Windows ACLs prior to `shutil.rmtree`/`git worktree remove`; local IDE auto-discovery isolation + `PreToolUse`/`P-CEDAR`; Container/S3 sandbox physically unmounts `harness/` & root `.agents/skills/` and proxies permitted tools via Kernel IPC for true `P = 1.0`).
3. Translate all 5 BA skills (`ba-*`) and consolidated `odoo-stack` skills into native English (`SKILL-GOV-003`) and refactor all official skills into vendor-agnostic Open Agent Skills format compatible with Antigravity (`agy`), Claude Code, Codex, Cursor, and Paseo (`SKILL-GOV-004`).
4. Port `poteto/noodle`'s `adversarial-review` into `harness/plugins/dev-pipeline/skills/adversarial-review/SKILL.md` backed by Core `harness/core/schemas/qa_review.v1.json` (`PLUG-003`).
5. Implement optional standalone **`harness/plugins/odoo-i18n/`** (`I18N-001..005`, `i18n_report.v1.json`, `odoo-i18n` skill) for custom non-Weblate Odoo translations.

## Scope & Non-Goals

- **In scope**: Skill relocation & pruning plan, `SKILL-GOV-001..004`, Skill Finder intake & port gate, `qa_review.v1.json`, `adversarial-review` port, `harness/plugins/odoo-i18n/`, `i18n_report.v1.json`, `I18N-001..005`.
- **Non-goals**: OCA Weblate bot integration, runtime SaaS translation APIs (Google/DeepL calls inside deterministic verification), or modifying `.agents/skills/` during Phase A/B docs authoring.

---

## 1. Skill Layer Partition, Relocation Map & Skill Finder Protocol

### 1.1 Exact Layer Ownership (`SKILL-GOV-002`)

| Layer / Location | Assigned Skills | Notes |
| --- | --- | --- |
| **Agentic Core (`harness/core/skills/` SSOT)** | `agentic-state-output`, `ste80-humanizer` *(Guide-Only Soft Rule `P < 1.0`, zero `check-ste` runtime script overhead)*, `encode-invariant`, `improve-harness`, `find-skills`, `writing-for-agents`, `no-prose`, `blast-radius`, `diagnosing-bugs` | Minimal core Agentic reasoning, contract formatting, diagnostics, and curated intake only (`statechart` removed in favor of `AADR-00` plugins). Projected into gitignored `.agents/skills/` at runtime. (`skill-creator` user/tooling skill verified via `odoo-harness doctor` for `T-018` & `SKILL-GOV-006`). |
| **Plugin `ba-pipeline` (`harness/plugins/ba-pipeline/skills/`)** | `ba-brd`, `ba-gap`, `ba-cr`, `ba-ask`, `ba-activity-swimlane` | Isolated, stack-agnostic Post-BPMN BA skills (`depends_on: []`, zero Odoo coupling); all 5 translated to native English (`SKILL-GOV-003`). |
| **Plugin `dev-pipeline` (`harness/plugins/dev-pipeline/skills/`)** | `adversarial-review` (ported from `poteto/noodle`), `tdd`, `code-review`, `codebase-design`, `domain-modeling`, `pr` | Generic software lifecycle & adversarial quality skills; projected on `odoo-harness install --plugins dev-pipeline` (`create-verification-skill` retired in `T-016`). |
| **Plugin `odoo-stack` (`harness/plugins/odoo-stack/skills/`)** | `odoo-auto-develop`, `odoo-ui-design`, `odoo-testing`, `odoo-security-review`, `odoo-report-design` | Consolidated version-generic Odoo engineering skills grounded in `01_base/` + `profile.yaml` (`odoo-19.0`, `odoo-owl`, and duplicate/ghost-ref skills removed). |
| **Plugin `odoo-i18n` (`harness/plugins/odoo-i18n/skills/`)** | `odoo-i18n` | Custom non-Weblate translation workflow & `.po`/`.pot` maintenance guide. |
| **Plugin `doc-pipeline` *(Deferred S3 Backlog — `T-019`)*** | `perfect-docs` *(archived in `T-016` until `T-019`)* | Excluded from active S1+S2 contracts (`AADR-08` already deterministically renders `REFERENCE.md`/`README.rst`/`HISTORY.md`/`INDEX.md`) and pruned/archived from `.agents/skills/` in `T-016`. |
| **Plugin `verifiers` (`harness/plugins/verifiers/skills/`)** | `formal-spec-authoring` | Modeling idioms & sabotage-first authoring for `AADR-00` formal checks (TLA+/Cedar/Z3/Lean4; `create-formal-verification-skill` retired in `T-016`). |
| **Pruned / Retired (Removed from `.agents/skills/` & `harness-install-files.txt`)** | `ask-matt`, `chief-of-staff`, `claude-handoff`, `git-guardrails-claude-code`, `grill-me`, `grill-with-docs`, `grilling`, `handoff`, `implement`, `implement-spec`, `improve-codebase-architecture`, `loop-me`, `migrate-to-shoehorn`, `principle-the-algorithm`, `prototype`, `research`, `retro`, `scaffold-exercises`, `setup-matt-pocock-skills`, `setup-pre-commit`, `setup-ts-deep-modules`, `software-factory`, `teach`, `thermo-nuclear-code-quality-review`, `thermo-nuclear-review`, `to-questionnaire`, `to-spec`, `to-tickets`, `triage`, `wait-what`, `wayfinder`, `wizard`, `writing-beats`, `writing-fragments`, `writing-shape`, `cli-for-agents`, `dyl-review`, `statechart`, `odoo-19.0`, `odoo`, `odoo-code-tracer`, `odoo-owl`, `odoo-test-writer`, `odoo-web-testing`, `odoo-code-review`, `odoo-web-security`, `perfect-docs` *(archived until `T-019` `doc-pipeline`)*, `create-verification-skill` (retired `T-016`), `create-formal-verification-skill` (retired `T-016`) | Third-party/vendor-locked/bloated/overlapping/deferred workflows & direct-write meta-generators removed so autonomous agents stay grounded in `01_base/` + `AADR-00..10`. |

### 1.2 Two-Zone SSOT + Deterministic Projection Contract (`T-016`)

1. **Git SSOT Separation:** Git-tracked `harness/core/skills/` commits **ONLY Agentic Core skills** (sealed in `HARNESS_LOCK.sha256` at Milestone `M1`). Plugin-owned skills (`ba-pipeline`, `dev-pipeline`, `odoo-stack`, `odoo-i18n`, `verifiers`) reside strictly inside `harness/plugins/<plugin_id>/skills/` and are listed in `plugin.json` (`skills[]`); in `T-016`, all 5 `ba-*` skills and 5 `odoo-*` skills already curated in `T-015` are relocated into dormant Git-tracked `harness/plugins/ba-pipeline/skills/` and `harness/plugins/odoo-stack/skills/` directories (remaining unprojected until `T-003` and `T-001a` register their `plugin.json`). **`.agents/skills/` is converted to a gitignored runtime projection directory** populated locally via `odoo-harness sync-skills` / `install --plugins`, avoiding tracked-file tamper collisions.
2. **IDE Auto-Discovery & Stage-Filtered Worktree Projection (`SKILL-GOV-001`):** Because IDEs/agents (`agy`, Claude Code, Codex, Cursor, Paseo) auto-discover skills from `.agents/skills/*/SKILL.md` at startup without firing a `LoadSkill` hook, `odoo-harness install --plugins ...` projects enabled plugins' skills into root `.agents/skills/`, AND on `INIT` + **every FSM stage transition** prior to launching an autonomous Worker into an external worktree (`worktree_root` outside `<repo_root>` to prevent parent-dir walk), the Thin FSM re-materializes **only** `active_stage.allowed_skills` into `<worktree>/.agents/skills/` (read-only on POSIX, stripping read-only attributes automatically before cleanup/`git worktree remove` so Windows never throws `WinError 5`) and computes `.harness/runs/<tid>/projected_skills.sha256` over the **full recursive directory tree** of `<worktree>/.agents/skills/` (catching untracked extra files that `git status --porcelain` ignores inside gitignored paths; local host = IDE discovery isolation + external worktree + `PreToolUse`/`P-CEDAR`; Container/S3 sandbox = physical unmount of `harness/` & root `.agents/skills/` + Kernel IPC proxy for true `P = 1.0`).
3. **Zero Non-Odoo Leakage:** Installing with `--plugins ba-pipeline,dev-pipeline` yields zero files under `.agents/skills/odoo-*`.

### 1.3 Semi-Open Staging Ratchet (`F-07` Option A — `SKILL-GOV-006`)

Whenever continuous learning or `find-skills` surfaces a missing capability (e.g., `npx skills add https://github.com/poteto/noodle --skill adversarial-review`):
1. **Runtime Active-Skill Freeze:** `PreToolUse` + `P-CEDAR` enforce strict write boundaries (`Edit`/`Write`/`Delete`): **`Agent::"worker"`** is unconditionally `forbid`den from editing/writing `harness/core/skills/**`, `harness/plugins/**/skills/**`, `.agents/skills/**`, AND `.harness/staging/skills/**` across ALL autonomous FSM stages (`AADR-01..08`). Staging intake into `.harness/staging/skills/<candidate>/` is human-initiated offline only. `Action::"LoadSkill"` from `.harness/staging/skills/**` is unconditionally `forbid`den for all principals. Direct-write meta-generators (`create-verification-skill`, `create-formal-verification-skill`) are retired in `T-016`.
2. **Quarantined Staging Intake:** `find-skills` and learning proposals write **only** to `.harness/staging/skills/<candidate>/`.
3. **3-Filter Promotion Gate:** A staged candidate promotes into Core (`harness/core/skills/`) or `harness/plugins/<id>/skills/` only after passing:
   - **Filter 1 (Hard Sensor First / `no-prose`):** Extract every statically checkable invariant into `harness/checks/` or a `P = 1.0` plugin script first; prose covers judgment/routing only.
   - **Filter 2 (Deterministic Verification + Evals):** Pass `SKILL-GOV-003..005`, `01_base/` reconcile (if Odoo), and `skill-creator` eval assertions.
   - **Filter 3 (Human Seal):** Register in `plugin.json` + `scripts/harness-install-files.txt` and seal via human `uv run odoo-harness approve harness`.
4. **Periodic "Bets Expire" Pruning & Post-`M2` Trajectory Evals:** On major model upgrades or quarterly reviews (before re-sealing `HARNESS_LOCK.sha256`), run `improve-harness` (`docs/templates/harness-improvement.md`) + `no-prose` ablation against a post-`M2` 3–5 task trajectory smoke eval (grading turns, repeated tool-error retries, token cost, and ordering invariants such as `search` before `edit`) to retire expired soft guides/workarounds cleanly.

### 1.4 Self-Reconciled Odoo Skill Pipeline (`T-018`)

`odoo-stack` skills MUST NEVER trust public third-party skill repos verbatim. Build and refresh them via 3 verified internal sources reconciled in CI ahead of `T-009` `M2`:
1. **Branch-Pinned Docs Taxonomy Crawl (`sync-standards` -> `--scope standards`):** Crawl official Odoo branch docs + OCA guidelines (including Views, QWeb Reports, Translations/i18n) strictly to bound topic scope and review checklists.
2. **Existing Index & Profile Grounding (`P = 1.0`):** Reuse existing `harness/data/` (`odoo_<series>_core_index.json.gz`), `harness/standards/versions/<series>/profile.yaml`, and targeted `01_base/{community,enterprise}/` RNG/OWL/translation exports directly (zero duplicate `extract_odoo_facts.py` or `generated_facts.{md,json}`).
3. **Authoring & Evals (`skill-creator`):** Author concise, version-generic, progressive-disclosure `odoo-stack` guides (`<= 140` lines per `SKILL.md`) grounded in Steps 1–2 and validate trigger/behavior evals via `skill-creator`.
4. **Deterministic CI Reconcile (`reconcile_skills.py` / `SKILL-GOV-005`):** In the Odoo-enabled CI profile, provision the version-matched `01_base/` checkout and reconcile against its exports, `odoo_<series>_core_index.json.gz`, and `profile.yaml`. Record the upstream revision and identify the index and profile in the report. A missing or mismatched required source fails the full check, as do unknown or removed APIs. Profiles without `odoo-stack` skip this check.

---

### 1.5 Host capabilities for worker and reviewer roles

Resolve worker and reviewer roles against the capabilities of the host running the task. Prefer a native read-only reviewer session with fresh context. Use an operator-configured runner when it provides the same isolation and scope controls. When neither is available, provide a review packet and keep the QA gate pending until independent reviewers return valid evidence. No provider CLI or tool name is required by the canonical skill.

Pass each reviewer its assigned lens, allowed read scope, baseline, and output contract. Record the actual isolation mode and the host or model when available. The trusted Harness validates the returned evidence against the current task, phase, round, and approved inputs. Apply the same lens counts, two-round limit, and `PLUG-003` gates on every host. A host capability authorizes its use only within the approved task and does not authorize new provider accounts, installations, or external transfer of repository content.

## 2. Data Contracts (Draft 2020-12, `additionalProperties: false`)

### 2.1 `harness/core/schemas/qa_review.v1.json` (`.harness/runs/<tid>/qa_review.{pre_tdd,post_code}.r<N>.json`)

Composite primary key `(task_id, phase, qa_round)` writes separate immutable files `.harness/runs/<tid>/qa_review.pre_tdd.r<N>.json` and `.harness/runs/<tid>/qa_review.post_code.r<N>.json` (promoted into Core `harness/core/schemas/` `#12` because Core `approve spec`, `review.py`, and `validate-contract` validate it directly; disk-derived strictly monotonic write-once `r<N>` indices `>= 1`, never reset on `HITL-3 fsm unlock` so prior rounds are never overwritten, while tracking `pre_exec_stage_attempts < 3` at `pre_tdd` and `qa_post_code_epoch_failures < 3` at `post_code`):
- In `pre_tdd`, `ac_contract.json` contains zero QA flags (avoiding hash circularity). `blocking_count` counts unresolved `blocker + major` findings (`minor` notes stay non-blocking). Whenever `adversarial-review` requires adding edge-case ACs or hits a `blocker`/`major`, it emits `status: "BLOCKED"` (`blocking_count >= 1`, `qa_edge_cases_checked: false`) on `r<N>` so the author updates `ac_contract.json` and runs a fresh `r<N+1>` review. On `status: "PASS"` (`blocking_count: 0`, `0` blockers & `0` majors, `qa_edge_cases_checked: true`), `qa_review.ac_contract_sha256 == sha256(ac_contract.json)` AND `qa_review.spec_bundle_sha256` (composite SHA-256 over `spec.md`, required `.mmd`, `tests/golden/**`, optional `tests/ac/**`, linked `docs/01_requirements/` [when `hitl.hash_requirements_md: true`], and `ac_contract.json`) hold **exact byte identity** (`edge_cases_added` lists verified added AC IDs already present in that hashed `ac_contract.json`, checked by `check-ac`; `commit_sha` and `proof_state_sha256` are `null`).
- In `post_code`, `commit_sha` (`approved_worktree_sha` `W`) and `proof_state_sha256` are mandatory non-null bindings, and `spec_bundle_sha256` and `qa_edge_cases_checked` are nullable (`null` on `post_code`, since spec/edge-case AC checks apply strictly to `pre_tdd`; `post_code` `PASS` requires `blocking_count == 0`, i.e. `0` blockers & `0` majors).
- **Deterministic `work_kind` Lens Dispatch (`T-016` Updates `adversarial-review/SKILL.md`):** Every task executes both `pre_tdd` and `post_code` `PLUG-003` (`work_kind == "tinker"` dispatches 1-lens `Skeptic`, while all other `work_kind` values dispatch 3 lenses `Skeptic + Architect + Minimalist`; `pre_tdd` never relies on unmeasurable code diff LOC or 2-lens tiers; `work_kind == "tinker"` skips `.mmd` diagram regeneration only).

```json
{
  "schema_version": 1,
  "task_id": "T-101",
  "phase": "pre_tdd",
  "qa_round": 2,
  "reviewer_skill": "adversarial-review",
  "ac_contract_sha256": "sha256:...",
  "spec_bundle_sha256": "sha256:...",
  "commit_sha": null,
  "proof_state_sha256": null,
  "edge_cases_added": ["AC-09"],
  "findings": [
    {
      "id": "QA-01",
      "severity": "major",
      "target": "ac_contract.json#AC-03",
      "description": "Negative tax rate path lacks error assertion in transition table",
      "resolution": "added_ac_edge_case"
    }
  ],
  "blocking_count": 0,
  "qa_edge_cases_checked": true,
  "status": "PASS"
}
```

### 2.2 `harness/plugins/odoo-i18n/schemas/i18n_report.v1.json` (`.harness/runs/<tid>/i18n_report.json`)

```json
{
  "schema_version": 1,
  "task_id": "T-101",
  "target_unit": "x_mod",
  "pot_path": "02_modules/custom/x_mod/i18n/x_mod.pot",
  "pot_sha256": "sha256:...",
  "pot_drift": false,
  "main_commit_count": 2,
  "initiate_grace_applied": false,
  "locales": [
    {
      "lang": "vi_VN",
      "po_path": "02_modules/custom/x_mod/i18n/vi.po",
      "total_entries": 42,
      "untranslated_count": 0,
      "fuzzy_count": 0,
      "msgfmt_ok": true,
      "oca_po_ok": true
    }
  ],
  "status": "PASS"
}
```

---

## 3. Deterministic Rules (`SKILL-GOV-001..006` & `I18N-001..005`)

### 3.1 Skill Governance, Staging & Reconcile (`SKILL-GOV-001..006`)

| Rule | Owner | Binary Violation (`ERROR` / `DENY`) |
| --- | --- | --- |
| `SKILL-GOV-001` | Thin FSM Worktree Projection + `PreToolUse` + `P-CEDAR` | On `INIT` and every FSM stage transition, Thin FSM refreshes ONLY `active_stage.allowed_skills` into external `<worktree>/.agents/skills/` (hashing full recursive tree into `projected_skills.sha256` & stripping Windows RO attributes cleanly on removal); Container/S3 unmounts `harness/` & root `.agents/skills/` for true `P = 1.0`; `PreToolUse` + `P-CEDAR` also deny dynamic `LoadSkill` outside `active_stage.allowed_skills` (`DENY`, `exit 1`/`2`). |
| `SKILL-GOV-002` | Core `plugin_loader` / `installer` | Domain skill committed under Git-tracked `harness/core/skills/` SSOT, missing `skills[]` declaration in `plugin.json`, disabled plugin skill projected into gitignored `.agents/skills/`, or blind wildcard `.agents/skills/**/*` left in `scripts/harness-install-files.txt`. |
| `SKILL-GOV-003` | Static Skill Lint | Any non-English instructional text detected inside official Agentic Core or plugin `SKILL.md` / `references/*.md` files (exempting explicit fenced `.po` `msgstr` localization examples inside `odoo-i18n/SKILL.md`). |
| `SKILL-GOV-004` | Static Skill Lint | Missing Open Agent Skills YAML frontmatter (`name`, `description`) or hardcoded vendor-locked tokens (`.claude/`, `CLAUDE.md`, `claude-code`, `SlashCommand`, `TodoWrite`, Cursor/Codex-only commands) inside official skills, or leftover `agents/openai.yaml`. |
| `SKILL-GOV-005` | CI Skill Reconcile | Any dead relative markdown link, ghost skill reference, unported `$ODOO_*` env var, or fenced Odoo code snippet using deprecated/nonexistent `01_base/` or `profile.yaml` APIs (`exit 1`). |
| `SKILL-GOV-006` | `PreToolUse` + `P-CEDAR` | Unconditional `Agent::"worker"` attempt across any autonomous stage (`AADR-01..08`) to `Edit`/`Write`/`Delete` active skills (`harness/core/skills/**`, `harness/plugins/**/skills/**`, `.agents/skills/**`) or `.harness/staging/skills/**`, OR any attempt by any principal to `LoadSkill` from `.harness/staging/skills/**` without human 3-Filter Promotion approval → `DENY` (`exit 1` / `exit 2`). Staging writes occur via human offline intake only. |

### 3.2 Standalone Custom Odoo i18n Layer (`harness/plugins/odoo-i18n/`, `I18N-001..005`)

| Rule | Owner | Binary Violation |
| --- | --- | --- |
| `I18N-001` | `odoo-i18n` Static AST | Python `_()`, `_lt()`, or `self.env._()` (`18.0+` per `CODING_STANDARDS.md`) with dynamic f-strings or non-literal format strings, or untranslated `UserError` / `ValidationError` / `AccessError` / `RedirectWarning` strings inside `02_modules/` -> `ERROR`. |
| `I18N-002` | `odoo-i18n` DB Export Parity | At `VerifyFull` Stage 2 DB (registered with `priority: 30` `> odoo-stack` `priority: 20` and reusing `odoo-stack` `VerifyFull`'s single ephemeral DB handle forwarded via `context["verify_full_artifacts"]` prior to `VerifyTeardown`; `odoo-bin --i18n-export` normalized without timestamps), verify normalized DB `msgid` set containment against `i18n/<module>.pot` (every DB-exported `msgid` MUST exist in `<module>.pot`, emitting `.harness/runs/<tid>/i18n_pot_diff.txt` and exiting `1` **`ERROR`** unconditionally on missing strings — no duplicate static `.pot` parity extractor at `EndOfTask`). |
| `I18N-003` | `odoo-i18n` Sync Gate | Reject with **`ERROR`** if multiple conflicting `.po` files exist for the same language (e.g., `i18n/vi_VN.po` AND `i18n/vi.po`). Any configured POSIX locale in `plugins.odoo_i18n.locales` (checking single existing `i18n/<posix_lang>.po` first; if missing, resolving canonical Odoo `.po` filename statically via `01_base/community/odoo/addons/base/data/res_lang_data.xml`, e.g., `vi_VN` → `i18n/vi.po`, preventing duplicates) is checked read-only via `msgmerge` staged in `<git-common-dir>/.harness/tmp/<tid>/` during `EndOfTask` (never mutating worktree `.po` files in place): stale `.po` or `untranslated_count > 0` / `fuzzy_count > 0` -> `WARN` if `main_commit_count == 0 and prior_releases == 0`, **`ERROR`** when `main_commit_count >= 1` or `prior_releases >= 1`. |
| `I18N-004` | `odoo-i18n` Compiler | `msgfmt --check-format --check-header` or `oca-checks-po` detects syntax errors, duplicate msgid, or `%s`/`%(k)s` placeholder mismatch -> **`ERROR`** unconditionally regardless of `main_commit_count`. |
| `I18N-005` | `odoo-i18n` Report Bridge | Missing `i18n_report.v1.json`, omitted locale table in `AADR-06` `REVIEW_REPORT.md`, or translation-only `.po`/`.pot` (`i18n[]`) release diff classified above `patch` in `AADR-08` -> **`ERROR`**. *(All `odoo-i18n` `hook_handlers[]` events shared with `odoo-stack` — `VerifyFast`, `EndOfTask`, `VerifyFull`, and `ReviewRender` — MUST declare `priority: 30` `> odoo-stack` `priority: 20` so alphabetical `"odoo-i18n" < "odoo-stack"` never triggers `PLUG-001`. When `odoo-i18n` is enabled, `odoo-i18n/plugin.json` `allowed_commands[]` permits Worker invocation of `odoo-harness i18n sync <target_unit>` [`allow_stages: ["AADR04_EXEC_LOOP"]`, `allow_unit_arg: true`, `allow_flags: ["--json"]`, `scoped_mutating: true`, `mutating_paths: ["<target_unit_path>/i18n/*.pot", "<target_unit_path>/i18n/*.po"]`], which merges missing `msgid`s from `.harness/runs/<tid>/i18n_pot_diff.txt` when present OR extracts AST/XML translatable strings statically into `i18n/<module>.pot` on initial runs prior to `AADR-05` `I18N-002`, before updating `.po` files via `msgmerge`.)* |

---

## 4. Binary Acceptance Criteria (`AC-01..18`)

- [ ] **AC-01**: *(Core + active `verifiers`/`dev-pipeline` in `T-016`, full multi-plugin sweep in `T-009`)* Git-tracked `harness/core/skills/` contains strictly curated Agentic Core skills (`.agents/skills/` is gitignored projection only); all active domain skills reside under `harness/plugins/<id>/skills/`, declare in `plugin.json`, and pass `plugin.v1.json` validation (`SKILL-GOV-002`).
- [ ] **AC-02**: Non-official third-party workflow and unrelated skills are pruned and replaced in `scripts/harness-install-files.txt` by explicit curated core skill paths under `harness/core/skills/`.
- [ ] **AC-03**: All 5 translated `ba-*` skills and the 5 consolidated `odoo-stack` skills pass `SKILL-GOV-003` with `0` non-English instructional prose hits.
- [ ] **AC-04**: All Agentic Core and plugin skills pass `SKILL-GOV-004` with `0` vendor-locked `.claude/`/`CLAUDE.md`/Cursor/Codex-only tokens and valid frontmatter compatible with `agy`, Claude Code, Codex, Cursor, and Paseo.
- [ ] **AC-05**: *(Implemented in `T-009` once all S1+S2 plugins exist)* Running `odoo-harness install <target> --plugins ba-pipeline,dev-pipeline` installs Agentic Core + isolated stack-agnostic BA & dev skills with zero Odoo code or skills; adding `--plugins odoo-stack` adds pure Odoo skills cleanly.
- [ ] **AC-06**: Skill Finder intake gate rejects raw unported external skills lacking English/generic+`agy` compliance and schema binding.
- [ ] **AC-07**: `adversarial-review` ported from `poteto/noodle` to `harness/plugins/dev-pipeline/skills/adversarial-review/SKILL.md` passes `SKILL-GOV-003` and `SKILL-GOV-004`.
- [ ] **AC-08**: *(Implemented in `T-008a`)* `qa_review.v1.json` validates composite `(task_id, phase, qa_round)` at `.harness/runs/<tid>/qa_review.pre_tdd.r<N>.json` (`qa_review.ac_contract_sha256 == sha256(ac_contract.json)`, `qa_edge_cases_checked: true` on `PASS`) and `.harness/runs/<tid>/qa_review.post_code.r<N>.json` (`commit_sha == W`, `proof_state_sha256`, `qa_edge_cases_checked: null`). `blocking_count` counts unresolved `blocker + major` findings (`minor` non-blocking); `PLUG-003` blocks across ALL `work_kind` values when `blocking_count > 0` (`tinker` runs 1-lens `Skeptic`, others 3 lenses). Cold reviews emit `REVIEW_BASELINE.json` (`settled_decisions[]`, `round1_full`/`round2_delta`), cap at **2 rounds** (Round 1 Full -> Class-of-Bug + TDD Patch -> Round 2 `round2_delta`), pass at `0` blockers / `0` majors, and HARD STOP via `[GAP | AMBIGUITY]` for human clarification if Round 2 finds any verified blocker/major.
- [ ] **AC-09**: *(Implemented in `T-024b`)* `PreToolUse` + `P-CEDAR` (`SKILL-GOV-001`) policy matrix & hook tests deny Worker attempts (`ODOO_HARNESS_AGENT=1`) targeting skills outside `active_stage.allowed_skills` (`exit 1` / `exit 2`); physical worktree recursive `projected_skills.sha256` integration is proven in `T-008a` (`AC-15`) & `T-009` (`M2`), and S3 container unmount in `T-019`.
- [ ] **AC-10**: `harness/plugins/odoo-i18n/plugin.json` passes `plugin.v1.json` (`kind: "i18n"`, `depends_on: ["odoo-stack"]`, registering allowlisted `odoo-harness i18n sync <target_unit>` in `allowed_commands[]`) and can be disabled cleanly without breaking `odoo-stack`.
- [ ] **AC-11**: Given `_(f"Hello {name}")`, `self.env._(f"Hi {x}")`, or unwrapped `UserError("Bad value")` / `AccessError("Denied")` / `RedirectWarning(...)`, `I18N-001` flags an `ERROR`.
- [ ] **AC-12**: Running `I18N-002` twice consecutively on the same addon in `VerifyFull` Stage 2 DB (`odoo-bin --i18n-export`) emits byte-identical normalized `.pot` exports (`diff == 0`), verifies normalized `msgid` set containment against `i18n/<module>.pot`, and writes `.harness/runs/<tid>/i18n_pot_diff.txt` + fails `ERROR` if any DB `msgid` is missing from `<module>.pot`.
- [ ] **AC-13**: Given configured `plugins.odoo_i18n.locales` (checking single existing `i18n/<posix>.po` first before defaulting via `res_lang_data.xml`, failing `ERROR` if both `vi_VN.po` & `vi.po` coexist), `I18N-003` runs read-only `msgmerge` staged inside `<git-common-dir>/.harness/tmp/<tid>/` (preserving clean worktree `.po` files during `EndOfTask`) and returns `WARN` when `main_commit_count == 0 and prior_releases == 0` and `ERROR` once `main_commit_count >= 1` or `prior_releases >= 1` (while `odoo-harness i18n sync <target_unit>` merges missing `i18n_pot_diff.txt` strings into `.pot` before updating `.po`), and `I18N-004` (`msgfmt --check-format --check-header` and `oca-checks-po` syntax/duplicate/placeholder checks) **always exits `ERROR` regardless of `main_commit_count`**.
- [ ] **AC-14**: `I18N-005` emits valid `i18n_report.v1.json`, injects translation metrics into `AADR-06` `REVIEW_REPORT.md` via `ReviewRender`, and maps `.po`/`.pot`-only deltas to `patch` in `AADR-08`.
- [ ] **AC-15**: *(Implemented in `T-008a`)* Under the **2-Zone SSOT + Projection** layout (`SKILL-GOV-002`), source Git `harness/core/skills/` contains Core skills only while gitignored `.agents/skills/` receives deterministic projection of enabled plugins (plus per-stage `<worktree>/.agents/skills/` recursive `projected_skills.sha256` refresh in `fsm/`), and disabling a plugin removes its projected skills cleanly (`changed == 0` on repeated sync).
- [ ] **AC-16**: Under the **Semi-Open Staging Ratchet** (`SKILL-GOV-006`), `PreToolUse` + `P-CEDAR` denies `Agent::"worker"` `Write` to `harness/core/skills/**`, `harness/plugins/**/skills/**`, `.agents/skills/**`, and (across all `AADR-01..08` stages) `.harness/staging/skills/**`, and denies `LoadSkill` from `.harness/staging/skills/**` for all principals (`exit 1` / `exit 2`); direct-write `create-verification-skill` and `create-formal-verification-skill` are retired, and offline human-initiated `find-skills` stages proposals solely into `.harness/staging/skills/`.
- [ ] **AC-17**: The **Self-Reconciled Odoo Skill Pipeline** (`sync-standards` `scope=standards` + `skill-creator` + `reconcile_skills.py` querying `odoo_<series>_core_index.json.gz`, `profile.yaml`, & `01_base/` directly without a duplicate `extract_odoo_facts.py` or `generated_facts.{md,json}`) runs deterministically (`drift == 0` across 2 runs) and fails (`exit 1`) on any synthetic hallucinated API injected into an `odoo-stack` skill fence (`SKILL-GOV-005`), ahead of `T-009` `M2`.

---

- [ ] **AC-18**: A host with native isolated reviewers completes the required review without a provider CLI. A configured isolated runner can produce the same QA contract. If neither capability exists, the Harness supplies a review packet and leaves the gate pending. Both review phases reject missing or stale evidence. Verify the isolation metadata and expected lens count for each `work_kind` and demonstrate the same review contract on two approved host configurations.

## 5. Vertical Slices (`S1`–`S4`) & Ordering

| # | Task ID | Scope | AC |
| --- | --- | --- | --- |
| **S1 (Pre-Phase C, Done)** | `T-015` | *(Locked historical `done` baseline snapshot — `MEM-HIST-002`)* Prune non-official & bloated skills, consolidate `odoo-stack` skills grounded in `01_base/`, translate 5 `ba-*` skills to English, port to generic/`agy`, wire `scope=standards`, baseline manual intake/lint (`AC-02..04, 06, 07`) | `AC-02..04, AC-06, AC-07` |
| **S2 (Pre-Phase C, Milestone M1)** | `T-016` | Move Core SSOT to `harness/core/skills/`, relocate curated `ba-*` & `odoo-*` skills into dormant `harness/plugins/{ba-pipeline,odoo-stack}/skills/` (tracked in Git, unprojected until `T-003`/`T-001a`), prune/archive `perfect-docs` until `T-019`, make `.agents/skills/` gitignored projection (`sync-skills`), update `doctor` to validate projected `.agents/skills/` strictly against `Core + enabled_plugins`, enable `dev-pipeline` incrementally (`plugin.json` registering `hook_handlers` `"QAReview"` -> `scripts/qa_gate.py:run_qa`, `adversarial-review/SKILL.md` [`work_kind` dispatch, zero `pre_tdd` LOC heuristics, `REVIEW_BASELINE.json` + 2-round `0B/0M` gate + 3-gate anti-derivative discipline], `qa_review.v1.json`), sync `odoo-auto-develop/SKILL.md` newsfragment guidance, retire `create-*`, enforce automated `SKILL-GOV-002, 006` intake quarantine (`AC-01` scoped to Core + enabled `verifiers`/`dev-pipeline`; full `AC-01`/`AC-05` multi-plugin check in `T-009`), and seal `harness/core/skills/` + `verifiers/plugin.json` + `verifiers/skills/` in Milestone Lock `M1` (keeping downstream `harness/plugins/{ba-pipeline,dev-pipeline,odoo-stack,deploy-harden}/` unlocked until `M2`; *(runtime projection `AC-08/15` delivered in `fsm/` `T-008a` and `AC-09` hook tests in `T-024b`)*) | `AC-01` (partial), `AC-06`, `AC-07`, `AC-16` |
| **S3 (Phase C Optional Plugin)** | `T-017` | Standalone `harness/plugins/odoo-i18n/` (`plugin.json` w/ allowlisted `i18n sync`, `odoo-i18n` skill, `I18N-001..005`, `i18n_report.v1.json`) post-`M2` (`blocked_by: ["T-009"]`) | `AC-10..14` |
| **S4 (Phase C Skill Grounding)** | `T-018` | 3-Source Self-Reconciled Odoo Skill Pipeline (`sync-standards` branch crawl + `skill-creator` + `reconcile_skills.py` directly against `odoo_<series>_core_index.json.gz`/`profile.yaml`/`01_base/`) ahead of `T-009` `M2` (`blocked_by: ["T-023"]`) | `AC-17` |

---

## 6. Risks & Validation

- **Risk:** Existing `harness/cli.py` `doctor` checks `.agents/skills/<CURATED_SKILLS>` paths → update `installer.py` / `doctor` in `T-016` to verify `harness/core/skills/` SSOT and projected `.agents/skills/` strictly against `Core + enabled_plugins` cleanly while keeping `test_doc_contracts.py` green.
- **Validation:** `uv run pytest tests_harness/test_aadr10_skill_gov_and_i18n.py -v` + `uv run odoo-harness premerge`.
