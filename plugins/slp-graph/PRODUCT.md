# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Solo developer running multi-agent Antigravity sessions across multiple repositories and accounts.

## Product Purpose

Provide an Antigravity-native Supervisor-Lead-Peer (SLP) orchestration plugin and interactive Desk UI (`SLP Graph Desk`) so the user can verify measured proof against unverified agent claims (observations, reviews, handbacks, and Swarm posts) before accepting work, while keeping assignment state durable across chats and account switches.

Success means quickly distinguishing verified command results from unverified claims, auditing task scope locks and contradictions, and resuming interrupted runs without losing state.

## Positioning

Separates unverified `CLAIM ONLY` agent reports from measured `VERIFIED PASS` / `VERIFIED FAIL` observations in an account-independent local SQLite Knowledge Graph (`node:sqlite`), paired with deterministic execution routing (`1` stream direct loop, `2` streams or repo cap `<= 2` subagents, `>= 3` disjoint streams auto-swarm) and a strictly non-executing governance Desk UI.

## Operating Context

- Runs inside Google Antigravity as the `slp-graph` plugin with MCP server `slp-graph_desk` (`19` tools: `15` model + `4` app-only, plus `ui://slp-graph/desk.html`).
- Accessible inline, in the Side Pane, from the Sidebar, or via an optional localhost `127.0.0.1` web desk (`npm run web`).
- Ships `6` role agents (`agents/*.md`), `3` skills (`/slp`, `/slp-resume`, `/slp-graph`), and `rules/AGENTS.md`.
- Persists coordination state in local SQLite (`${PLUGIN_DATA}/slp-graph.db`) and reads linked native Swarm state (`.system_generated/swarm/`) for read-only projection and idempotent `import_board` sync.

## Capabilities and Constraints

- **Self-contained MCP App:** Single-file `ui/dist/desk.html` (`< 512 KB`, built via `npm run build:ui` with `esbuild`).
- **Strict CSP & storage rules:** SHA-256 script/style hashes, zero inline `style=` attributes, zero Web Storage (`localStorage`, `sessionStorage`, `indexedDB`), zero external network URLs or `@import`.
- **Non-executing web server (`server/web.mjs`):** Zero spawn, kill, exec, or child-process endpoints; mirrors Swarm board data read-only plus idempotent graph import.
- **Multi-agent invariants:** `one_writer_per_scope`, Peers never spawn, additive Knowledge Graph versioning (`canonical_key` + `supersedes`), and cross-account continuity via SQLite.
- **Undecided / out of scope:** Multi-user team permissions, remote cloud sync, external telemetry, and formal accessibility compliance targets.

## Brand Commitments

- **Name:** SLP Graph Multi-Agent (`slp-graph`); Desk UI title: **SLP Graph Desk**.
- **Logo asset:** `assets/logo.svg`.
- **Binding UI reference:** Flat, simplified Linear-inspired interface matching existing SLP Desk views; do not clone native Swarm UI or execution controls 1:1.
- **Canonical terminology:** `Deck` / `Assignment`, `Task DAG`, `Live Board`, `Knowledge Graph`, `Reviews & Checks`, `CLAIM ONLY`, `VERIFIED PASS`, `VERIFIED FAIL`, `write_scope`.

## Evidence on Hand

- `README.md` — plugin overview, architecture, and local dev commands.
- `plugin.json` — plugin metadata and suggested prompts.
- `assets/logo.svg` — plugin logo mark.
- `skills/slp/SKILL.md` and `rules/AGENTS.md` — orchestration workflow, deterministic routing, and invariants.
- `server/test.mjs` — `16` automated Node tests covering SQLite, graph, SLP invariants, Swarm sync, and web server security.
- `ui/dist/desk.html` — built Desk UI (`392.5 KB`).
- **Absences (do not fabricate):** No customer testimonials, case studies, external benchmarks, or pricing claims.

## Product Principles

1. **Proof over claims:** Always separate measured command observations (`VERIFIED PASS` / `VERIFIED FAIL`) from unverified agent self-reports (`CLAIM ONLY`).
2. **Governance, not execution duplication:** Keep SLP Desk a read-only/non-executing verification and continuity ledger instead of duplicating native Swarm execution controls.
3. **Account-independent durability:** Every assignment, task DAG, review, and graph edge must survive conversation resets and account switches in local SQLite.
4. **Restraint and scanability:** Keep surfaces flat, quiet, and scannable with progressive disclosure rather than card grids or decorative clutter.
5. **Single-writer safety:** Enforce disjoint `write_scope` boundaries and respect workspace concurrency caps deterministically.
