"""CLI `odoo-harness i18n sync <target_unit>` merging missing msgids into .pot and .po."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

from harness.core.fsm.store import StateStore, resolve_harness_dir
from harness.core.plugin_loader import load_module_from_path

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_TIERS = ("custom", "apps")


def _load(stem: str) -> Any:
    path = Path(__file__).resolve().parent / f"{stem}.py"
    return load_module_from_path(
        path,
        mod_name=f"_aadr10_i18n_{stem}",
        contain_within=path.parent,
        cache=True,
    )


def _merge_po_text(existing_po: str, pot_ids: list[str]) -> str:
    ext = _load("i18n_extract")
    entries, _ = ext.parse_gettext_entries(existing_po) if existing_po.strip() else ([], [])
    existing_map = {str(e["msgid"]): str(e["msgstr"] or "") for e in entries if e["msgid"]}
    lines = ['msgid ""', 'msgstr "Content-Type: text/plain; charset=UTF-8\\n"', ""]
    for mid in sorted(set(pot_ids) | set(existing_map.keys())):
        lines.append(f"msgid {ext._quote_po(mid)}")
        lines.append(f"msgstr {ext._quote_po(existing_map.get(mid, ''))}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _safe_name(value: str, label: str) -> str:
    if not _NAME_RE.match(value) or ".." in value:
        raise ValueError(f"invalid {label}: {value!r}")
    return value


def _resolve_addon(root: Path, target_unit: str, unit_path: Path | None) -> Path:
    """Resolve addon dir: explicit `unit_path`, else first existing of `02_modules/{custom,apps}/<unit>`."""
    _safe_name(target_unit, "target_unit")
    if unit_path is not None:
        return unit_path.resolve()
    for tier in _TIERS:
        tier_root = (root / "02_modules" / tier).resolve()
        cand = (tier_root / target_unit).resolve()
        if cand.parent == tier_root and cand.is_dir():
            return cand
    raise FileNotFoundError(f"addon {target_unit!r} not found under 02_modules/custom or 02_modules/apps")


def _active_task_ids(root: Path, harness_dir: Path, target_unit: str) -> list[str]:
    """Task ids owning `target_unit`: StateStore lock first, else runs whose i18n_report.json matches."""
    if (harness_dir / "fsm_state.sqlite3").is_file():
        try:
            row = StateStore.from_repo(root).find_task_for_unit(target_unit)
        except (sqlite3.Error, OSError):
            row = None
        if row and row.get("task_id"):
            return [str(row["task_id"])]
    found: list[str] = []
    for rep_p in sorted((harness_dir / "runs").glob("*/i18n_report.json")):
        try:
            data = json.loads(rep_p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("target_unit") == target_unit:
            found.append(rep_p.parent.name)
    return found


def _diff_msgids(root: Path, target_unit: str, task_id: str | None) -> set[str]:
    harness_dir = resolve_harness_dir(root)
    ids = [_safe_name(task_id, "task_id")] if task_id else _active_task_ids(root, harness_dir, target_unit)
    out: set[str] = set()
    for tid in ids:
        diff_p = harness_dir / "runs" / tid / "i18n_pot_diff.txt"
        if not diff_p.is_file():
            continue
        for line in diff_p.read_text(encoding="utf-8").splitlines():
            if line.startswith("MISSING_MSGID: "):
                out.add(line[len("MISSING_MSGID: ") :])
    return out


def sync_i18n(
    repo_root: Path,
    target_unit: str,
    *,
    unit_path: Path | None = None,
    locales: list[str] | None = None,
    task_id: str | None = None,
) -> dict[str, Any]:
    """Merge the task's i18n_pot_diff.txt or static AST msgids into .pot and configured .po files."""
    root = repo_root.resolve()
    ext, chk = _load("i18n_extract"), _load("i18n_check")
    addon = _resolve_addon(root, target_unit, unit_path)
    i18n_dir = addon / "i18n"
    i18n_dir.mkdir(parents=True, exist_ok=True)
    pot_p = i18n_dir / f"{target_unit}.pot"

    msgids = set(ext.extract_static_msgids(addon))
    if pot_p.is_file():
        msgids |= {str(e["msgid"]) for e in ext.parse_gettext_entries(pot_p.read_text(encoding="utf-8", errors="replace"))[0] if e["msgid"]}
    msgids |= _diff_msgids(root, target_unit, task_id)

    pot_body = ext.normalize_pot("".join(f"msgid {ext._quote_po(m)}\nmsgstr \"\"\n\n" for m in sorted(msgids)))
    pot_p.write_text(pot_body, encoding="utf-8", newline="\n")

    cfg_locs = locales or chk._resolve_locales_and_unit(root, {"target_unit": target_unit})[1]
    updated_pos: list[str] = []
    for lang in cfg_locs:
        po_name = chk.resolve_po_filename(root, lang)
        po_p = (i18n_dir / f"{lang}.po") if (i18n_dir / f"{lang}.po").is_file() else (i18n_dir / po_name)
        old = po_p.read_text(encoding="utf-8", errors="replace") if po_p.is_file() else ""
        po_p.write_text(_merge_po_text(old, sorted(msgids)), encoding="utf-8", newline="\n")
        updated_pos.append(po_p.name)
    return {"status": "SYNCED", "pot_path": pot_p.as_posix(), "msgids": len(msgids), "updated_pos": updated_pos}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="odoo-harness i18n")
    sub = parser.add_subparsers(dest="action", required=True)
    p_s = sub.add_parser("sync", help="Merge missing msgids into .pot and .po")
    p_s.add_argument("target_unit", help="Target Odoo module name")
    p_s.add_argument("--repo-root", type=Path, default=Path("."))
    p_s.add_argument("--unit-path", type=Path, default=None)
    p_s.add_argument("--tid", "--task-id", dest="task_id", default=None, help="Read only this task's i18n_pot_diff.txt")
    p_s.add_argument("--locales", default=None, help="Comma-separated locales")
    p_s.add_argument("--json", dest="json_output", action="store_true")
    args = parser.parse_args(argv)
    locs = [x.strip() for x in args.locales.split(",") if x.strip()] if args.locales else None
    out = sync_i18n(args.repo_root, args.target_unit, unit_path=args.unit_path, locales=locs, task_id=args.task_id)
    if args.json_output:
        print(json.dumps(out, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
