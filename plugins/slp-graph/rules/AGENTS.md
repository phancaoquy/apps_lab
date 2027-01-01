# SLP Graph Multi-Agent Invariants

When working inside an active `slp-graph` assignment (via `/slp`, `/slp-resume`, or `slp-graph_desk` MCP tools):

1. **One writer per moving scope:** Never dispatch two active writer tasks with overlapping `write_scope` globs.
2. **Peers never spawn:** Only Supervisor/Lead/Coordinator route and spawn workers using deterministic parallel stream routing: `1` stream uses a direct loop; `2` streams or a repo cap `<= 2` (such as `max_parallel_agents: 2` in `config.yaml`) uses `invoke_subagent` / `run_workflow`; `>= 3` disjoint long-running streams with no lower cap (or explicit `/swarm`) uses `swarm` + `slp_swarm_sync`. Peer subagents execute one bounded task, return `slp_handback_submit` evidence, and never spawn subagents or swarms.
3. **Separate claims from proof:** Both Peer handbacks and Swarm board posts remain `CLAIM ONLY`. Record real command output via `slp_observation_record` before calling `slp_task_settle(decision="ACCEPT")`.
4. **Additive provenance:** Revise Knowledge Graph nodes by reusing `canonical_key` so `supersedes` preserves history; never erase contradictions without evidence.
5. **Account-independent continuity:** Never depend on live access to old conversations across accounts. Use `slp_handoff_resume(action="resume")` to recover full state from local SQLite.
