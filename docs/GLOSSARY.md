# Domain Glossary

Shared vocabulary for greenfield Odoo Community / Enterprise modules under `02_modules/`.

| Term | Canonical Meaning | Repo Mapping |
| --- | --- | --- |
| **Apps Tier** | Reusable domain product addons with no project glue | `02_modules/apps/<module>` |
| **Custom Tier** | Project-specific overrides, bridges, and workflows | `02_modules/custom/<module>` |
| **Feature** | Tracked module unit with spec, `AC-XX`, and Stage 1/2 flags | `docs/06_project/features.json` |
| **Vertical Slice Task** | Dependency-ordered task (`T-NNN`) tied to a feature/AC | `docs/06_project/tasks.json` |
| **Evidence Bundle** | Generated verification output proving Stage 1 / Stage 2 | `.harness/evidence/latest-<module>.md` |
