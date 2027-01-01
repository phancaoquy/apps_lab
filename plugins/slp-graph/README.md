# SLP Graph Multi-Agent Plugin (`slp-graph`)

Antigravity-native replacement for Paseo SLP (`duongvm57/slp`), grounded in Andrew Ng's *Graph Engineering for Multi-Agentic Systems* playbook.

## Why This Exists

- **Multi-account resilient:** All coordination state lives in a local SQLite database (`${PLUGIN_DATA}/slp-graph.db`) under your OS profile using Node 26 built-in `node:sqlite`. Switching Antigravity accounts never breaks active assignments or loses history.
- **Native multi-agent execution:** Uses Antigravity's built-in `invoke_subagent` (isolated `branch`/`share` worktrees for parallel writers) and `run_workflow` (`parallel`, `pipeline`, `with_budget`) instead of an external Paseo daemon.
- **Graph-grounded memory:** 5 node types (`Entity`, `Claim`, `Source`, `Artifact`, `Run`) and 5 typed edges (`mentions`, `supports`, `contradicts`, `derived_from`, `supersedes`) with additive versioning and contradiction highlighting.
- **Interactive Desk UI:** Self-contained MCP App (`ui://slp-graph/desk.html`) accessible inline, in the Side Pane (`+` -> **SLP Graph Desk**), or from the Sidebar (**SLP Graph Desk**).
- **Swarm Integration:** Optional bridge (`slp_swarm_sync` + app-only `slp_ui_sync_swarm`) exports DAG plans to `plan.json` and idempotently imports `[done]` milestones (`Artifact`) and `Screenshot:` evidence (`Source`) as claim-only graph nodes when running `/swarm` with `/slp`.

## Components

| Component | Count | Purpose |
| --- | --- | --- |
| MCP server (`slp-graph_desk`) | 19 tools (15 model + 4 app-only) + 1 UI resource | SQLite persistence, DAG scope locks, Knowledge Graph, handoff/resume, `slp_swarm_sync` / `slp_ui_sync_swarm` |
| Role agents (`agents/*.md`) | 6 roles | `slp-supervisor`, `slp-lead`, `slp-engineer`, `slp-architect`, `slp-reviewer`, `slp-scout` |
| Skills (`skills/*/SKILL.md`) | 3 skills | `/slp`, `/slp-resume`, `/slp-graph` |
| Rules (`rules/AGENTS.md`) | 1 file | 5 non-negotiable SLP Graph invariants |

## Quick Usage

1. Start an assignment: `/slp <objective>`
2. Inspect live state: Open **SLP Graph Desk** from the side pane `+` menu or left sidebar.
3. Resume after switching accounts or starting a new chat: `/slp-resume` (or click **Resume in Current Chat** inside the Desk UI).

## Local Development

```powershell
npm run build:ui   # Rebuild ui/dist/desk.html via esbuild
npm test           # Run SQLite, graph, SLP invariant, and stdio MCP E2E tests
```
