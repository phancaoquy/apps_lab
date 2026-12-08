---
name: odoo-owl
description: Odoo OWL frontend engineering guidance covering components, templates, reactivity, hooks, props, plugins, registries, debugging, assets, and OWL 1/2/3 migration. Use when working with Odoo frontend components, @odoo/owl, static/src JavaScript/XML templates, signals, proxy, props, t-on, t-ref, t-model, registries, plugins, or OWL migrations.
---

# Odoo OWL

Use this skill for OWL frontend work in Odoo addons or standalone Owl applications.

## First Move

Do not assume OWL 3. Run `uv run odoo-harness detect-version` or inspect `01_base/community/addons/web/static/lib/owl/owl.js` first:

- **Odoo 19.0 ships OWL 2.8.x** (`useState`, `useRef`, `useService`, `env`, `static template`, `static props`, `t-key` on `t-foreach`). Prefer `odoo-19.0/references/odoo-19-owl-guide.md` and `01_base/community/` patterns for OWL 2 projects; **do NOT apply `OWL3-*` (`signal()`, `plugin`) syntax** unless `detect-version` reports OWL `3.x`.
- Check asset declarations in `__manifest__.py` and local `static/src/domain`, `static/src/components`, `static/src/services`, and `static/tests` conventions.

Use the OWL 3 references only when the target project actually uses OWL 3. For older Odoo versions (including Odoo 16-19 running OWL 2.x), local source and existing project conventions supersede this skill's OWL 3 notes.

## Route The Task

- Build or change OWL components: use [OWL3-CORE.md](OWL3-CORE.md), [OWL3-TEMPLATES.md](OWL3-TEMPLATES.md), and [OWL3-STATE-LIFECYCLE.md](OWL3-STATE-LIFECYCLE.md).
- Integrate with Odoo assets/web client: use [OWL3-ODOO-INTEGRATION.md](OWL3-ODOO-INTEGRATION.md) and [ASSETS.md](ASSETS.md).
- Build or review field widgets: use [FIELD-WIDGETS.md](FIELD-WIDGETS.md).
- Migrate OWL 1/2 code toward OWL 3: use [OWL3-MIGRATION.md](OWL3-MIGRATION.md), but verify local compatibility first.
- Review frontend guideline/style concerns: compose with `odoo-code-review`.
- Debug broken Odoo frontend behavior: use [OWL-DEBUGGING.md](OWL-DEBUGGING.md), compose with `odoo` debugging workflow, and inspect browser/asset/test seams.
- Test OWL components, widgets, services, and registries: compose with `odoo-web-testing` and [OWL-TESTING.md](../odoo-web-testing/references/OWL-TESTING.md).

## Always Apply

Keep UI state explicit and reactive. Prefer small components with clear props and events. Avoid mutating props. Clean up listeners and external resources with lifecycle hooks. Treat unsafe HTML as a security boundary. Verify asset bundle registration and template loading before blaming OWL behavior.
