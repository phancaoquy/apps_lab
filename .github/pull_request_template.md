## Summary

- Spec / Issue: `docs/02_specs/<module>.md` / `#`
- Module(s): `02_modules/<tier>/<module>`

## Deterministic Verification Evidence

- [ ] `uv run odoo-harness check-spec <module>` passes (if `docs/02_specs/<module>.md` exists)
- [ ] `uv run odoo-harness check-state` passes (`docs/06_project/features.json`, `tasks.json`, `timeline.jsonl`, `docs/03_adr/`)
- [ ] Stage 1 static gates pass locally (`uv run odoo-harness verify <module>`) and `.harness/evidence/latest-<module>.md` is attached/summarized
- [ ] Stage 2 Docker runtime (`ci-stage2-runtime.yml` / deploy server: clean `-i` + `--test-enable` + `-u` upgrade) passes when targeting runtime deploy

## Cold Two-Axis Review (`code-review` + `odoo-code-review`)

- **Standards Axis**: (architecture, least-privilege ACLs/rules, multi-company, batch ORM, N+1, test depth)
- **Spec Axis**: (all `AC-XX` criteria implemented & verified; no scope creep)

## Ratchet Check

- [ ] Any repeatable defect found during Stage 2 or Cold Review was ratcheted into `harness/checks/odoo19_structural.py` + `tests_harness/` (or N/A — none discovered)
