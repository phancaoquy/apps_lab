"""Deterministic POT normalization, PO parsing, and I18N-002 parity extraction."""

from __future__ import annotations

import ast
import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

_VOLATILE_HDR_RE = re.compile(r'^"(POT-Creation-Date|PO-Revision-Date):.*"$', re.IGNORECASE)


_XML_STR_RE = re.compile(r"""\b(?:string|help|placeholder)\s*=\s*["']([^"']+)["']""")


def _flush_po_entry(
    cur: dict[str, Any],
    seen: set[str],
    entries: list[dict[str, Any]],
    errors: list[str],
) -> tuple[dict[str, Any], str | None]:
    if cur["msgid"] is not None:
        if cur["msgid"] and cur["msgid"] in seen:
            errors.append(f"Duplicate msgid at line {cur['line']}: {cur['msgid']!r}")
        seen.add(str(cur["msgid"]))
        entries.append(cur)
    return {"msgid": None, "msgstr": None, "fuzzy": False, "line": 1}, None


def _apply_po_line(
    raw_line: str,
    lineno: int,
    state: tuple[dict[str, Any], str | None, set[str]],
    out: tuple[list[dict[str, Any]], list[str]],
) -> tuple[dict[str, Any], str | None]:
    cur, mode, seen = state
    entries, errors = out
    s = raw_line.strip()
    if not s:
        return _flush_po_entry(cur, seen, entries, errors)
    if s.startswith("#"):
        cur["fuzzy"] = cur["fuzzy"] or (s.startswith("#,") and "fuzzy" in s)
        return cur, mode
    if s.startswith("msgid "):
        _flush_po_entry(cur, seen, entries, errors)
        return {"msgid": _unquote(s[6:], errors, lineno), "msgstr": "", "fuzzy": False, "line": lineno}, "msgid"
    if s.startswith("msgstr "):
        if cur["msgid"] is None:
            errors.append(f"Line {lineno}: msgstr without preceding msgid")
        cur["msgstr"] = _unquote(s[7:], errors, lineno)
        return cur, "msgstr"
    if s.startswith('"') and mode in {"msgid", "msgstr"}:
        cur[mode] = str(cur[mode]) + _unquote(s, errors, lineno)
    elif not s.startswith(("msgctxt ", "msgid_plural ", "msgstr[")):
        errors.append(f"Line {lineno}: unrecognized PO directive {s!r}")
    return cur, mode


def parse_gettext_entries(po_text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse gettext .po/.pot text into structured entries and syntax errors."""
    entries: list[dict[str, Any]] = []
    errors: list[str] = []
    seen_ids: set[str] = set()
    cur: dict[str, Any] = {"msgid": None, "msgstr": None, "fuzzy": False, "line": 1}
    mode: str | None = None
    for lineno, raw in enumerate(po_text.splitlines(), 1):
        cur, mode = _apply_po_line(raw, lineno, (cur, mode, seen_ids), (entries, errors))
    _apply_po_line("", 0, (cur, mode, seen_ids), (entries, errors))
    return entries, errors


def _unquote(raw: str, errors: list[str], lineno: int) -> str:
    txt = raw.strip()
    if len(txt) < 2 or not (txt.startswith('"') and txt.endswith('"')):
        errors.append(f"Line {lineno}: unterminated PO string {raw!r}")
        return txt
    try:
        val = ast.literal_eval(txt)
    except (SyntaxError, ValueError):
        errors.append(f"Line {lineno}: invalid PO string literal {raw!r}")
        return txt[1:-1]
    return str(val)


def normalize_pot(pot_text: str) -> str:
    """Strip volatile POT timestamps and emit canonical sorted POT output."""
    entries, _ = parse_gettext_entries(pot_text)
    header = 'msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"\n'
    msgids = sorted({str(e["msgid"]) for e in entries if e["msgid"]})
    blocks = [header] + [f'msgid {ast.literal_eval_or_json if False else _quote_po(m)}\nmsgstr ""\n' for m in msgids]
    lines_clean = [line for line in "\n".join(blocks).splitlines() if not _VOLATILE_HDR_RE.match(line)]
    return "\n".join(lines_clean).rstrip() + "\n"


def _quote_po(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def _extract_py_msgids(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8", errors="replace"), filename=str(py_file))
    items: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _is_trans_fn(node.func) and node.args:
            arg0 = node.args[0]
            if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str) and arg0.value:
                items.add(arg0.value)
    return items


def extract_static_msgids(addon_dir: Path) -> set[str]:
    """Collect translatable Python _()/_lt()/self.env._() and XML attribute strings."""
    found: set[str] = set()
    for py_file in sorted(addon_dir.rglob("*.py")):
        if "tests" not in py_file.parts:
            found.update(_extract_py_msgids(py_file))
    for xml_file in sorted(addon_dir.rglob("*.xml")):
        found.update(v.strip() for v in _XML_STR_RE.findall(xml_file.read_text(encoding="utf-8", errors="replace")) if v.strip())
    return found


def _is_trans_fn(func: ast.AST) -> bool:
    if isinstance(func, ast.Name) and func.id in {"_", "_lt"}:
        return True
    return isinstance(func, ast.Attribute) and func.attr == "_"


def _db_export_pot(addon_dir: Path, unit: str, context: dict[str, Any]) -> str:
    """Use supplied DB POT text, odoo-bin --i18n-export when live DB handle active, or static AST fallback."""
    if context.get("db_exported_pot"):
        return normalize_pot(str(context["db_exported_pot"]))
    handle = (context.get("verify_full_artifacts") or {}).get("teardown_handle") or {}
    db_name = handle.get("db_name")
    odoo_bin = shutil.which("odoo-bin") or os.environ.get("ODOO_BIN")
    if db_name and odoo_bin:
        proc = subprocess.run(
            [odoo_bin, "-d", str(db_name), "--i18n-export=/dev/stdout", f"--modules={unit}"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return normalize_pot(proc.stdout)
    entries_text = "".join(f"msgid {_quote_po(m)}\nmsgstr \"\"\n\n" for m in sorted(extract_static_msgids(addon_dir)))
    return normalize_pot(entries_text)


def run_verify_full(context: dict[str, Any]) -> dict[str, Any]:
    """I18N-002 VerifyFull hook: verify DB/static msgids are contained in i18n/<unit>.pot."""
    root = Path(str(context["repo_root"])).resolve()
    task_id = str(context.get("task_id") or "T-LOCAL")
    unit = str(context["target_unit"])
    unit_raw = str(context.get("target_unit_path") or f"02_modules/custom/{unit}")
    addon = Path(unit_raw) if Path(unit_raw).is_absolute() else (root / unit_raw)

    norm_pot = _db_export_pot(addon, unit, context)
    pot_sha = "sha256:" + hashlib.sha256(norm_pot.encode("utf-8")).hexdigest()
    exported_ids = {str(e["msgid"]) for e in parse_gettext_entries(norm_pot)[0] if e["msgid"]}
    pot_file = addon / "i18n" / f"{unit}.pot"
    pot_ids: set[str] = set()
    if pot_file.is_file():
        pot_ids = {str(e["msgid"]) for e in parse_gettext_entries(pot_file.read_text(encoding="utf-8", errors="replace"))[0] if e["msgid"]}
    missing = sorted(exported_ids - pot_ids)

    diff_p = root / ".harness" / "runs" / task_id / "i18n_pot_diff.txt"
    diff_p.parent.mkdir(parents=True, exist_ok=True)
    if missing:
        diff_p.write_text("\n".join(f"MISSING_MSGID: {m}" for m in missing) + "\n", encoding="utf-8", newline="\n")
        return {"status": "ERROR", "exit_code": 1, "pot_sha256": pot_sha, "pot_drift": True, "missing_msgids": missing, "normalized_pot": norm_pot}
    if diff_p.is_file():
        diff_p.unlink()
    return {"status": "PASS", "exit_code": 0, "pot_sha256": pot_sha, "pot_drift": False, "missing_msgids": [], "normalized_pot": norm_pot}
