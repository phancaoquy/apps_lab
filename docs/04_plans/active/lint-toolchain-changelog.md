# Lint Toolchain Changelog & Inner-Loop Architecture

- **Updated:** 2026-12-08
- **Packages Updated (`pyproject.toml` / `uv.lock`):**
  - `oca-odoo-pre-commit-hooks`: `git@v0.1.7` -> **`0.2.30`** (PyPI wheel)
  - `odoo-linter` (`odl`): **`0.1.0a21`** (Rust-native binary added as fast inner-loop)

---

## 1. `OCA/odoo-pre-commit-hooks` Changelog (`v0.1.7` -> `v0.2.30`, 98 commits)

### Key New Checks & Odoo 17–19 Coverage
- **XML Views, Headers & Ordering:**
  - `xml-header-missing`, `xml-header-wrong`: enforces `<?xml version="1.0" encoding="UTF-8" ?>` (aligned in [`harness/scaffold.py`](../../../harness/scaffold.py)).
  - `xml-deprecated-res-groups-category-id` (`#200`): Odoo 19.0+ `res.groups` `category_id` deprecation with autofix.
  - `xml-invisible-in-list-view` (`#203`): Odoo 17+ `invisible` attribute rules in `<list>` views with autofix.
  - `xml-deprecated-qweb-directive-15` (`#174`): flags legacy `t-esc` / `t-raw` (use `t-out`).
  - `xml-id-position-first`, `xml-tag-position` (`#190`): deterministic XML attribute placement (`id`, `t-if`/`t-else`, `class`).
  - `xml-field-bool-without-eval`, `xml-field-numeric-without-eval` (`#147`): enforces `eval="..."` on boolean/numeric XML field values.
  - `xml-img-without-size` (`#204`): flags `<img>` tags missing explicit dimensions.
- **Manifest, Python, Translation & SCSS:**
  - `manifest-superfluous-key` (`#141`, `#144`), `prefer-readme-rst`, `prefer-env-translation`, `unused-logger` (`#153`), `field-string-redundant` (`#172`, skipping related fields), `use-header-comments` (`#157`).
  - SCSS rules (`#205`): `scss-font-legacy-format`, `scss-font-display-missing`, `scss-css-import`.
- **Runtime Alignment (`harness/runner.py`):**
  - `run_static_gates` passes `FIXIT_ODOO_VERSION` resolved via `get_effective_odoo_version(root)` (`19.0`) when invoking `oca-checks-odoo-module` (`#154`), plus fixit nested-parallelism speedup (`~5x` faster).

---

## 2. Role Split: Authoritative OCA Gates vs. `odl` Fast Inner-Loop

| Layer | Where It Runs | Tooling | Role |
|---|---|---|---|
| **Fast Inner-Loop** | `PostToolUse` (`harness/hooks/post_edit_lint.py`) | `ruff` + `eslint` + `odoo19_structural` + **`odl check --version <ver> -q`** | Sub-second single-file feedback while editing under `02_modules/` (fail-open if `odl` binary is absent) |
| **Authoritative Stage 1 / CI Gate** | `odoo-harness lint` / `verify` / `pre-commit` / `ci-stage1.yml` | **`pylint-odoo` (`.pylintrc-mandatory`)** + **`oca-odoo-pre-commit-hooks 0.2.30`** + `ruff` + `prettier` + `eslint` + `odoo19_structural` | Official OCA Source of Truth that blocks commits/PRs |

`[tool.odoo-lint]` in [`pyproject.toml`](../../../pyproject.toml) pins `target-version = "19.0"` and ignores `C8101` (OCA-only author) and `C8116` (explicit `"application": False` in scaffold templates) so `odl` inner-loop feedback aligns with `.pylintrc-mandatory`.
