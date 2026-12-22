<!-- HARNESS:BEGIN -->
# `apps_lab` — Odoo Coding Agent Harness (Version-Generic, Community / Enterprise)

Start with the requested outcome and inspect [`docs/README.md`](docs/README.md) (Repository Map) and [`docs/WORKFLOW.md`](docs/WORKFLOW.md) (Authority, Scope, Missing Capabilities, 4 Enforcement Levels).

## Workspace Map

- `01_base/community/` — Upstream Odoo **Community** (**READ-ONLY**, gitignored). Active series is auto-detected from `01_base/community/odoo/release.py` via `uv run odoo-harness detect-version` (currently **19.0**). Source of truth for ORM, views, XML IDs, and security groups. Never edit or commit files here.
- `01_base/enterprise/` — Optional upstream Odoo **Enterprise** addons matching `01_base/community/` (**READ-ONLY**, gitignored, enabled when `harness/config.yaml` sets `plugins.odoo_stack.edition: enterprise` [or legacy `odoo.edition: enterprise`] or `ODOO_EDITION=enterprise`).
- `02_modules/apps/` — Reusable greenfield OCA-compliant product modules (must never depend on `02_modules/custom/`).
- `02_modules/custom/` — Project-specific customization modules.
- `docs/` — Unified **Input → Output** documentation & state pipeline (`00_raw_inputs/` **READ-ONLY** → `01_requirements/` → `02_specs/` → `03_adr/` → `04_plans/` → `05_workflows/` → `06_project/`), repository map (`docs/README.md`), authority workflow (`docs/WORKFLOW.md`), invariant pattern (`docs/patterns/encoding-invariants.md`), and `GLOSSARY.md`.
- `harness/` — Foundation config (`harness/config.yaml`), version-generic standards hub (`harness/standards/versions/{16.0..20.0}/`), multi-project manager (`projects.py`), static checkers, versioned compressed core index (`harness/data/`), SQLite FTS5 search (`search_index.py`), context packer (`context_packer.py`), version-aware installer/updater (`installer.py`), scaffolder, state engine, and Antigravity hooks.
- `scripts/` — Safe cross-platform installer/updater (`install-harness.ps1`, `install-harness.sh`, `harness-install-files.txt`).
- `docker/` — Hardened dev/test (`odoo:<series>` auto-resolved from `01_base` + `docker/docker-compose.enterprise.yml` overlay) and production Compose configs.
- `.github/workflows/` — Stage 1 CI (`ci-stage1.yml`), manual Stage 2 Docker runtime (`ci-stage2-runtime.yml`), and gated production CD (`cd-deploy.yml`).
- `.agents/` — Runtime skill discovery projection (`.agents/skills/`, transitioning in `T-016` to a gitignored projection sourced from `harness/core/skills/` Core SSOT and `harness/plugins/*/skills/`) and lifecycle guardrails (`.agents/hooks.json`).
- `.harness/evidence/` — Machine-generated verification bundles (`.json` + `latest-<module>.md`).

## Non-Negotiable Rules

1. **Authority & Scope (`docs/WORKFLOW.md`)**: Inspection does not authorize edits, starting services, or changing policy. Code conventions and configurable defaults are not authority for missing product policy. Only invoke Harness meta-skills (`encode-invariant`, `improve-harness`) when explicitly requested.
2. **Deterministic gates over prose**: Formatting, imports, OCA manifest/lint/PO rules, version-profiled XML/Python/OWL rules, cross-module XML ID & `_inherit` validation, multi-company guards, edition/architecture/slop checks, BA openness/freeze gates, spec `AC-XX` traceability, and tiered LOC + low-level Python/OWL limits are enforced automatically by `odoo-harness`, `.ruff.toml`, `eslint.config.cjs`, and `.agents/hooks.json`. Never bypass hooks (`--no-verify` is blocked).
3. **Ground in `01_base/community/` (and `01_base/enterprise/` if Enterprise) before coding**: Inspect `01_base/` via `uv run odoo-harness search --mode ast_outline|code_stripped` (`ICodeSearch`) to confirm real Odoo model, field, view, and security XML names instead of guessing. Direct raw file reads on `01_base/` are intercepted during `AADR-04` execution.
4. **BA -> Coding handoff boundary & HITL nodes**: Before implementing a module, `docs/02_specs/<target_unit>/<target_unit>.md` (legacy flat `<module>.md` during transition) / `docs/01_requirements/` must have **0 unresolved `[OQ]` / `TBD` items** (`BA-OQ-001`) and pass `check-ac`. `approval_lock.json` (signed at `HITL-1:spec`, absorbing legacy `APPROVED.lock`, never mutated at `HITL-2`) hashes requirements, specs, and diagrams, and can only be signed by a human via `odoo-harness approve`. HITL nodes: `HITL-1:spec` -> `HITL-2:arch_design` -> `HITL-3:code_core` -> `HITL-4/5:acceptance+release`.
5. **Never claim done without evidence**: Interactive local Stage 1 verification is only complete after `uv run odoo-harness verify <module>` passes Stage 1 and writes `.harness/evidence/latest-<module>.md` (Human/CI operators verify `uv run odoo-harness check-state`). During autonomous FSM `AADR04_EXEC_LOOP`, Workers are restricted to read-only Fast Tier `uv run odoo-harness verify <unit> --scoped` (zero Full Tier execution or `.harness/{runs,evidence}/` writes), while Trusted Kernel writes `proof_state.json` & `.harness/evidence/`. Stage 2 Docker runtime runs on CI / the deploy server after Stage 1 passes.

## Tool Routing (Built-in vs Custom CLI)

- **File read/edit/create**: Prefer the agent's built-in tools (`read_file`, `edit_file`, `write_file`) over shell readers/redirects (`bat`, `Get-Content`, `sed`) so `PreToolUse` / `PostToolUse` hooks (`odl` + `ruff` + `odoo19_structural`) fire automatically with lower latency.
- **Odoo core & doc lookup**: Inspect `01_base/` via `uv run odoo-harness search --mode ast_outline|code_stripped` (`ICodeSearch`) and unit-scoped `uv run odoo-harness context <target_unit>` (which routes through `ICodeSearch`'s comment-stripping sanitizer and `**/tests/{golden,ac}/**` exclusions). Direct raw file reads on `01_base/` are intercepted during `AADR-04` execution.
- **Verification, linting & readiness**: Run `uv run odoo-harness verify`, `uv run odoo-harness lint`, `uv run odoo-harness scaffold`, `uv run odoo-harness premerge`, and `uv run odoo-harness doctor` (live toolchain check — do not maintain a static tool-registry markdown).

## Mandatory Harness Commands

- Unified pre-merge gate (mirrors Stage 1 CI locally):
  `uv run odoo-harness premerge [--pr-base <ref>] [--json]`
- Check environment readiness (supports `--json`):
  `uv run odoo-harness doctor`
- Scaffold a version-appropriate OCA module (`--dry-run`, `--with-owl`, `--kind`):
  `uv run odoo-harness scaffold <name> --tier <apps|custom> --summary "<summary>" --depends base,... [--with-owl]`
- Search Odoo core, modules, specs & ADRs via SQLite FTS5 / pack 1-shot context:
  `uv run odoo-harness search "<query>" [--scope all|base|modules|docs] [--limit 10]`
  `uv run odoo-harness context <module_name> [--json]`
- Validate BA, AC quality, risk tier, spec, memory & freeze guards:
  `uv run odoo-harness check-ba <name>` / `check-ac <name>` / `check-spec <name>` / `classify [<name>]` / `check-memory` / `guard-freeze`
- Human-only approval & hash lock signing (blocked for agents):
  `uv run odoo-harness approve <spec|architecture|design|adr|feature|task|harness> [<target>] [--tid <tid>] [--by <github_user>]`
- Scope, impact graph, task split & AC debug gate:
  `uv run odoo-harness impact [<module>] [--base <ref>] [--json | --mermaid]`
  `uv run odoo-harness task split <module> [--with-owl] [--dry-run] [--json]`
  `uv run odoo-harness debug start|repro|propose|verify|status` *(autonomous FSM `bugfix` Workers run `debug repro` strictly inside `AADR04_DEBUG_GATE`; `start|propose|verify` are Kernel/Human-only — in interactive `!context.fsm_active` sessions, inspect failures with read-only `verify --scoped` / `pytest` or let Human/Kernel initialize the debug gate)*
- Run Stage 1 lint, verify, LOC budget & Docker Stage 2 tests:
  `uv run odoo-harness lint 02_modules/<tier>/<name> [--fix]` / `verify <name> [--scoped] [--fail-fast] [--format goal] [--ac AC-01]` / `verify-changed [--scoped] [--fail-fast] [--format goal]` / `check-loc --mode <commit|pr|feature>` *(read-only allowlisted for Workers)* / `test <name>`
- Project state, ADRs, index & safe consumer repo install/update:
  `uv run odoo-harness status` / `task next` / `check-state` *(Human/CI-only; not Worker-allowlisted)* / `render-status` / `adr new "<title>"` / `log "<summary>"` / `build-index` / `install <dir>` / `update <dir>`
- Multi-version standards sync & central multi-project management:
  `uv run odoo-harness detect-version [--target <dir>]` / `sync-standards [--version auto|<series>] [--offline] [--apply]` / `project list` / `project register <name> <path>` / `project sync [--all]`

## Execution Protocol (Lean-Style Auto Loop)

1. Never self-verify by mental simulation; treat `uv run odoo-harness verify <unit> --scoped --fail-fast --format goal` as sole ground truth.
2. Focus strictly on the single `active_goal` in Proof State JSON; do not skip/stub (`pass`, `...`, `NotImplementedError`, `unittest.skip`) or edit `tests/golden/` or any human-locked `tests/ac/` under `approval_lock.json`.
3. For `bugfix`/`CR`, inspect failing tests deterministically via `uv run odoo-harness verify <unit> --scoped` or `uv run odoo-harness debug repro` (autonomous FSM `bugfix` Workers start in Kernel-initialized `OPEN` `AADR04_DEBUG_GATE` and run `debug repro` once; interactive `!context.fsm_active` edits are still subject to Stage 1 `premerge`/`verify` gates — never `debug start|propose|verify`), and use `odoo-harness impact` to scope verification. Autonomous AADR-07 FSM execution requires a Stage 2-capable host (`stage2.enabled: true`), while Stage 1 dev workstations run `verify --scoped` / `premerge`.
4. On `CIRCUIT_OPEN` (reaching `harness/config.yaml` `fsm` limits: `max_stage_retries: 3`, `max_epoch_failed_attempts: 12`, `consecutive_identical_fail: 3`), stop and hand off diff + goal summary to the human reviewer.

## Default Agent Output Format (`P = 1.0` Contract)

- For every operational task (implementation, verification, gap/ambiguity pause, blocker escalation, or progress checkpoint), load `.agents/skills/agentic-state-output/SKILL.md` (runtime-projected Core skill path) and construct responses strictly matching its 5 templates (`[DONE | REVIEW_REQUIRED]`, `[DONE | CLOSED]`, `[GAP | AMBIGUITY]`, `[ERROR | <CODE>]`, `[IN_PROGRESS]`), written using **STE80 concise technical English** (`.agents/skills/ste80-humanizer/SKILL.md`, Guide-Only Soft Rule `P < 1.0`; structural `[STATE | SUBSTATE]` & section contracts are enforced deterministically at `P = 1.0` via `OUT-STATE-001..004` in `harness/checks/state_output.py` / `stop_gate.py`).
- Start line 1 directly with `[STATE | SUBSTATE] <Task-ID / Stage>: <summary>` (zero greetings or meta-intros), preserve structural labels for deterministic parsing (`harness/checks/state_output.py` / `stop_gate.py`), and never run `uv run odoo-harness approve` on the human reviewer's behalf. *(Standalone cold adversarial-review lens reports emitted by `adversarial-review` use `## Lens Verdict:` as their capture header and are exempted from `[STATE | SUBSTATE]` line-1 checks while synthesized lead verdicts still follow `[STATE | SUBSTATE]`.)*
- **Scannable Format Routing (Soft Rule `P < 1.0`, inside required sections):** Lead with the conclusion (BLUF), cap consecutive prose to `<= 2` sentences (`3-5` bullets/group), quantify progress/metrics/diffs with inline numbers (`3/5`, `14s`, `+12/-4`), use compact Markdown tables (`<= 4` cols, `<= 8` words/cell) for comparisons or `>= 3` multi-field items, use bold-led short bullets (`1` idea, `<= 15-20` words, max `2` levels) for ideas/requirements/findings, and numbered action steps with a single grouped code block for copy-paste commands. Never alter `[STATE | SUBSTATE]`, required section labels, verbatim logs, paths, or CLI commands.

## Autonomous Workflow & Ratchet

- Use `odoo-auto-develop` for greenfield modules (`Ground -> Scaffold -> Implement + Tests -> Verify Loop -> Cold Review -> Ratchet`).
- Judgment criteria live in [CODING_STANDARDS.md](CODING_STANDARDS.md); repeatable invariant encoding follows [docs/patterns/encoding-invariants.md](docs/patterns/encoding-invariants.md).
- **Adversarial Anti-Loop Gate:** Fix verified findings at the **class-of-bug** level backed by automated tests across coupled surfaces before re-review; emit `[GAP | AMBIGUITY]` for human clarification on ambiguity. Cap review loops at **2 rounds** (`round1_full` -> Patch -> `round2_delta` via `REVIEW_BASELINE.json`), passing at `0` blockers / `0` majors (`blocking_count == 0`; `minor` findings never loop) and triggering HARD STOP escalation via `[GAP | AMBIGUITY]` on any Round-2 blocker/major.
<!-- HARNESS:END -->
