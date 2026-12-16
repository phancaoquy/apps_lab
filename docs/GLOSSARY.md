# Domain Glossary

Shared vocabulary for greenfield Odoo Community / Enterprise modules under `02_modules/`.

| Term | Canonical Meaning | Odoo / Repo Mapping |
|---|---|---|
| **Apps Tier** | Reusable domain product addons with no project-specific glue | `02_modules/apps/<module>` |
| **Custom Tier** | Project-specific overrides, bridges, and business workflows | `02_modules/custom/<module>` |
| **Feature** | A tracked module unit with spec, `AC-XX` criteria, and Stage 1/2 verification flags | `docs/06_project/features.json` |
| **Vertical Slice Task** | A dependency-ordered implementation slice (`T-NNN`) tied to a feature/AC | `docs/06_project/tasks.json` |
| **Evidence Bundle** | Machine-generated verification output proving Stage 1 / Stage 2 pass | `.harness/evidence/latest-<module>.md` |
