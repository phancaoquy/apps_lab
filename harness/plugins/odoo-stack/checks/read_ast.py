"""Odoo READ-AST-001 path classifier and PreToolUse Cedar attribute provider."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

_UI_XML_TAG_RE = re.compile(r"""<record\b[^>]*model\s*=\s*["']ir\.ui\.view["']|<template\b|<report\b""", re.IGNORECASE)
_MANIFEST_VERSION_TOKEN_RE = re.compile(r"[\"']version[\"']")


def _norm(rel_posix: str) -> str:
    return rel_posix.strip().replace("\\", "/").lstrip("./")


def is_odoo_core_or_sibling_read(rel_posix: str, target_unit_path: str | None = None) -> bool:
    """Return True if reading raw 01_base/ source or sibling 02_modules/ source outside write scope."""
    norm = _norm(rel_posix).lower()
    if norm.startswith(("01_base/", "01_enterprise/")) and norm.endswith(
        (".py", ".xml", ".js", ".scss")
    ):
        return True
    if norm.startswith("02_modules/") and norm.endswith((".py", ".xml", ".js", ".scss")):
        if not target_unit_path:
            return False
        unit_prefix = _norm(target_unit_path).lower().rstrip("/")
        return not (norm == unit_prefix or norm.startswith(f"{unit_prefix}/"))
    return False


def _extract_written_text(args: dict[str, Any], target_file: Path) -> str:
    chunks: list[str] = []
    for key in ("Content", "Replacement", "Target", "new_string", "content"):
        if args.get(key):
            chunks.append(str(args[key]))
    for item in args.get("Edits") or []:
        if isinstance(item, dict):
            chunks.append(str(item.get("Replacement") or ""))
            chunks.append(str(item.get("Target") or ""))
    if chunks:
        return "\n".join(chunks)
    if target_file.is_file():
        return target_file.read_text(encoding="utf-8", errors="replace")
    return ""


def _parse_manifest_version(text: str) -> str | None:
    try:
        manifest = ast.literal_eval(text)
    except (SyntaxError, ValueError, TypeError):
        return None
    if not isinstance(manifest, dict) or not isinstance(manifest.get("version"), str):
        return None
    return manifest["version"]


def _modifies_manifest_version(rel_posix: str, args: dict[str, Any], target_file: Path) -> bool:
    if Path(rel_posix).name.lower() != "__manifest__.py":
        return False
    if "Content" in args or "content" in args:
        if not target_file.is_file():
            return False
        old_version = _parse_manifest_version(
            target_file.read_text(encoding="utf-8", errors="replace")
        )
        new_version = _parse_manifest_version(str(
            args.get("Content") if "Content" in args else args.get("content")
        ))
        return new_version is None or old_version != new_version

    edit_values = [args.get(k) for k in ("Target", "Replacement")]
    edits = args.get("Edits") or []
    for item in edits:
        if isinstance(item, dict):
            edit_values.extend((item.get("Target"), item.get("Replacement")))
    if any(
        isinstance(value, str) and _MANIFEST_VERSION_TOKEN_RE.search(value)
        for value in edit_values
    ):
        return True
    target = args.get("Target")
    replacement = args.get("Replacement")
    if (
        not isinstance(target, str) or not isinstance(replacement, str)
        or not target_file.is_file()
    ):
        return False
    original = target_file.read_text(encoding="utf-8", errors="replace")
    if target not in original:
        return False
    edited = original.replace(target, replacement, 1)
    old_version = _parse_manifest_version(original)
    new_version = _parse_manifest_version(edited)
    return new_version is None or old_version != new_version


def _resolve_spec_ctx(root: Path, unit: str) -> tuple[str, bool, str]:
    if not unit:
        return "", False, ""
    spec_dir = root / "docs" / "02_specs" / unit
    ui_tier = ""
    unit_path = ""
    ac_file = spec_dir / "ac_contract.json"
    if ac_file.is_file():
        data = json.loads(ac_file.read_text(encoding="utf-8"))
        ext = (data.get("stack_extensions") or {}).get("odoo_stack") or {}
        ui_tier = str(ext.get("ui_tier") or data.get("ui_tier") or "")
        ws = data.get("write_scope") if isinstance(data.get("write_scope"), dict) else {}
        unit_path = str(ws.get("target_unit_path") or data.get("target_unit_path") or "")
    has_dc = (spec_dir / "design_contract.json").is_file()
    return ui_tier, has_dc, unit_path


def pre_tool(event: dict[str, Any]) -> dict[str, Any]:
    """Return disjoint Odoo Resource & Context attributes for Core Cedar PreToolUse."""
    root = Path(str(event.get("repo_root") or ".")).resolve()
    tool_name = str(event.get("tool_name") or "")
    args = event.get("args") if isinstance(event.get("args"), dict) else {}
    rel_posix = _norm(str(event.get("rel_posix") or ""))
    unit = str(event.get("unit") or "").strip()

    ui_tier, has_dc, unit_path = _resolve_spec_ctx(root, unit)
    low = rel_posix.lower()
    is_style_or_js = low.endswith((".scss", ".css")) or (
        "/static/src/" in f"/{low}" and low.endswith((".js", ".xml"))
    )
    target_file = root / rel_posix if rel_posix else Path("__absent__")

    is_xml_ui = False
    if low.endswith(".xml"):
        if "/views/" in f"/{low}" or "/report/" in f"/{low}" or "/static/src/" in f"/{low}":
            is_xml_ui = True
        else:
            is_xml_ui = bool(_UI_XML_TAG_RE.search(_extract_written_text(args, target_file)))

    return {
        "resource_attrs": {
            "is_ui_asset": bool(is_style_or_js or is_xml_ui),
            "is_style_or_js_asset": bool(is_style_or_js),
            "is_odoo_core_read": bool(tool_name == "read_file" and is_odoo_core_or_sibling_read(rel_posix, unit_path)),
            "modifies_manifest_version": bool(
                tool_name in {"write_file", "edit_file"} and _modifies_manifest_version(rel_posix, args, target_file)
            ),
        },
        "context": {
            "ui_tier": ui_tier,
            "has_design_contract": has_dc,
        },
    }
