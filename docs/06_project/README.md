# Project State & Ledgers (`docs/06_project/`)

Machine-managed state, task ledger, approval history, and human-readable status views.

## Index

| File | Role | Mutability |
| --- | --- | --- |
| [`features.json`](features.json) | Tracked feature registry | State Engine |
| [`tasks.json`](tasks.json) | Implementation task ledger (`T-000`..`T-027`, `33/33` done) | State Engine |
| [`approvals.jsonl`](approvals.jsonl) | Hash-chained human HITL approval ledger | Human-only (`odoo-harness approve`) |
| [`timeline.jsonl`](timeline.jsonl) | Hash-chained project event timeline | State Engine |
| [`CURRENT_STATUS.md`](CURRENT_STATUS.md) | Auto-generated status summary (`render-status`) | Auto-generated |
| [`ROADMAP.md`](ROADMAP.md) | Project roadmap | Consumer workspace |
| [`ADVERSARIAL_REVIEW_CHANGELOG.md`](ADVERSARIAL_REVIEW_CHANGELOG.md) | Adversarial review findings & resolution log | Consumer workspace |
| [`STAGE3_OPEN.md`](STAGE3_OPEN.md) | Stage 3 multi-agent completeness & open items | Consumer workspace |
| [`AGENTIC_SYSTEM_COMPLETENESS.md`](AGENTIC_SYSTEM_COMPLETENESS.md) | Agentic system completeness ledger & gates | Consumer workspace |
