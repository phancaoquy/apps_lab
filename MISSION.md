# Mission: Agentic Harness Architecture (Fundamentals & `apps_lab`)

Master Agentic Harness fundamentals and `apps_lab` architecture so you can read diagrams, review extensions (`AADR-08`), and govern S1+S2 to S3 multi-agent workflows deterministically.

## Success Criteria

- **Core model:** Explain $\text{Agent} = \text{Model} + \text{Harness}$, **Guides** (Soft Rules) vs **Sensors** (Hard Rules), and how `apps_lab` prevents *shift-change* and *reward-hacking* failures.
- **Diagram fluency:** Cross-reference all `5` core diagrams in `docs/05_workflows/agentic_arch/` (`01..05`) with `RO` / `IMMUTABLE` / `Scope Lock` permissions.
- **Lifecycle tracing:** Trace one task across `AADR-01` to `AADR-08` (HITL gates, `15` JSON contracts, Thin FSM, Circuit Breaker, Dual Baseline).
- **Scope filtering:** Evaluate new rules or adapters through the *Openness & Scope-Guard* filter without fragmenting the architecture.

## Constraints

- **Workspace location:** Keep `/teach` files at the `apps_lab` root (`MISSION.md`, `RESOURCES.md`, `NOTES.md`, `assets/`, `reference/`, `lessons/`, `learning-records/`).
- **Language:** Write English-native prose and preserve canonical repo paths and symbol names.
- **Lesson format:** Limit each lesson to `1` core concept plus immediate retrieval practice.

## Out of Scope

- **Odoo module internals:** ORM models, QWeb templates, and OWL widget internals.
- **LLM training internals:** Pre-training, fine-tuning, and RLHF weights.
