"""XML, ACL CSV, OWL registry, and i18n extractors for AADR-08 facts."""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Any

from lxml import etree

from . import DocsParseError, sha256_text

OWL_REG_RE = re.compile(r'registry\.category\(\s*["\']([^"\']+)["\']\s*\)\.add\(\s*["\']([^"\']+)["\']')
_XML_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, remove_comments=True)


def _norm_xml_id(raw_id: str | None, unit: str) -> str:
    val = (raw_id or "").strip()
    if not val:
        return ""
    return val if "." in val else f"{unit}.{val}"


def _record_fields(rec: etree._Element) -> dict[str, etree._Element]:
    return {f.attrib["name"]: f for f in rec.findall("field") if "name" in f.attrib}


def _perm_str(fmap: dict[str, etree._Element], default_one: bool) -> str:
    dval = "1" if default_one else "0"
    chars = []
    for key, ch in (("perm_read", "r"), ("perm_write", "w"), ("perm_create", "c"), ("perm_unlink", "u")):
        el = fmap.get(key)
        raw = (el.attrib.get("eval") or el.text or dval).strip() if el is not None else dval
        chars.append(ch if raw in {"1", "True", "true"} else "-")
    return "".join(chars)


def _text_or_none(fmap: dict[str, etree._Element], key: str) -> str | None:
    el = fmap.get(key)
    if el is None or el.text is None:
        return None
    val = el.text.strip()
    return val or None


def _ref_or_none(fmap: dict[str, etree._Element], key: str) -> str | None:
    el = fmap.get(key)
    return el.attrib.get("ref") if el is not None else None


def _consume_menuitem(menu: etree._Element, unit: str, buckets: dict[str, Any]) -> None:
    xid = _norm_xml_id(menu.attrib.get("id"), unit)
    if not xid:
        return
    par = menu.attrib.get("parent")
    act = menu.attrib.get("action")
    grps = sorted(_norm_xml_id(g, unit) for g in (menu.attrib.get("groups") or "").split(",") if g.strip())
    buckets["ui"]["menus"].append(
        {
            "xml_id": xid,
            "parent": _norm_xml_id(par, unit) if par else None,
            "action": _norm_xml_id(act, unit) if act else None,
            "groups": grps,
        }
    )


def _consume_ui_or_sec_record(xid: str, model: str, fmap: dict[str, etree._Element], ctx: tuple[str, dict[str, Any]]) -> bool:
    unit, buckets = ctx
    if model == "ir.ui.view":
        v_type = _text_or_none(fmap, "type")
        if v_type is None and "arch" in fmap and len(fmap["arch"]):
            v_type = str(fmap["arch"][0].tag)
        inh = _ref_or_none(fmap, "inherit_id")
        buckets["ui"]["views"].append({"xml_id": xid, "model": _text_or_none(fmap, "model"), "type": v_type, "inherit_id": _norm_xml_id(inh, unit) if inh else None})
        return True
    if model == "ir.actions.report":
        buckets["ui"]["reports"].append({"xml_id": xid, "model": _text_or_none(fmap, "model"), "report_type": _text_or_none(fmap, "report_type"), "report_name": _text_or_none(fmap, "report_name")})
        return True
    if model.startswith("ir.actions.") and model != "ir.actions.server":
        buckets["ui"]["actions"].append({"xml_id": xid, "type": model, "res_model": _text_or_none(fmap, "res_model")})
        return True
    if model == "res.groups":
        buckets["security"]["groups"].append({"xml_id": xid, "name": _text_or_none(fmap, "name"), "implied": []})
        return True
    if model == "ir.rule":
        dom = _text_or_none(fmap, "domain_force") or "[]"
        buckets["security"]["rules"].append({"xml_id": xid, "model": _ref_or_none(fmap, "model_id"), "domain_sha256": sha256_text(dom), "domain": dom, "groups": [], "perm": _perm_str(fmap, True), "global": "groups" not in fmap})
        return True
    return False


def _consume_record(rec: etree._Element, unit: str, noupdate: bool, buckets: dict[str, Any]) -> None:
    xid = _norm_xml_id(rec.attrib.get("id"), unit)
    model = rec.attrib.get("model", "").strip()
    if not xid or not model:
        return
    fmap = _record_fields(rec)
    if _consume_ui_or_sec_record(xid, model, fmap, (unit, buckets)):
        return
    if model == "ir.cron":
        code = _text_or_none(fmap, "code")
        interval = f"{_text_or_none(fmap, 'interval_number') or ''} {_text_or_none(fmap, 'interval_type') or ''}".strip() or None
        buckets["automation"]["crons"].append({"xml_id": xid, "model": _ref_or_none(fmap, "model_id"), "code_sha256": sha256_text(code) if code else None, "interval": interval})
    elif model == "ir.actions.server":
        code = _text_or_none(fmap, "code")
        buckets["automation"]["server_actions"].append({"xml_id": xid, "model": _ref_or_none(fmap, "model_id"), "state": _text_or_none(fmap, "state"), "code_sha256": sha256_text(code) if code else None})
    else:
        buckets["data_records"].append({"xml_id": xid, "model": model, "noupdate": noupdate})


def extract_xml_file(rel: str, text: str, unit: str, buckets: dict[str, Any]) -> None:
    """Parse Odoo XML data file into ui/security/automation/data buckets."""
    try:
        root = etree.fromstring(text.encode("utf-8"), parser=_XML_PARSER)
    except etree.XMLSyntaxError as exc:
        raise DocsParseError(f"DOCS-009: XML syntax error in {rel}: {exc}") from exc
    root_nu = root.attrib.get("noupdate") in {"1", "true", "True"}
    containers: list[tuple[etree._Element, bool]] = [(root, root_nu)]
    for data_el in root.findall("data"):
        containers.append((data_el, root_nu or data_el.attrib.get("noupdate") in {"1", "true", "True"}))
    for parent, noupdate in containers:
        for rec in parent.findall("record"):
            _consume_record(rec, unit, noupdate, buckets)
        for menu in parent.findall("menuitem"):
            _consume_menuitem(menu, unit, buckets)


def extract_acl_csv(rel: str, text: str) -> list[dict[str, Any]]:
    """Parse ir.model.access.csv rows into security.acl records."""
    try:
        reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
        if reader.fieldnames is None or "id" not in reader.fieldnames or "model_id:id" not in reader.fieldnames:
            raise DocsParseError(f"DOCS-009: Invalid ACL CSV header in {rel}")
        rows = []
        for row in reader:
            raw_m = (row.get("model_id:id") or "").strip()
            model_name = raw_m.split("model_", 1)[-1].replace("_", ".") if "model_" in raw_m else raw_m
            grp = (row.get("group_id:id") or "").strip() or None
            perm = "".join(
                ch if (row.get(col) or "0").strip() == "1" else "-"
                for col, ch in (("perm_read", "r"), ("perm_write", "w"), ("perm_create", "c"), ("perm_unlink", "u"))
            )
            rows.append({"id": (row.get("id") or "").strip(), "model": model_name, "group": grp, "perm": perm})
    except csv.Error as exc:
        raise DocsParseError(f"DOCS-009: CSV syntax error in {rel}: {exc}") from exc
    return rows


def extract_owl_and_i18n(path: Path, rel: str, buckets: dict[str, Any]) -> None:
    """Record OWL registry additions from static JS and i18n locales from .po/.pot."""
    if rel.startswith("static/src/") and rel.endswith(".js"):
        for idx, ln in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for cat, rname in OWL_REG_RE.findall(ln):
                buckets["ui"]["owl_registries"].append({"category": cat, "name": rname, "file": rel, "line": idx})
    elif rel.startswith("i18n/") and rel.endswith((".po", ".pot")):
        if path.suffix == ".po":
            buckets["i18n"].append("vi_VN" if path.stem == "vi" else path.stem)
        else:
            buckets["i18n"].append(path.name)
