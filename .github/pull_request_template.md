## Summary

State the linked spec, target module, and observable behavior change in 1-2 sentences.

- **Spec / Issue:** `docs/02_specs/<module>.md` / `#`
- **Module(s):** `02_modules/<tier>/<module>`

## Deterministic Verification Evidence

- [ ] `uv run odoo-harness check-spec <module>` passed (when spec exists).
- [ ] `uv run odoo-harness check-state` passed (`features.json`, `tasks.json`, `timeline.jsonl`, `docs/03_adr/`).
- [ ] Stage 1 `uv run odoo-harness verify <module>` passed; `.harness/evidence/latest-<module>.md` summarized.
- [ ] Stage 2 Docker runtime (`ci-stage2-runtime.yml` / deploy server: `-i`, `--test-enable`, `-u`) passed for runtime deploys.

## Cold Two-Axis Review (`code-review` + `odoo-code-review`)

- **Standards Axis:** Check architecture, least-privilege ACLs/rules, multi-company isolation, batch ORM, N+1, and test depth.
- **Spec Axis:** Confirm every `AC-XX` criterion is implemented and verified with zero scope creep.

## Ratchet Check

- [ ] Repeatable Stage 2 or review defect ratcheted into `harness/checks/odoo19_structural.py` + `tests_harness/` (or N/A: none found).
