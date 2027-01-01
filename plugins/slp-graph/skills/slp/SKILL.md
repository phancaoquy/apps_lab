---
name: slp
description: Orchestrate Supervisor-Lead-Peer multi-agent assignments backed by the account-independent SQLite Knowledge Graph and native Antigravity subagents. Use for /slp, coordinating parallel engineers/reviewers, managing scoped DAG tasks, or replacing Paseo SLP workflows.
---

# SLP Graph Multi-Agent Orchestration

Coordinate durable multi-agent work using the `slp-graph_desk` MCP server (local SQLite under `${PLUGIN_DATA}/slp-graph.db`, surviving account switches and new conversations) plus native Antigravity `invoke_subagent` and `run_workflow`.

## 1. Choose the Simplest Pattern First (Andrew Ng Playbook)

| Situation | Pattern | What to Run |
| --- | --- | --- |
| Small, single-file, clear contract | **Loop** | Handle directly in one session + verify with real command. |
| Fixed sequence of steps with gates | **Chain** | Create sequential DAG tasks (`depends_on`) and run one Peer per step. |
| Multiple specialized perspectives | **Network** | Spawn `slp-architect`, `slp-engineer`, `slp-reviewer`, `slp-scout` via `invoke_subagent` or `run_workflow`. |
| Multi-session or multi-account state | **Graph** | Persist `Entity`/`Claim`/`Source`/`Artifact`/`Run` nodes and resume via `/slp-resume`. |

## 2. Deterministic Execution Routing

Route every assignment by disjoint parallel stream count and workspace cap:

| Parallel Streams | Execution Mode | When to Use |
| --- | --- | --- |
| `1 stream` | `Direct Loop` | Single scope, linear task |
| `2 streams` | `invoke_subagent / run_workflow` | Default multi-agent or repo cap `<= 2` |
| `>= 3 streams` | `Auto swarm + slp_swarm_sync` | `>= 3` disjoint long-running streams, no cap |

- **Respect repo caps:** If a workspace sets a lower cap (such as `max_parallel_agents: 2` in `config.yaml`), stay on `invoke_subagent` / `run_workflow` unless the human explicitly types `/swarm`.
- **Single-writer guarantee:** Never route overlapping `write_scope` globs into parallel streams regardless of mode.
- **Explicit override:** Human `/swarm` enables Section 4 even below `3` streams.

## 3. Lead Workflow

1. **Register assignment:** Call `slp_assignment_create` with `workspace_path`, `title`, `objective`, `pattern`, `constraints`, `acceptance_criteria`, and `unknowns`. Pass optional `require_final_review: true` to opt into the Human Final Review checklist tab (defaults to `false`; auto-enabled by `slp_media_register`, `manual_checks`, or `odoo-harness review-ui`).
2. **Open Desk UI (optional):** Call `slp_open_desk` so the Human can track live tasks, scopes, and graph provenance in the side pane.
3. **Create scoped DAG tasks:** Call `slp_task_create` for each bounded outcome.
   - Enforce `one_writer_per_scope`: disjoint `write_scope` globs per active writer task (`SCOPE_CONFLICT` rejects overlaps).
   - Use `depends_on` so downstream tasks start `pending` and promote to `ready` only when prerequisites are `accepted`.
4. **Dispatch & spawn Peers:**
   - Call `slp_task_dispatch(task_id)` to mark `in_progress`, bump attempts (circuit breaker at `max_attempts`), record a `Run` node, and receive a bounded dispatch packet.
   - For `2` streams (or repo cap `<= 2`), spawn the matching role subagent via `invoke_subagent` (`TypeName`: `slp-engineer` | `slp-architect` | `slp-reviewer` | `slp-scout`; `Workspace`: `"branch"` or `"share"` for parallel writers, `"inherit"` for read-only roles; `Model`: `"flash"` for scouts/simple checks, `"pro"` or `"inherit"` for complex design/review), or use `run_workflow` with `parallel(...)` and `with_budget(...)`.
   - For `>= 3` disjoint ready tasks with no lower repo cap (or explicit `/swarm`), follow Section 4.
5. **Verify independently before accepting:**
   - Peer subagents stay tool-minimal (no MCP write access) and return a fenced JSON handback block; the Lead ingests it into `slp-graph_desk` via `slp_handback_submit`, `slp_graph_upsert`, and `slp_review_manage` (claims only, never acceptance).
   - Run actual checks/tests and record them via `slp_observation_record(command, exit_code, output_excerpt, git_head)`.
   - For material risk, request an independent pinned review via `slp_review_manage(action="request", mandate_question=..., candidate_ref=...)` and spawn `slp-reviewer`.
6. **Settle & hand back to Human:**
   - Call `slp_task_settle(task_id, decision="ACCEPT"|"CHANGES_REQUESTED"|"BLOCKED")` to advance the DAG.
   - Present accepted scope, measured checks, open risks, and unresolved unknowns to the Human. Final project acceptance belongs to the Human (or the Desk UI **Accept** button).

## 4. Swarm Execution Mode (Auto-Routed or `/swarm`)

Run this **Auto-swarm sequence** when `>= 3` disjoint ready tasks exist (with no lower repo cap) or when the human explicitly invokes `/swarm`:

1. Create assignment + disjoint DAG (`slp_assignment_create` + `slp_task_create`).
2. When `>= 3` disjoint ready tasks exist (and no lower repo cap) or `/swarm` is explicitly invoked, run `slp_swarm_sync(action="export_plan", assignment_id, conversation_id, write=true)` to seed `plan.json` and link the `swarm:<conversation_id>` `Run` node.
3. Call `swarm(action="title", title=...)`, then `swarm(action="add", name=..., brief=..., workspace="share"|"branch")` per disjoint writer scope (use `workspace="inherit"` for read-only verifiers or non-git workspaces while preserving disjoint `write_scope`), and add `monitor` when streams are long-running.
4. Call `slp_swarm_sync(action="import_board", assignment_id, conversation_id)` to ingest `[done]` milestones (`Artifact`) and `Screenshot:` evidence (`Source`) idempotently.
5. **Proof gate unchanged:** every Swarm post remains `CLAIM ONLY`; verify with real commands via `slp_observation_record` before calling `slp_task_settle(decision="ACCEPT")`.

## 5. Rules to Enforce

- Never let two active writers overlap on the same `write_scope`.
- Never treat Peer claims, Swarm board posts, `idle` status, or green self-reports as proof without a measured `slp_observation_record`.
- On any brief change, call `slp_brief_update` with `expected_revision` so stale reviews automatically invalidate.
- On account switch or conversation reset, run `/slp-resume` in the new chat.
