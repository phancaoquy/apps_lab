"""Odoo i18n checks (I18N-001, I18N-003, I18N-004, I18N-005) and lifecycle hooks."""

from __future__ import annotations

import ast
import csv
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

_EXCEPTION_CLASSES = frozenset({"UserError", "ValidationError", "AccessError", "RedirectWarning"})
_PCT_FMT_RE = re.compile(r"%(?:\(([a-zA-Z0-9_]+)\))?([diouxXeEfFgGcrs])")
_BRACE_FMT_RE = re.compile(r"\{([a-zA-Z0-9_]*)\}")


def _ext() -> Any:
    name = "_aadr10_i18n_extract"
    if name not in sys.modules:
        path = Path(__file__).resolve().parent / "i18n_extract.py"
        spec = importlib.util.spec_from_file_location(name, str(path))
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot load {path}")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[name]


def _is_trans_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    fn = node.func
    return (isinstance(fn, ast.Name) and fn.id in {"_", "_lt"}) or (isinstance(fn, ast.Attribute) and fn.attr == "_")


def check_i18n_ast(addon_dir: Path) -> list[dict[str, str]]:
    """I18N-001: Detect f-strings inside _()/self.env._() and unwrapped UserError-family exceptions."""
    violations: list[dict[str, str]] = []
    for py_file in sorted(addon_dir.rglob("*.py")):
        if "tests" in py_file.parts:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8", errors="replace"), filename=str(py_file))
        for node in ast.walk(tree):
            if _is_trans_call(node) and node.args and isinstance(node.args[0], ast.JoinedStr):  # type: ignore[attr-defined]
                violations.append({"rule_id": "I18N-001", "path": f"{py_file.name}#L{node.lineno}", "message": "f-string inside translation call"})  # type: ignore[attr-defined]
            elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                exc_id = node.exc.func.id if isinstance(node.exc.func, ast.Name) else (node.exc.func.attr if isinstance(node.exc.func, ast.Attribute) else "")
                if exc_id in _EXCEPTION_CLASSES and node.exc.args and not _is_trans_call(node.exc.args[0]):
                    violations.append({"rule_id": "I18N-001", "path": f"{py_file.name}#L{node.lineno}", "message": f"Unwrapped {exc_id} string"})
    return violations


def resolve_po_filename(repo_root: Path, posix_locale: str) -> str:
    """Resolve canonical Odoo .po filename via base res.lang.csv / res_lang_data.xml."""
    csv_p = repo_root / "01_base" / "community" / "odoo" / "addons" / "base" / "data" / "res.lang.csv"
    if csv_p.is_file():
        with csv_p.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                if row.get("code") == posix_locale and row.get("iso_code"):
                    return f"{row['iso_code']}.po"
    xml_p = repo_root / "01_base" / "community" / "odoo" / "addons" / "base" / "data" / "res_lang_data.xml"
    if xml_p.is_file():
        xml_txt = xml_p.read_text(encoding="utf-8", errors="replace")
        pat = re.compile(rf'<record[^>]+id="[^"]*{re.escape(posix_locale)}[^"]*"[^>]*>(.*?)</record>', re.IGNORECASE | re.DOTALL)
        m = pat.search(xml_txt)
        if m:
            uc_m = re.search(r'<field\s+name="url_code">([^<]+)</field>', m.group(1))
            if uc_m:
                return f"{uc_m.group(1).strip()}.po"
    return f"{posix_locale.split('_')[0]}.po"


def _placeholders(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    return _PCT_FMT_RE.findall(text), _BRACE_FMT_RE.findall(text)


def _check_single_locale(repo_root: Path, addon_dir: Path, lang: str, pot_ids: set[str]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    i18n_dir = addon_dir / "i18n"
    canonical = resolve_po_filename(repo_root, lang)
    posix_po, canon_po = i18n_dir / f"{lang}.po", i18n_dir / canonical
    if posix_po.is_file() and canon_po.is_file() and posix_po.name != canon_po.name:
        return {"lang": lang, "po_path": canonical, "total_entries": 0, "untranslated_count": 0, "fuzzy_count": 0, "msgfmt_ok": False, "oca_po_ok": False}, [
            {"rule_id": "I18N-003", "path": str(i18n_dir), "message": f"Conflicting PO files {posix_po.name} and {canon_po.name}"}
        ]
    po_file = posix_po if posix_po.is_file() else canon_po
    if not po_file.is_file():
        return {"lang": lang, "po_path": po_file.name, "total_entries": 0, "untranslated_count": len(pot_ids), "fuzzy_count": 0, "msgfmt_ok": True, "oca_po_ok": True}, []

    entries, syn_errs = _ext().parse_gettext_entries(po_file.read_text(encoding="utf-8", errors="replace"))
    viol: list[dict[str, str]] = [{"rule_id": "I18N-004", "path": po_file.name, "message": e} for e in syn_errs]
    msgfmt_bin = shutil.which("msgfmt")
    if msgfmt_bin:
        proc = subprocess.run([msgfmt_bin, "--check-format", "--check-header", "-o", "-", str(po_file)], check=False, capture_output=True, text=True)
        if proc.returncode != 0:
            viol.append({"rule_id": "I18N-004", "path": po_file.name, "message": proc.stderr.strip() or "msgfmt failed"})
    non_hdr = [e for e in entries if e["msgid"]]
    po_ids = {str(e["msgid"]) for e in non_hdr}
    for e in non_hdr:
        if e["msgstr"] and _placeholders(str(e["msgid"])) != _placeholders(str(e["msgstr"])):
            viol.append({"rule_id": "I18N-004", "path": f"{po_file.name}#L{e['line']}", "message": "Placeholder mismatch in msgstr"})
    untrans = sum(1 for e in non_hdr if not str(e["msgstr"]).strip()) + len(pot_ids - po_ids)
    fuzzy = sum(1 for e in non_hdr if e["fuzzy"])
    summary = {"lang": lang, "po_path": po_file.name, "total_entries": len(non_hdr), "untranslated_count": untrans, "fuzzy_count": fuzzy, "msgfmt_ok": len(viol) == 0, "oca_po_ok": len(viol) == 0}
    return summary, viol


def check_po_locales(repo_root: Path, addon_dir: Path, locales: list[str], *, counts: tuple[int, int] = (0, 0)) -> dict[str, Any]:
    """I18N-003/004 read-only locale check enforcing initiate grace on untranslated strings."""
    main_commit_count, prior_releases = counts
    pot_p = addon_dir / "i18n" / f"{addon_dir.name}.pot"
    pot_ids: set[str] = set()
    if pot_p.is_file():
        pot_ids = {str(e["msgid"]) for e in _ext().parse_gettext_entries(pot_p.read_text(encoding="utf-8", errors="replace"))[0] if e["msgid"]}
    summaries: list[dict[str, Any]] = []
    violations: list[dict[str, str]] = []
    for lang in locales:
        s, v = _check_single_locale(repo_root, addon_dir, lang, pot_ids)
        summaries.append(s)
        violations.extend(v)

    in_grace = main_commit_count == 0 and prior_releases == 0
    has_untrans = any(s["untranslated_count"] > 0 or s["fuzzy_count"] > 0 for s in summaries)
    if violations:
        status = "ERROR"
    elif has_untrans:
        status = "WARN" if in_grace else "ERROR"
        if not in_grace:
            violations.append({"rule_id": "I18N-003", "path": str(addon_dir / "i18n"), "message": "Untranslated or fuzzy PO entries outside grace"})
    else:
        status = "PASS"
    return {"status": status, "locales": summaries, "violations": violations, "initiate_grace_applied": in_grace and has_untrans}


def _resolve_locales_and_unit(root: Path, context: dict[str, Any]) -> tuple[Path, list[str]]:
    unit = str(context["target_unit"])
    raw = str(context.get("target_unit_path") or f"02_modules/custom/{unit}")
    addon = Path(raw) if Path(raw).is_absolute() else (root / raw)
    if context.get("locales"):
        return addon, [str(x) for x in context["locales"]]
    cfg_p = root / "harness" / "config.yaml"
    cfg = yaml.safe_load(cfg_p.read_text(encoding="utf-8")) if cfg_p.is_file() else {}
    locs = ((cfg or {}).get("plugins") or {}).get("odoo_i18n", {}).get("locales") or ["vi_VN"]
    return addon, [str(x) for x in locs]


def run_verify_fast(context: dict[str, Any]) -> dict[str, Any]:
    """VerifyFast handler enforcing I18N-001."""
    root = Path(str(context["repo_root"])).resolve()
    addon, _ = _resolve_locales_and_unit(root, context)
    errs = check_i18n_ast(addon)
    return {"status": "ERROR" if errs else "PASS", "exit_code": 1 if errs else 0, "violations": errs}


def run_end_of_task(context: dict[str, Any]) -> dict[str, Any]:
    """EndOfTask handler emitting i18n_report.json (I18N-001/003/004/005)."""
    root = Path(str(context["repo_root"])).resolve()
    task_id = str(context.get("task_id") or "T-LOCAL")
    unit = str(context["target_unit"])
    addon, locales = _resolve_locales_and_unit(root, context)
    ast_errs = check_i18n_ast(addon)
    commits = int(context.get("main_commit_count") or 0)
    prior = int(context.get("prior_releases") or 0)
    po_res = check_po_locales(root, addon, locales, counts=(commits, prior))

    pot_p = addon / "i18n" / f"{unit}.pot"
    pot_sha = ("sha256:" + hashlib.sha256(pot_p.read_bytes()).hexdigest()) if pot_p.is_file() else None
    final_status = "ERROR" if (ast_errs or po_res["status"] == "ERROR") else po_res["status"]
    report = {
        "schema_version": 1,
        "task_id": task_id,
        "target_unit": unit,
        "pot_path": f"i18n/{unit}.pot",
        "pot_sha256": pot_sha,
        "pot_drift": bool(ast_errs),
        "main_commit_count": commits,
        "initiate_grace_applied": bool(po_res["initiate_grace_applied"]),
        "locales": po_res["locales"],
        "status": final_status,
    }
    rep_p = root / ".harness" / "runs" / task_id / "i18n_report.json"
    rep_p.parent.mkdir(parents=True, exist_ok=True)
    rep_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"status": final_status, "exit_code": 1 if final_status == "ERROR" else 0, "report": report, "violations": [*ast_errs, *po_res["violations"]]}


def run_review_render(context: dict[str, Any]) -> dict[str, Any]:
    """I18N-005 ReviewRender hook summarizing locale metrics into REVIEW_REPORT.md."""
    root = Path(str(context["repo_root"])).resolve()
    task_id = str(context.get("task_id") or "T-LOCAL")
    rep_p = root / ".harness" / "runs" / task_id / "i18n_report.json"
    if not rep_p.is_file():
        return {"status": "ERROR", "errors": ["Missing i18n_report.json (I18N-005)"]}
    rep = json.loads(rep_p.read_text(encoding="utf-8"))
    rows = [
        f"- `{loc['lang']}` (`{loc['po_path']}`): total={loc['total_entries']}, untranslated={loc['untranslated_count']}, fuzzy={loc['fuzzy_count']}, msgfmt_ok={loc['msgfmt_ok']}"
        for loc in rep.get("locales", [])
    ]
    md = "### Odoo i18n Status (`I18N-005`)\n- **Status:** `" + str(rep["status"]) + "`\n" + ("\n".join(rows) if rows else "- No locales configured") + "\n"
    return {"status": "PASS", "markdown": md}
