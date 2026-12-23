"""CLI `odoo-harness i18n sync <target_unit>` merging missing msgids into .pot and .po."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from harness.core.plugin_loader import load_module_from_path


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


def sync_i18n(
    repo_root: Path,
    target_unit: str,
    *,
    unit_path: Path | None = None,
    locales: list[str] | None = None,
) -> dict[str, Any]:
    """Merge i18n_pot_diff.txt or static AST msgids into .pot and configured .po files."""
    root = repo_root.resolve()
    ext, chk = _load("i18n_extract"), _load("i18n_check")
    addon = (unit_path or (root / "02_modules" / "custom" / target_unit)).resolve()
    i18n_dir = addon / "i18n"
    i18n_dir.mkdir(parents=True, exist_ok=True)
    pot_p = i18n_dir / f"{target_unit}.pot"

    msgids = set(ext.extract_static_msgids(addon))
    if pot_p.is_file():
        msgids |= {str(e["msgid"]) for e in ext.parse_gettext_entries(pot_p.read_text(encoding="utf-8", errors="replace"))[0] if e["msgid"]}
    for diff_p in sorted((root / ".harness" / "runs").glob("*/i18n_pot_diff.txt")):
        for line in diff_p.read_text(encoding="utf-8").splitlines():
            if line.startswith("MISSING_MSGID: "):
                msgids.add(line[len("MISSING_MSGID: ") :])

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
    p_s.add_argument("--locales", default=None, help="Comma-separated locales")
    p_s.add_argument("--json", dest="json_output", action="store_true")
    args = parser.parse_args(argv)
    locs = [x.strip() for x in args.locales.split(",") if x.strip()] if args.locales else None
    out = sync_i18n(args.repo_root, args.target_unit, unit_path=args.unit_path, locales=locs)
    if args.json_output:
        print(json.dumps(out, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
