# Paseo + SLP Workspace Protocol (Odoo Multi-Agent Rules)

1. **Topography (`Human -> SLP Lead -> Peers`)**: Skip the extra SLP Supervisor tier unless > 3 Leads run concurrently; keep direct Lead-to-Peer routing.
2. **One Writer per Scope (Addon Partitioning)**: Never assign two Peers to edit the same addon directory if either touches shared module files (`__manifest__.py`, `__init__.py`, `security/ir.model.access.csv`). Partition work strictly via `uv run odoo-harness task split <module>`:
   - `slice:domain` -> `domain/**`, `tests/test_*domain*`
   - `slice:models_security` -> `__manifest__.py`, `__init__.py`, `models/**`, `security/**`
   - `slice:views_actions` -> `views/**`, `data/**`, `report/**`
   - `slice:owl` -> `static/src/**`, `static/tests/**`
   - `slice:integration` -> `tests/**`
3. **Hard Handback Edge**: A Peer handback MUST include `uv run odoo-harness verify <module> --scoped --fail-fast --format goal` with `status == "PASS"` (`remaining_goals == 0`). Agent self-claims without a passing kernel check run are rejected.
4. **Automatic Review Invalidation**: Any code or diff change inside an addon invalidates prior Peer reviews for that scope and triggers `uv run odoo-harness impact --json` to recompute required gates.
5. **Debug Lock (`bugfix` / `CR`)**: Inside a Kernel-opened `AADR04_DEBUG_GATE`, bugfix Peers MUST write failing `RED` repro test(s) and run `uv run odoo-harness debug repro` to seal `READY_TO_FIX` before modifying production files under `02_modules/`. `debug start|propose|verify` are Kernel/Human-only.
6. **Model Delegation Priority**: Prefer Antigravity (`agy`) Gemini models for Orchestrator/planning/review roles. Delegate heavy code and test execution in strict order: `1) codex/gpt-6-sol` > `2) agy Claude & GPT models` > `3) Gemini models` (fallback only when higher tiers are unavailable or quota-exhausted).
