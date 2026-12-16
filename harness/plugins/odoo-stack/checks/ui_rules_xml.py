"""Odoo XML view layout rules (XML-LAYOUT-001..010) inspecting all XML under target_unit_path."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from lxml import etree

_POS_XPATH_RE = re.compile(r"\[\s*\d+\s*\]")
_SHEET_ORDER = ("oe_button_box", "web_ribbon", "oe_title", "group", "notebook")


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


def _check_fragment_rules(tree: etree._Element, rel: str, ui_tier: str) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    for elem in tree.iter():
        line = int(elem.sourceline or 1)
        if elem.attrib.get("t-name") == "kanban-box":
            viols.append(_v("XML-LAYOUT-007", rel, line, "Deprecated t-name='kanban-box'; use t-name='card'"))
        if elem.tag == "xpath" and _POS_XPATH_RE.search(elem.attrib.get("expr", "")):
            viols.append(_v("XML-LAYOUT-009", rel, line, f"Positional XPath forbidden: {elem.attrib.get('expr')}"))
        if ui_tier == "xml_only" and "style" in elem.attrib:
            viols.append(_v("XML-LAYOUT-010", rel, line, "Inline style='...' is forbidden under ui_tier=xml_only"))
        if elem.tag == "group" and int(str(elem.attrib.get("col", "2")) or "2") > 2:
            viols.append(_v("XML-LAYOUT-004", rel, line, "<group col> must not exceed 2 columns"))
    return viols


def _check_primary_form(form: etree._Element, rel: str) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    sheet = form.find("sheet")
    if sheet is None:
        return viols
    for grp in sheet.findall("group"):
        sub_groups = grp.findall("group")
        if len(sub_groups) > 2:
            viols.append(_v("XML-LAYOUT-004", rel, int(grp.sourceline or 1), "Top <group> exceeds 2 inner <group> columns"))
        for sub in sub_groups:
            vis_fields = [f for f in sub.findall("field") if f.attrib.get("invisible") not in {"1", "True", "true"}]
            if len(vis_fields) > 6:
                viols.append(_warn("XML-LAYOUT-004", rel, int(sub.sourceline or 1), f"Inner <group> has {len(vis_fields)} > 6 visible fields"))
    seen_rank = -1
    for child in sheet:
        cls = child.attrib.get("class", "")
        token = next((k for k in _SHEET_ORDER if k == child.tag or k in cls), None)
        if token is not None:
            rank = _SHEET_ORDER.index(token)
            if rank < seen_rank:
                viols.append(_v("XML-LAYOUT-001", rel, int(child.sourceline or 1), f"<sheet> child '{token}' out of canonical order"))
            seen_rank = rank
    return viols


def _check_primary_list_or_search(arch: etree._Element, rel: str) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    lst = arch.find("list")
    if lst is not None:
        cols = [f for f in lst.findall("field") if f.attrib.get("column_invisible") not in {"1", "True", "true"} and "optional" not in f.attrib]
        if len(cols) > 7:
            viols.append(_warn("XML-LAYOUT-006", rel, int(lst.sourceline or 1), f"<list> has {len(cols)} > 7 default visible columns"))
        for f in lst.findall("field"):
            if f.attrib.get("invisible") == "1":
                viols.append(_v("XML-LAYOUT-006", rel, int(f.sourceline or 1), "Use column_invisible='True' instead of invisible='1' in <list>"))
    return viols


def scan_xml_file(root: Path, unit_name: str, fpath: Path, state_ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """Enforce XML-LAYOUT-001..010 across any XML file under target_unit_path."""
    rel = fpath.relative_to(root).as_posix()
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
        form = arch.find("form")
        if form is not None:
            viols.extend(_check_primary_form(form, rel))
        viols.extend(_check_primary_list_or_search(arch, rel))
    return viols
