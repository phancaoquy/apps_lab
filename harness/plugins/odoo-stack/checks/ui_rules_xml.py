"""Odoo XML view layout rules (XML-LAYOUT-001..010) inspecting all XML under target_unit_path."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from lxml import etree

_POS_XPATH_RE = re.compile(r"\[\s*(?:\d+|last\(\s*\))\s*\]|@string\s*=")
_SHEET_ORDER = ("oe_button_box", "web_ribbon", "alert", "oe_title", "group", "notebook")
_FORM_ORDER = ("header", "sheet", "chatter")
_SEARCH_ORDER = ("field", "filter", "group")


def _v(rule_id: str, rel: str, line: int, msg: str) -> dict[str, Any]:
    return {"rule_id": rule_id, "path": rel, "line": max(1, int(line)), "severity": "ERROR", "message": msg}


def _warn(rule_id: str, rel: str, line: int, msg: str) -> dict[str, Any]:
    return {"rule_id": rule_id, "path": rel, "line": max(1, int(line)), "severity": "WARN", "message": msg}


def _resolve_ui_tier(root: Path, unit_name: str, state_ctx: dict[str, Any]) -> str:
    if state_ctx.get("ui_tier"):
        return str(state_ctx["ui_tier"])
    spec = root / "docs" / "02_specs" / unit_name / "ac_contract.json"
    if spec.is_file():
        data = json.loads(spec.read_text(encoding="utf-8"))
        ext = (data.get("stack_extensions") or {}).get("odoo_stack") or {}
        if ext.get("ui_tier"):
            return str(ext["ui_tier"])
        if data.get("ui_tier"):
            return str(data["ui_tier"])
    return "xml_only"


def _has_ui_definitions(tree: etree._Element) -> bool:
    for elem in tree.iter():
        if elem.tag in {"template", "report"}:
            return True
        if elem.tag == "record" and elem.attrib.get("model") == "ir.ui.view":
            return True
    return False


def _check_fragment_elem(elem: etree._Element, rel: str, ui_tier: str) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    line = int(elem.sourceline or 1)
    if elem.attrib.get("t-name") == "kanban-box":
        viols.append(_v("XML-LAYOUT-007", rel, line, "Deprecated t-name='kanban-box'; use t-name='card'"))
    if elem.tag == "xpath" and _POS_XPATH_RE.search(elem.attrib.get("expr", "")):
        viols.append(_v("XML-LAYOUT-009", rel, line, f"Positional XPath forbidden: {elem.attrib.get('expr')}"))
    if ui_tier == "xml_only" and "style" in elem.attrib:
        viols.append(_v("XML-LAYOUT-010", rel, line, "Inline style='...' is forbidden under ui_tier=xml_only"))
    if elem.tag == "group" and "col" in elem.attrib:
        raw_col = str(elem.attrib.get("col", "2")).strip() or "2"
        try:
            if int(raw_col) > 2:
                viols.append(_v("XML-LAYOUT-004", rel, line, "<group col> must not exceed 2 columns"))
        except ValueError:
            viols.append(_v("XML-LAYOUT-004", rel, line, f"Invalid non-integer <group col={raw_col!r}>"))
    if elem.tag == "list":
        viols.extend(
            _v("XML-LAYOUT-006", rel, int(fld.sourceline or line), "Use column_invisible='True' instead of invisible='1'/'True' in <list>")
            for fld in elem.findall("field")
            if fld.attrib.get("invisible") in {"1", "True", "true"}
        )
    return viols


def _check_fragment_rules(tree: etree._Element, rel: str, ui_tier: str) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    for elem in tree.iter():
        viols.extend(_check_fragment_elem(elem, rel, ui_tier))
    return viols


def _check_header(header: etree._Element, rel: str) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    seen_statusbar = False
    for child in header:
        if not isinstance(child.tag, str):
            continue
        line = int(child.sourceline or 1)
        if child.tag == "field" and child.attrib.get("widget") == "statusbar":
            if seen_statusbar:
                viols.append(_v("XML-LAYOUT-002", rel, line, "<header> allows at most one statusbar field"))
            seen_statusbar = True
        elif child.tag == "button" and seen_statusbar:
            viols.append(_v("XML-LAYOUT-002", rel, line, "<header> buttons must appear before statusbar"))
    return viols


def _check_form_top_order(form: etree._Element, model_name: str, rel: str) -> list[dict[str, Any]]:
    if model_name.endswith(".wizard") or form.find("footer") is not None:
        return []
    viols: list[dict[str, Any]] = []
    seen_rank = -1
    for child in form:
        if not isinstance(child.tag, str):
            continue
        line = int(child.sourceline or 1)
        if child.tag == "field" and child.attrib.get("invisible") not in {"1", "True", "true"}:
            viols.append(_v("XML-LAYOUT-001", rel, line, "Visible <field> directly under <form> must live inside <sheet>"))
        if child.tag in _FORM_ORDER:
            rank = _FORM_ORDER.index(child.tag)
            if rank < seen_rank:
                viols.append(_v("XML-LAYOUT-001", rel, line, f"<form> child <{child.tag}> out of canonical order"))
            seen_rank = rank
    return viols


def _check_sheet_groups(sheet: etree._Element, rel: str) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    for grp in sheet.findall("group"):
        sub_groups = grp.findall("group")
        direct_fields = grp.findall("field")
        if sub_groups and direct_fields:
            viols.append(_v("XML-LAYOUT-004", rel, int(grp.sourceline or 1), "Do not mix direct <field> and nested <group> siblings"))
        if len(sub_groups) > 2:
            viols.append(_v("XML-LAYOUT-004", rel, int(grp.sourceline or 1), "Top <group> exceeds 2 inner <group> columns"))
        for sub in sub_groups:
            vis_fields = [f for f in sub.findall("field") if f.attrib.get("invisible") not in {"1", "True", "true"}]
            if len(vis_fields) > 6:
                viols.append(_warn("XML-LAYOUT-004", rel, int(sub.sourceline or 1), f"Inner <group> has {len(vis_fields)} > 6 visible fields"))
            for f in sub.findall("field"):
                if f.find("list") is not None or f.find("form") is not None:
                    viols.append(_warn("XML-LAYOUT-005", rel, int(f.sourceline or 1), "Embedded One2many <list>/<form> should live inside <notebook>/<page>"))
    return viols


def _sheet_token(child: etree._Element) -> str | None:
    if child.tag == "div" and child.attrib.get("role") == "alert":
        return "alert"
    cls = child.attrib.get("class", "")
    return next((k for k in _SHEET_ORDER if k == child.tag or k in cls), None)


def _check_primary_form(form: etree._Element, model_name: str, rel: str) -> list[dict[str, Any]]:
    viols = _check_form_top_order(form, model_name, rel)
    header = form.find("header")
    if header is not None:
        viols.extend(_check_header(header, rel))
    sheet = form.find("sheet")
    if sheet is None:
        return viols
    viols.extend(_check_sheet_groups(sheet, rel))
    seen_rank = -1
    for child in sheet:
        if not isinstance(child.tag, str):
            continue
        token = _sheet_token(child)
        if token is not None:
            rank = _SHEET_ORDER.index(token)
            if rank < seen_rank:
                viols.append(_v("XML-LAYOUT-003", rel, int(child.sourceline or 1), f"<sheet> child '{token}' out of canonical order"))
            seen_rank = rank
    return viols


def _check_primary_list(lst: etree._Element, rel: str) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    fields = lst.findall("field")
    cols = [f for f in fields if f.attrib.get("column_invisible") not in {"1", "True", "true"} and "optional" not in f.attrib]
    if len(cols) > 7:
        viols.append(_warn("XML-LAYOUT-006", rel, int(lst.sourceline or 1), f"<list> has {len(cols)} > 7 default visible columns"))
    vis_all = [f for f in fields if f.attrib.get("column_invisible") not in {"1", "True", "true"}]
    for idx, fld in enumerate(vis_all):
        line = int(fld.sourceline or 1)
        if fld.attrib.get("widget") == "handle" and idx != 0:
            viols.append(_v("XML-LAYOUT-006", rel, line, "Handle field (widget='handle') must be first visible column in <list>"))
        if fld.attrib.get("name") == "state" and idx != len(vis_all) - 1:
            viols.append(_v("XML-LAYOUT-006", rel, line, "State field must be last visible column in <list>"))
    return viols


def _check_primary_search(search: etree._Element, rel: str) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    seen_rank = -1
    for child in search:
        if not isinstance(child.tag, str):
            continue
        key = "filter" if child.tag == "separator" else child.tag
        if key in _SEARCH_ORDER:
            rank = _SEARCH_ORDER.index(key)
            if rank < seen_rank:
                viols.append(_v("XML-LAYOUT-008", rel, int(child.sourceline or 1), f"<search> child <{child.tag}> out of canonical order"))
            seen_rank = rank
    return viols


def _check_primary_list_or_search(arch: etree._Element, rel: str) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    lst = arch.find("list")
    if lst is not None:
        viols.extend(_check_primary_list(lst, rel))
    kanban = arch.find("kanban")
    if kanban is not None:
        templates = kanban.find("templates")
        if templates is None or templates.find(".//t[@t-name='card']") is None:
            viols.append(_v("XML-LAYOUT-007", rel, int(kanban.sourceline or 1), "Primary <kanban> requires <templates>/<t t-name='card'>"))
    search = arch.find("search")
    if search is not None:
        viols.extend(_check_primary_search(search, rel))
    return viols


def scan_xml_file(root: Path, unit_name: str, fpath: Path, state_ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """Enforce XML-LAYOUT-001..010 across any XML file under target_unit_path."""
    try:
        rel = fpath.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        rel = fpath.as_posix()
    if fpath.suffix.lower() != ".xml" or "/tests/" in f"/{rel}":
        return []
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    try:
        tree = etree.fromstring(fpath.read_bytes(), parser=parser)
    except etree.XMLSyntaxError as exc:
        return [_v("XML-LAYOUT-001", rel, int(getattr(exc, "lineno", 1) or 1), f"Malformed XML: {exc}")]

    if not _has_ui_definitions(tree):
        return []
    ui_tier = _resolve_ui_tier(root, unit_name, state_ctx)
    if ui_tier == "none":
        return [_v("XML-LAYOUT-010", rel, 1, "UI view/template definitions are forbidden under ui_tier=none")]

    viols = _check_fragment_rules(tree, rel, ui_tier)
    for rec in tree.findall(".//record[@model='ir.ui.view']"):
        if rec.find("field[@name='inherit_id']") is not None:
            continue
        arch = rec.find("field[@name='arch']")
        if arch is None:
            continue
        model_el = rec.find("field[@name='model']")
        model_name = (model_el.text or "").strip() if model_el is not None else ""
        form = arch.find("form")
        if form is not None:
            viols.extend(_check_primary_form(form, model_name, rel))
        viols.extend(_check_primary_list_or_search(arch, rel))
    return viols
