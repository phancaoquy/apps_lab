<!-- HARNESS:BEGIN -->
# `apps_lab`: Odoo Coding Agent Harness (Version-Generic, Community / Enterprise)

Start from the requested outcome. Read [`docs/README.md`](docs/README.md) (Repository Map) and [`docs/WORKFLOW.md`](docs/WORKFLOW.md) (Authority, Scope, Missing Capabilities, Four Enforcement Levels).

## Workspace Map

| Path | Role | Mutability / Notes |
| --- | --- | --- |
| `01_base/community/` | Upstream Odoo Community core | **READ-ONLY**, gitignored; series via `uv run odoo-harness detect-version` (**19.0**) |
| `01_base/enterprise/` | Optional Odoo Enterprise addons | **READ-ONLY**, gitignored; enabled via `plugins.odoo_stack.edition: enterprise` or `ODOO_EDITION=enterprise` |
| `02_modules/apps/` | Reusable greenfield OCA addons | Never depend on `02_modules/custom/` |
| `02_modules/custom/` | Project-specific customization addons | Can depend on `02_modules/apps/` |
| `docs/` | Input to output doc pipeline | `00_raw_inputs/` (**READ-ONLY**) to `06_project/`, `docs/README.md`, `docs/WORKFLOW.md`, `GLOSSARY.md` |
| `harness/` | Config, checks, CLI, hooks | `harness/config.yaml`, `standards/versions/{16.0..20.0}/`, `projects.py`, `data/`, `search_index.py`, `context_packer.py`, `installer.py` |
| `scripts/` | Cross-platform installer/updater | `install-harness.ps1`, `install-harness.sh`, `harness-install-files.txt` |
| `docker/` | Dev/test and prod Compose | `odoo:<series>` auto-resolved + `docker/docker-compose.enterprise.yml` overlay |
| `.github/workflows/` | CI/CD workflows | `ci-stage1.yml`, manual `ci-stage2-runtime.yml`, gated `cd-deploy.yml` |
| `.agents/` | Skill projection and hooks | `.agents/skills/` (from `harness/core/skills/` + plugins, `T-016`), `.agents/hooks.json` |
| `.harness/evidence/` | Verification bundles | Machine-generated `.json` + `latest-<module>.md` |

## Non-Negotiable Rules

1. **Authority and scope (`docs/WORKFLOW.md`):** Inspection does not authorize edits, starting services, or changing policy. Code conventions and configurable defaults are not authority for missing product policy. Invoke `encode-invariant` or `improve-harness` only when explicitly requested.
2. **Deterministic gates over prose:** `odoo-harness`, `.ruff.toml`, `eslint.config.cjs`, and `.agents/hooks.json` enforce formatting, imports, OCA manifest/lint/PO rules, version-profiled XML/Python/OWL rules, cross-module XML ID/`_inherit`, multi-company guards, edition/architecture/slop checks, BA openness/freeze gates, `AC-XX` traceability, and LOC/Python/OWL limits. Never bypass hooks (`--no-verify` is blocked).
3. **Ground in `01_base/` before coding:** Inspect `01_base/community/` (and `01_base/enterprise/` if Enterprise) via `uv run odoo-harness search --mode ast_outline|code_stripped` (`ICodeSearch`). Direct raw reads on `01_base/` are intercepted during `AADR-04`.
4. **BA handoff and HITL nodes:** `docs/02_specs/<target_unit>/<target_unit>.md` (legacy flat `<module>.md` during transition) and `docs/01_requirements/` must have `0` unresolved `[OQ]`/`TBD` items (`BA-OQ-001`) and pass `check-ac`. Only humans sign `approval_lock.json` at `HITL-1:spec` via `odoo-harness approve` (absorbs legacy `APPROVED.lock`, immutable at `HITL-2`). Flow: `HITL-1:spec -> HITL-2:arch_design -> HITL-3:code_core -> HITL-4/5:acceptance+release`.
5. **Evidence before done:** Local Stage 1 completes only when `uv run odoo-harness verify <module>` passes and writes `.harness/evidence/latest-<module>.md` (operators verify `uv run odoo-harness check-state`). In `AADR04_EXEC_LOOP`, Workers run read-only Fast Tier `uv run odoo-harness verify <unit> --scoped` only; Trusted Kernel writes `proof_state.json` and `.harness/evidence/`. Stage 2 Docker runs on CI or the deploy server after Stage 1 passes.
6. **English-first and no unsolicited text files (`DOC-LANG-001`, `OUT-LANG-001`, `TEXT-FILE-001`):** Write all agent responses, living docs, specs, comments/docstrings, and skills in native English first (switch only on explicit user request; `docs/00_raw_inputs/` and `i18n/*.po` are exempt). Default to **not** creating new `.md`, `.txt`, `.rst`, `.adoc`, or `.log` files (structured `.json`/`.jsonl` files remain allowed); create prose/text files only on explicit user request (`ODOO_HARNESS_ALLOW_TEXT_FILES=1` or `ODOO_HARNESS_EXPLICIT_TEXT_PATHS`) or inside canonical pipeline paths (`docs/{01_requirements,02_specs,03_adr,04_plans,06_project}/`, `02_modules/**/readme/`).

## Tool Routing (Built-in vs Custom CLI)

- **File read/edit/create:** Use built-in `read_file`, `edit_file`, and `write_file` instead of shell readers/redirects (`bat`, `Get-Content`, `sed`) so `PreToolUse` / `PostToolUse` hooks (`odl`, `ruff`, `odoo19_structural`) fire automatically.
- **Odoo core and doc lookup:** Use `uv run odoo-harness search --mode ast_outline|code_stripped` (`ICodeSearch`) and `uv run odoo-harness context <target_unit>` (sanitized, excludes `**/tests/{golden,ac}/**`). Direct raw reads on `01_base/` are intercepted during `AADR-04`.
- **Verification and readiness:** Use `uv run odoo-harness verify`, `lint`, `scaffold`, `premerge`, and live `doctor` (do not maintain a static tool-registry markdown).

## Mandatory Harness Commands

```powershell
# Unified pre-merge gate (mirrors Stage 1 CI locally) and live readiness check
uv run odoo-harness premerge [--pr-base <ref>] [--json]
uv run odoo-harness doctor

# Scaffold a version-appropriate OCA module
uv run odoo-harness scaffold <name> --tier <apps|custom> --summary "<summary>" --depends base,... [--with-owl]

# Search core/modules/specs/ADRs (FTS5) and pack 1-shot context
uv run odoo-harness search "<query>" [--scope all|base|modules|docs] [--limit 10]
uv run odoo-harness context <module_name> [--json]

# BA, AC, risk tier, spec, memory, and freeze checks
uv run odoo-harness check-ba <name>
uv run odoo-harness check-ac <name>
uv run odoo-harness check-spec <name>
uv run odoo-harness classify [<name>]
uv run odoo-harness check-memory
uv run odoo-harness guard-freeze

# Human-only approval and lock signing (blocked for agents)
uv run odoo-harness approve <spec|architecture|design|adr|feature|task|harness> [<target>] [--tid <tid>] [--by <github_user>]

# Impact graph, task split, and AC debug gate
uv run odoo-harness impact [<module>] [--base <ref>] [--json | --mermaid]
uv run odoo-harness task split <module> [--with-owl] [--dry-run] [--json]
uv run odoo-harness debug start|repro|propose|verify|status

# Stage 1 lint, verify, LOC budget, and Docker Stage 2 tests
uv run odoo-harness lint 02_modules/<tier>/<name> [--fix]
uv run odoo-harness verify <name> [--scoped] [--fail-fast] [--format goal] [--ac AC-01]
uv run odoo-harness verify-changed [--scoped] [--fail-fast] [--format goal]
uv run odoo-harness check-loc --mode <commit|pr|feature>
uv run odoo-harness test <name>

# Project state, ADRs, index, and consumer install/update
uv run odoo-harness status
uv run odoo-harness task next
uv run odoo-harness check-state
uv run odoo-harness render-status
uv run odoo-harness adr new "<title>"
uv run odoo-harness log "<summary>"
uv run odoo-harness build-index
uv run odoo-harness install <dir>
uv run odoo-harness update <dir>

# Multi-version standards sync and multi-project registry
uv run odoo-harness detect-version [--target <dir>]
uv run odoo-harness sync-standards [--version auto|<series>] [--offline] [--apply]
uv run odoo-harness project list
uv run odoo-harness project register <name> <path>
uv run odoo-harness project sync [--all]
```

- **Worker permission notes:** `check-loc` is read-only allowlisted for Workers; `check-state` is Human/CI-only. Autonomous `bugfix` Workers run `debug repro` only inside Kernel-opened `AADR04_DEBUG_GATE`; `debug start|propose|verify` are Kernel/Human-only.

## Execution Protocol (Lean-Style Auto Loop)

1. **Ground truth:** Never self-verify mentally; treat `uv run odoo-harness verify <unit> --scoped --fail-fast --format goal` as sole ground truth.
2. **Single active goal:** Focus on `active_goal` in Proof State JSON; never skip/stub (`pass`, `...`, `NotImplementedError`, `unittest.skip`) or edit `tests/golden/` or human-locked `tests/ac/`.
3. **Bugfix/CR scoping:** Inspect failures with `uv run odoo-harness verify <unit> --scoped` or `uv run odoo-harness debug repro` (never `debug start|propose|verify`), and scope checks with `odoo-harness impact`. Autonomous AADR-07 FSM requires `stage2.enabled: true`; Stage 1 workstations run `verify --scoped` / `premerge`.
4. **Circuit breaker:** On `CIRCUIT_OPEN` (`max_stage_retries: 3`, `max_epoch_failed_attempts: 12`, `consecutive_identical_fail: 3` in `harness/config.yaml`), stop and hand diff plus goal summary to the human.

## Execution Delegation Priority

- **Orchestrator role:** Prefer Antigravity (`agy`) Gemini models (`gemini-pro-orchestrator-neon` / `gemini-4-*`) for planning, coordination, and review rather than heavy code execution.
- **Execution priority order:** Delegate implementation and test execution in strict order: `1)` Codex `sol` (`codex/gpt-6-sol`), `2)` Antigravity (`agy`) Claude and GPT models (`claude-sonnet-5-5` / `claude-opus-5-5` / 3P GPT), `3)` Gemini models (fallback only when higher tiers are unavailable or exhausted).
- **Fallback hygiene:** Inspect `list_profiles`, `list_providers`, and `list_models` before delegating, honor quota limits, and state the chosen tier explicitly when falling back.

## Default Agent Output Format (`P = 1.0` Contract)

- **Template contract:** Load `.agents/skills/agentic-state-output/SKILL.md` for every operational task and match its `5` templates (`[DONE | REVIEW_REQUIRED]`, `[DONE | CLOSED]`, `[GAP | AMBIGUITY]`, `[ERROR | <CODE>]`, `[IN_PROGRESS]`).
- **Deterministic checks:** Start line 1 with `[STATE | SUBSTATE] <Task-ID / Stage>: <summary>` (no greetings or meta-intros), keep structural labels for `OUT-STATE-001..004` and English-first default prose for `OUT-LANG-001` (`harness/checks/state_output.py` / `stop_gate.py`), and never run `uv run odoo-harness approve`. Standalone cold review lenses use `## Lens Verdict:` and are exempt; synthesized lead verdicts still follow `[STATE | SUBSTATE]`.
- **STE80 and scannable routing (Soft Rule `P < 1.0`):** Follow `.agents/skills/ste80-humanizer/SKILL.md`: BLUF first, `<= 2` consecutive prose sentences, `3-5` bullets/group, inline numbers (`3/5`, `14s`, `+12/-4`), tables `<= 4` cols / `<= 8` words/cell, bold-led short bullets (`<= 15-20` words, max `2` levels), and 1 grouped code block for copy-paste commands. Never alter `[STATE | SUBSTATE]`, required section labels, verbatim logs, paths, or CLI commands.

## Autonomous Workflow & Ratchet

- **Pre-implementation decisions:** Route trade-offs to `design-principles`, outcome bars to `project-goals`, and spikes to `empirical-research` (`blast-radius` for change impact).
- **Greenfield loop:** Use `odoo-auto-develop` (`Ground -> Scaffold -> Implement + Tests -> Verify Loop -> Cold Review -> Ratchet`).
- **Standards and ratchet:** Apply [CODING_STANDARDS.md](CODING_STANDARDS.md) for judgment and [docs/patterns/encoding-invariants.md](docs/patterns/encoding-invariants.md) for invariant encoding.
- **Adversarial anti-loop gate:** Fix verified findings at the class-of-bug level with tests across coupled surfaces, and emit `[GAP | AMBIGUITY]` on ambiguity. Cap review at `2` rounds (`round1_full` -> Patch -> `round2_delta` via `REVIEW_BASELINE.json`): pass at `0` blockers / `0` majors (`blocking_count == 0`; `minor` never loops), and trigger HARD STOP via `[GAP | AMBIGUITY]` on any Round-2 blocker/major.
<!-- HARNESS:END -->
