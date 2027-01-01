---
name: slp-graph
description: Curate and query the durable SLP Knowledge Graph (Entity, Claim, Source, Artifact, Run nodes and typed provenance edges) so multi-agent teams share bounded subgraphs instead of bloated transcripts. Use for /slp-graph, recording verified facts, flagging contradictions, or pulling compact context before dispatching Peers.
---

# SLP Knowledge Graph Guide

Replace transcript replay with a durable, queryable provenance graph inside `slp-graph_desk`.

## Node Types (5)

| Type | Use For | Canonical Key Pattern |
| --- | --- | --- |
| `Entity` | Module, service, model, config key, external API | `entity:<kind>:<name>` |
| `Claim` | Factual statement, assumption, or design assertion | `claim:<topic>:<slug>` |
| `Source` | File line range, test output, doc URL, observation | `obs:...` or `source:<slug>` |
| `Artifact` | Operative brief, handback, spec, plan, patch ref | `brief:operative`, `handback:<task>` |
| `Run` | Dispatch attempt or workflow execution record | `run:<task>:a<attempt>` |

## Edge Types (5)

- `mentions`: Artifact/Claim references an Entity.
- `supports`: Source/Observation/Claim backs another Claim.
- `contradicts`: Active finding conflicts with an existing Claim (surfaced automatically in queries and UI).
- `derived_from`: Node originates from a Source or prior Artifact.
- `supersedes`: Automatically added when upserting an existing active `(node_type, canonical_key)` — history is preserved, never overwritten.

## Operating Habits

1. **Query before dispatching:** Call `slp_graph_query(assignment_id, search=..., limit=25)` to pass only the relevant subgraph to each Peer.
2. **Preserve provenance:** Always attach `source_node_id` or `derived_from` edges when adding `Claim` nodes; set `confidence` honestly (`< 1.0` for inferences).
3. **Update additively:** Reuse the same `canonical_key` to revise a node — `slp_graph_upsert` marks the old version `active=false` and links a `supersedes` edge.
4. **Resolve contradictions explicitly:** When `contradictions` is non-empty, inspect both sides, verify with a real source/check, and supersede the outdated Claim.
