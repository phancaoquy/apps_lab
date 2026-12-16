---
name: odoo-ui-design
description: Enforce Odoo 3-tier UI architecture (xml_only, owl_scss, none), deterministic XML layout rules (XML-LAYOUT-001..010), and version-aware OWL 2.x/SCSS conventions whenever creating or editing .xml views, .scss/.css styles, or static/src frontend files under 02_modules/.
metadata:
  owner_layer: odoo-stack
  portability: generic+agy
  language: en
---

# Odoo UI Design (3-Tier `ui_tier`, XML Layout & OWL Frontend)

Load this skill before writing or editing any `.xml` view/template, `.scss`/`.css`, or `static/src/**/*.js` file under `02_modules/`.

## Step 1: Resolve `ui_tier` and Series

1. Run `uv run odoo-harness detect-version` to confirm active Odoo & OWL versions (on `19.0`: `<list>`, `<chatter/>`, `<t t-name="card">`, inline `invisible`/`readonly`/`required`, OWL `2.8.x` — never use OWL 3 `signal()`/`plugin()` APIs).
2. Inspect `docs/02_specs/<module>/ac_contract.json` and enforce `ui_tier`:
   - **`none`**: Stop. Backend/data tasks emit zero `.xml` views, `.scss`/`.css`, or `static/src/` UI files.
   - **`xml_only`**: Load [`references/xml-layout-rules.md`](references/xml-layout-rules.md). Ensure `docs/02_specs/<module>/xml_layout_spec.json` is locked when `AADR-02` is active. Emit standard Odoo XML views only (`0` `.scss`/`.css`, `0` inline `style="..."`, `0` OWL `.js`, `0` custom `js_class`).
   - **`owl_scss`**: Load [`references/owl-scss-tokens.md`](references/owl-scss-tokens.md) and `references/xml-layout-rules.md`. Ensure `docs/02_specs/<module>/design_tokens.json` exists before editing `.scss`/`.js`.
3. Ground every field widget, XPath anchor, icon, and JS module path via `uv run odoo-harness search "<symbol>" --scope base --json` (`READ-AST-001` — never raw-read `01_base/` as a Worker).

## Step 2: Canonical XML Layout (`XML-LAYOUT-001..010`)

- **`<form>` (`001`-`005`):** `[<header>] -> <sheet> -> [<chatter/>]`. Put action buttons first and at most one `<field widget="statusbar"/>` last in `<header>`. Inside `<sheet>`: `[oe_button_box] -> [web_ribbon] -> [oe_title] -> <group> -> <notebook>`.
- **2-Column `<group>` Grid (`004`):** Top `<group>` contains at most two inner `<group>`s (left: primary entity/classification; right: dates/owner/ref/currency), omit `col > 2`, never mix `<group>` and `<field>` as siblings, 1 field per row (except value+unit pairs in `<div class="o_row">`), `<= 6` visible fields per inner column.
- **`<notebook>` & `<page>` (`005`):** Every `One2many` table gets its own `<page>` (first tab). Move long `Text`/`Html` fields or secondary config sections into named `<page name="..." string="...">` tabs when a form has `> 8` visible fields or `>= 2` semantic sections, wrapping multi-field tabs in a 2-column `<group>`.
- **`<list>` (`006`):** `sequence` (`widget="handle"`) first if present -> `column_invisible="True"` technical fields -> identifier -> relations/dates -> totals -> `state` (`widget="badge"`) last; `<= 7` default visible columns (use `optional="show"`/`"hide"` beyond 7); exclude `Text`/`Html`/`One2many`.
- **`<kanban>` (`007`):** Use `<t t-name="card">` (never `kanban-box`), declare dependency `<field>` tags above `<templates>`, keep 3 zones (header title+KPI, body `<= 3` fields, `<footer>` date/activity+`state`/avatar) and `<= 5` visible fields.
- **`<search>` (`008`) & Naming (`009`):** Order `<field>` -> `<filter>` -> `<separator/>` -> `<group expand="0" string="Group By">`. Name view XML IDs `<model_name>_view_<type>`, `id` before `model`, `name` first on `<field>`, semantic `<xpath>` anchors only.

## Step 3: OWL 2.x & Asset Guardrails (`owl_scss` only)

- **Verified Odoo 19 exports:** `import { Component, useState, useRef, onWillStart, onMounted, onWillUnmount } from "@odoo/owl";`, `import { useService } from "@web/core/utils/hooks";`, `import { rpc } from "@web/core/network/rpc";`, `import { user } from "@web/core/user";`, `import { _t } from "@web/core/l10n/translation";`, `import { registry } from "@web/core/registry";`. (`user` and `router` are ES imports on 19.0, not `useService(...)` names; `view_widgets` is the category for `<widget name="..."/>`).
- **Structure (`SCSS-STD-001..005`):** 1 Component per file under `static/src/components/<name>/`, co-located `<name>.xml` & `<name>.scss` (dark `<name>.dark.scss`), pure helpers in `static/src/domain/`, network/RPC in `static/src/services/`, never mutate `this.props`, always set `t-key` on `t-foreach`, max SCSS nesting depth `<= 3`, ban `!important` outside print media, and register JS test suites in `web.assets_unit_tests` (never `web.assets_qunit`).

## Step 4: Verification Gate

- Respect `PreToolUse` (`ui_tier` / `write_scope`) and `PostToolUse` (`XML-LAYOUT` / `SCSS-STD` / ESLint) checks, then run `uv run odoo-harness verify <module>`.
