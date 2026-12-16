# Tier 1 (`owl_scss`) Design Tokens & Frontend Extraction

Applies only when `ac_contract.ui_tier == "owl_scss"` (custom OWL components/widgets, Portal/Website themes, or custom `.scss`/`.css` assets). Always compose with [`odoo-ui-design`](../SKILL.md).

## 1. Ground Truth Sources (`01_base/` via `ICodeSearch`)

Before writing custom `.scss` or OWL templates, inspect active edition tokens and component exports via `uv run odoo-harness search` (e.g., `primary_variables`, `web_enterprise`, `translation`, `rpc`) or `docs/02_specs/<module>/design_tokens.json`:
- **SCSS tokens:** `primary_variables.scss`, `secondary_variables.scss`, `ui.scss` (plus `web_enterprise` overrides when `odoo.edition: enterprise`).
- **View layouts & OWL 2.8 patterns:** `views/{form,list,kanban,pivot,graph,calendar}/`, `@odoo/owl` (`Component`, `useState`, `useRef`), `@web/core/utils/hooks` (`useService` for `orm`, `action`, `dialog`, `notification`), `@web/core/network/rpc` (`rpc`), `@web/core/user` (`user`), `@web/core/l10n/translation` (`_t` returning lazy `TranslatedString`), and `@web/core/registry` (`view_widgets`, `actions`, `fields`).
- **Optional OpenDesign input:** When Portal/Website/custom OWL screens originate from an OpenDesign spec (`DESIGN.md` / JSON), compile non-conflicting tokens alongside `01_base/` tokens into `docs/02_specs/<module>/design_tokens.json`.

## 2. Token & Styling Discipline

- Reuse Odoo Bootstrap/SCSS variables (`$o-brand-primary`, `$o-gray-*`, spacing utilities) or compiled tokens from `design_tokens.json` instead of hardcoding raw hex colors or arbitrary pixel margins.
- Register frontend/backend bundles explicitly in `__manifest__.py` (`assets`), keeping `web.assets_unit_tests` (never `web.assets_qunit` on Odoo 19.0+).
- Keep OWL components under `static/src/components/` (`1` component per file, `static template`, `static props`, never mutate `this.props`) and isolate pure helpers in `static/src/domain/` (`0` `@odoo/owl`/DOM/`fetch` imports).

## 3. Quantitative Verification Targets (`AADR-05`)

- **Accessibility**: `0` Serious/Critical WCAG 2.2 AA/AAA violations (`axe-core`).
- **Visual stability & responsiveness**: `CLS <= 0.1`, `p95_scroll_frame_ms <= 16.6`, `INP <= 200ms`, zero horizontal overflow.
- **Token fidelity & runtime**: Computed CSS matches `design_tokens.json`, `0` console/RPC errors, and accompanying XML views still pass `XML-LAYOUT-001..010` (excluding `010`'s `xml_only` ban on `.scss`/`.js`).
