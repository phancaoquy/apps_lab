# Project State & Ledgers (`docs/06_project/`)

Machine-managed state, task ledger, approval history, and human-readable status views.

## Index

| File | Role | Mutability |
| --- | --- | --- |
| [`features.json`](features.json) | Tracked feature registry | State Engine |
| [`tasks.json`](tasks.json) | Task ledger (`T-000..T-027`, `33/33` done) | State Engine |
| [`approvals.jsonl`](approvals.jsonl) | Hash-chained HITL approval ledger | Human-only (`odoo-harness approve`) |
| [`timeline.jsonl`](timeline.jsonl) | Hash-chained event timeline | State Engine |
| [`CURRENT_STATUS.md`](CURRENT_STATUS.md) | Status summary (`render-status`) | Auto-generated |
| [`ROADMAP.md`](ROADMAP.md) | Project roadmap | Auto-generated |
| [`ADVERSARIAL_REVIEW_CHANGELOG.md`](ADVERSARIAL_REVIEW_CHANGELOG.md) | Adversarial review resolution log | Consumer workspace |
| [`STAGE3_OPEN.md`](STAGE3_OPEN.md) | Stage 3 completeness & open items | Consumer workspace |
| [`AGENTIC_SYSTEM_COMPLETENESS.md`](AGENTIC_SYSTEM_COMPLETENESS.md) | System completeness ledger & gates | Consumer workspace |
