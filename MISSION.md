# Mission: Agentic Harness Architecture — Fundamentals & `apps_lab`

## Why
Master both the theoretical fundamentals of Agentic Harnesses and the concrete architecture of `apps_lab` so you can read architectural diagrams fluently, design and review extension branches (such as `AADR-08`), and govern multi-agent systems (scaling from S1+S2 to S3) with deterministic boundaries rather than guesswork.

## Success looks like
- Clearly explain $\text{Agent} = \text{Model} + \text{Harness}$, the split between **Guides** (Soft Rules) and **Sensors** (Hard Rules), and how `apps_lab` eliminates *shift-change* and *reward-hacking* failures.
- Read and cross-reference all 5 diagrams in `docs/05_workflows/agentic_arch/` (`01`..`05`) alongside the `RO` / `IMMUTABLE` / `Scope Lock` permission matrix.
- Trace a task's end-to-end lifecycle across `AADR-01` → `AADR-08` (HITL gates, 15 JSON contracts, Thin FSM, Circuit Breaker, and Dual Baseline).
- Evaluate or propose a new harness rule or adapter through the *Openness & Scope-Guard* filter without fragmenting the architecture.

## Constraints
- Keep the `/teach` learning workspace directly in the `apps_lab` repo root (`MISSION.md`, `RESOURCES.md`, `NOTES.md`, `assets/`, `reference/`, `lessons/`, `learning-records/`).
- Language: English-native prose, preserving canonical repo paths and symbol names.
- Keep lessons concise and practical: one core concept per lesson paired with immediate retrieval practice.

## Out of scope
- Detailed Odoo business-module implementation specifics (ORM models, QWeb templates, OWL widget internals).
- LLM model training fundamentals (pre-training, fine-tuning, RLHF weights).
