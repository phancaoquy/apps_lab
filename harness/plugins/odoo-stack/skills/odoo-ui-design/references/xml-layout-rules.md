# Odoo 19 Pure XML Layout Rules (`XML-LAYOUT-001..010`)

Grounded in `01_base/community/addons/web/static/src/views/form/form_compiler.js`, `form_group/form_group.js`, `sale/views/sale_order_views.xml`, `harness/standards/versions/<series>/profile.yaml`, and OCA XML conventions.

## Why Forms Stretch Horizontally (`OuterGroup` vs `InnerGroup`)

In Odoo 19 (`form_compiler.js:291-298`, `form_group.js:25-97`):
- A `<group>` whose direct children include `<group>` tags compiles as **`OuterGroup`** (`maxCols=2` -> Bootstrap `col-lg-6` per child group).
- A `<group>` containing `<field>` tags directly compiles as **`InnerGroup`** (`maxCols=2` -> 1 label cell + 1 input cell = **1 field per row**).
- Putting `<field>` directly inside `<sheet>`, mixing `<group>` and `<field>` as siblings, setting `col="4"`/`col="6"`, or cramming multiple unrelated fields onto one row breaks the 2-column grid and stretches the form horizontally.

## Deterministic Rules (`ERROR` when violated)

| Rule | Target | Deterministic Contract |
| --- | --- | --- |
| `XML-LAYOUT-001` | `<form>` top-level | Order `[<header>?] -> <sheet> -> [<chatter/>?]`; no visible `<field>` outside `<sheet>`. |
| `XML-LAYOUT-002` | `<header>` | Only action `<button>` elements (`btn-primary`/`oe_highlight` hierarchy) and at most one `<field widget="statusbar"/>` placed last. |
| `XML-LAYOUT-003` | `<sheet>` block order | Order: `[oe_button_box?]` -> `[web_ribbon?]` -> `[oe_title (h1/h2)?]` -> main `<group>` -> `<notebook>`. |
| `XML-LAYOUT-004` | `<group>` 2-column grid | Main `<group>` is an `OuterGroup` with at most 2 child `<group>`s (`InnerGroup`: left = primary entity/classification; right = dates/owner/ref/currency). Omit `col > 2`, never mix child `<group>` and `<field>` at the same level, keep 1 field per row (except value+unit pairs in `<div class="o_row">`), and limit to `<= 6` visible fields per column. |
| `XML-LAYOUT-005` | `<notebook>` & `<page>` | Every `One2many` table belongs in its own `<page>` (first tab). Long `Text`/`Html` fields or secondary/config groups (when form has `> 8` visible fields or `>= 2` distinct semantic groups) belong in separate `<page name="..." string="...">` tabs. Multi-field tabs must wrap fields inside a 2-column `<group>`. |
| `XML-LAYOUT-006` | `<list>` column order | If `sequence` exists, `<field name="sequence" widget="handle"/>` comes first. Place hidden technical fields first with `column_invisible="True"` (never `invisible="1"`). Order visible columns: identifier -> primary relations/dates -> amounts/totals -> `state` (`widget="badge"`) last. Exclude `Text`/`Html`/`One2many`. Max `<= 7` default visible columns (column 7+ must set `optional="show"` or `optional="hide"`). |
| `XML-LAYOUT-007` | `<kanban>` (Odoo 19) | Use `<t t-name="card">` (never `t-name="kanban-box"`). Declare dependency-only `<field>` tags directly under `<kanban>` before `<templates>`. Structure card into 3 zones: (1) header (`name`/title left + KPI right), (2) body (`<= 3` secondary fields), (3) `<footer>` (date/activity left + `state` badge/avatar right). Max `<= 5` visible fields per card. |
| `XML-LAYOUT-008` | `<search>` pairing | Every main `ir.actions.act_window` with `<list>`/`<kanban>` must pair a `<search>` view ordered: `<field>` -> `<filter>` -> `<separator/>` -> `<group expand="0" string="Group By">`. |
| `XML-LAYOUT-009` | OCA naming & XPath | View ID format `<model_name>_view_<type>`; `id` attribute before `model`; `name` first on `<field>`; `<xpath>` targets `name` or `string` attributes, never positional array indices. |
| `XML-LAYOUT-010` | `xml_only` boundary | Forbid inline `style="..."`, `.scss`/`.css` files, and OWL `.js` / `js_class` when `ui_tier == "xml_only"`. |

## Canonical Odoo 19 XML Skeletons

### Form View
```xml
<record id="my_model_view_form" model="ir.ui.view">
    <field name="name">my.model.view.form</field>
    <field name="model">my.model</field>
    <field name="arch" type="xml">
        <form string="My Record">
            <header>
                <button name="action_confirm" string="Confirm" type="object"
                        class="btn-primary" invisible="state != 'draft'"/>
                <field name="state" widget="statusbar" statusbar_visible="draft,confirmed,done"/>
            </header>
            <sheet>
                <div class="oe_button_box" name="button_box"/>
                <div class="oe_title">
                    <h1><field name="name" readonly="1"/></h1>
                </div>
                <group name="main_group">
                    <group name="main_left">
                        <field name="partner_id"/>
                        <field name="category_id"/>
                    </group>
                    <group name="main_right">
                        <field name="date"/>
                        <field name="user_id" widget="many2one_avatar_user"/>
                        <field name="currency_id" invisible="1"/>
                        <field name="company_id" groups="base.group_multi_company"/>
                    </group>
                </group>
                <notebook>
                    <page name="lines" string="Lines">
                        <field name="line_ids">
                            <list editable="bottom">
                                <field name="sequence" widget="handle"/>
                                <field name="product_id"/>
                                <field name="quantity"/>
                                <field name="amount_subtotal" sum="Total"/>
                            </list>
                        </field>
                    </page>
                    <page name="notes" string="Notes">
                        <field name="note" placeholder="Internal notes..."/>
                    </page>
                </notebook>
            </sheet>
            <chatter/>
        </form>
    </field>
</record>
```

### List View
```xml
<record id="my_model_view_list" model="ir.ui.view">
    <field name="name">my.model.view.list</field>
    <field name="model">my.model</field>
    <field name="arch" type="xml">
        <list string="My Records" decoration-muted="state == 'cancel'">
            <field name="sequence" widget="handle"/>
            <field name="currency_id" column_invisible="True"/>
            <field name="name" decoration-bf="1"/>
            <field name="partner_id"/>
            <field name="date" optional="show"/>
            <field name="user_id" widget="many2one_avatar_user" optional="show"/>
            <field name="amount_total" widget="monetary" sum="Total"/>
            <field name="state" widget="badge"
                   decoration-info="state == 'draft'"
                   decoration-success="state == 'done'"/>
            <field name="reference" optional="hide"/>
        </list>
    </field>
</record>
```

### Kanban View (Odoo 19 `card`)
```xml
<record id="my_model_view_kanban" model="ir.ui.view">
    <field name="name">my.model.view.kanban</field>
    <field name="model">my.model</field>
    <field name="arch" type="xml">
        <kanban default_group_by="state" sample="1">
            <field name="currency_id"/>
            <templates>
                <t t-name="card">
                    <div class="d-flex align-items-baseline mb-2">
                        <field name="name" class="fw-bolder fs-5 me-2"/>
                        <field name="amount_total" widget="monetary" class="fw-bolder ms-auto flex-shrink-0"/>
                    </div>
                    <div class="text-muted">
                        <field name="partner_id"/>
                    </div>
                    <footer class="align-items-end">
                        <div class="d-flex flex-wrap gap-1 text-muted text-nowrap">
                            <field name="date"/>
                            <field name="activity_ids" widget="kanban_activity"/>
                        </div>
                        <field name="state" widget="label_selection"
                               options="{'classes': {'draft': 'info', 'done': 'success'}}"
                               class="ms-auto"/>
                    </footer>
                </t>
            </templates>
        </kanban>
    </field>
</record>
```

### Search View
```xml
<record id="my_model_view_search" model="ir.ui.view">
    <field name="name">my.model.view.search</field>
    <field name="model">my.model</field>
    <field name="arch" type="xml">
        <search string="Search My Records">
            <field name="name"/>
            <field name="partner_id"/>
            <filter name="my_records" string="My Records" domain="[('user_id', '=', uid)]"/>
            <separator/>
            <filter name="inactive" string="Archived" domain="[('active', '=', False)]"/>
            <group expand="0" string="Group By">
                <filter name="group_by_partner" string="Partner" context="{'group_by': 'partner_id'}"/>
                <filter name="group_by_state" string="Status" context="{'group_by': 'state'}"/>
            </group>
        </search>
    </field>
</record>
```
