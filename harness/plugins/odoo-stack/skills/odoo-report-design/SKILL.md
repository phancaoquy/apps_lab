---
name: odoo-report-design
description: Designs and reviews Odoo QWeb HTML and PDF reports with stable layout, print-safe assets, paper formats, localization, and maintainable templates. Use when creating, redesigning, reviewing, or debugging Odoo reports, QWeb report templates, report CSS, headers, footers, tables, page breaks, or PDF rendering.
metadata:
  owner_layer: odoo-stack
  portability: generic+agy
  language: en
---

# Odoo Report Design

Use this skill for QWeb HTML and PDF report presentation and rendering work. Compose with `odoo-ui-design` for XML/SCSS standards, `odoo-testing` for `HttpCase`/PDF verification, and `odoo-security-review` for report access/XSS boundaries.

## First Move

1. Confirm the active Odoo series via `uv run odoo-harness detect-version` (`profile.yaml` and `CODING_STANDARDS.md`).
2. Identify the report action, target model, template `t-call` chain, paper format, external layout, report asset bundle, and any Python `AbstractModel` (`report.<module>.<template>`) value provider.
3. Inspect upstream parent templates and CSS bundles via `uv run odoo-harness search "<template_or_xml_id>" --scope base --json` (`READ-AST-001` — never raw-read `01_base/` as a Worker) before choosing XPath anchors or CSS classes.

## Workflow

1. **Define the output contract:** Paper size, orientation, margins, header/footer, page numbering, languages (`t-lang`), RTL requirements, expected page breaks, and whether HTML and PDF outputs must match.
2. **Separate computation from layout:** Keep calculations, grouping, access checks, and ORM queries in Python (`domain/` or report `AbstractModel`), leaving QWeb strictly for composition and formatting.
3. **Build minimal stable wrappers:** Anchor cleanly around the active series' `web.html_container`, `web.external_layout`, and `.page` boundary using semantic XPath (`name`/`t-name` attributes, never positional indices).
4. **Scope print assets explicitly:** Place report CSS and local fonts in `web.report_assets_common` (or the active series' verified report asset bundle) rather than assuming backend or website assets are loaded by wkhtmltopdf / Chrome PDF.
5. **Verify HTML + PDF fixtures:** Render representative single-page, multi-page, missing-value, translated/RTL, and multi-record documents before closing the task.

## Design Guardrails

- Use escaped output by default (`t-out` for text/dynamic values, `t-field` for formatted Odoo fields; never `t-raw`).
- Keep tables resilient to long names, translated labels, empty collections, and multi-currency formatting (`page-break-inside: avoid` / repeated `thead` where supported).
- Preserve report ACLs, record rules, and multi-company context (`sudo()` only after access validation + `# WAIVER(sudo): DEC-YYYY-NNN`).

## References

- [`REPORT-DESIGN.md`](REPORT-DESIGN.md) — layout, QWeb, CSS, assets, and print constraints.
- [`REPORT-REVIEW-CHECKLIST.md`](REPORT-REVIEW-CHECKLIST.md) — implementation and review checklist.
