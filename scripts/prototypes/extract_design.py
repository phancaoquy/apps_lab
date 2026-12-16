"""Prototype AADR-02 two-layer deterministic design extractor for Odoo 01_base/.

Layer 1: Extracts SCSS variables and form group defaults from 01_base/ once per
Odoo series/edition into a canonical base cache JSON.
Layer 2: Materializes a module's first-time UI contract (`xml_layout_spec.json`
or `design_tokens.json`) from that base cache + optional OpenDesign overrides.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

SCSS_VAR_RE = re.compile(
    r"^\s*(\$o-[a-zA-Z0-9_-]+)\s*:\s*(.+?)\s*(?:!default)?\s*;\s*(?://.*)?$"
)
MAX_COLS_RE = re.compile(r"\bmaxCols\s*:\s*(\d+)")
VAR_REF_RE = re.compile(r"^\$o-[a-zA-Z0-9_-]+$")
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")

SCSS_REL_PATHS = (
    "addons/web/static/src/scss/pre_variables.scss",
    "addons/web/static/src/scss/primary_variables.scss",
    "addons/web/static/src/scss/secondary_variables.scss",
)
FORM_GROUP_REL = "addons/web/static/src/views/form/form_group/form_group.js"

XML_RULES = [f"XML-LAYOUT-{i:03d}" for i in range(1, 11)]
SCSS_RULES = [f"SCSS-STD-{i:03d}" for i in range(1, 6)]

BRAND_KEYS = {
    "$o-brand-odoo",
    "$o-brand-primary",
    "$o-brand-secondary",
    "$o-brand-lightsecondary",
    "$o-community-color",
    "$o-enterprise-color",
    "$o-enterprise-action-color",
    "$o-action",
}
SEMANTIC_KEYS = {"$o-success", "$o-info", "$o-warning", "$o-danger"}


def _canonical_dumps(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _source_digest(files: list[tuple[str, bytes]]) -> str:
    hasher = hashlib.sha256()
    for rel, raw in sorted(files, key=lambda item: item[0]):
        normalized = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        hasher.update(rel.encode("utf-8"))
        hasher.update(b"\x00")
        hasher.update(normalized)
        hasher.update(b"\x00")
    return hasher.hexdigest()


def _detect_series(base_dir: Path) -> str:
    release_py = base_dir / "odoo" / "release.py"
    if release_py.is_file():
        text = release_py.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"version_info\s*=\s*\(\s*(\d+)\s*,\s*(\d+)", text)
        if m:
            return f"{m.group(1)}.{m.group(2)}"
    return "19.0"


def _strip_inline_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif (
            ch == "/"
            and not in_single
            and not in_double
            and line[idx : idx + 2] == "//"
        ):
            return line[:idx]
    return line


def _parse_scss_vars(text: str, rel: str) -> dict[str, dict[str, str | None]]:
    """Parse single-line `$o-*` variable assignments from SCSS source."""
    parsed: dict[str, dict[str, str | None]] = {}
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        clean = _strip_inline_comment(raw_line).strip()
        m = SCSS_VAR_RE.match(clean)
        if not m:
            continue
        name, val = m.group(1), m.group(2).strip()
        if val.endswith("!default"):
            val = val[: -len("!default")].strip()
        parsed[name] = {
            "raw": val,
            "resolved": None,
            "source": f"{rel}:{lineno}",
        }
    return parsed


def _resolve_aliases(tokens: dict[str, dict[str, str | None]]) -> None:
    """Resolve direct `$o-*` alias chains without guessing CSS calls."""
    for name, meta in tokens.items():
        cur = meta["raw"]
        seen: set[str] = {name}
        while cur and VAR_REF_RE.match(cur):
            if cur in seen or cur not in tokens:
                break
            seen.add(cur)
            cur = tokens[cur]["raw"]
        if (
            cur
            and not VAR_REF_RE.match(cur)
            and (
                HEX_COLOR_RE.match(cur)
                or re.match(r"^-?\d+(?:\.\d+)?(?:px|rem|em|vh|ch|%)?$", cur)
            )
        ):
            meta["resolved"] = cur


def _classify_token(name: str, raw: str) -> str:
    if name in BRAND_KEYS:
        return "brand"
    if name in SEMANTIC_KEYS:
        return "semantic"
    if (
        "gray" in name
        or "white" in name
        or "black" in name
        or "color" in name
        or "bg" in name
    ):
        return "color"
    if "font" in name or "line-height" in name:
        return "typography"
    if "padding" in name or "spacer" in name or "spacing" in name or "margin" in name:
        return "spacing"
    if "radius" in name:
        return "radius"
    if any(k in name for k in ("width", "height", "modal", "statusbar", "sheet")):
        return "layout"
    return "other" if not HEX_COLOR_RE.match(raw) else "color"


def extract_base_design(repo_root: Path, edition: str = "community") -> dict[str, Any]:
    """Extract Layer 1 base design cache from `01_base/`."""
    base_dir = repo_root / "01_base" / "community"
    if not base_dir.is_dir():
        raise FileNotFoundError(f"Missing read-only base directory: {base_dir}")

    series = _detect_series(base_dir)
    source_blobs: list[tuple[str, bytes]] = []
    tokens: dict[str, dict[str, str | None]] = {}

    for rel in SCSS_REL_PATHS:
        path = base_dir / rel
        if not path.is_file():
            continue
        raw = path.read_bytes()
        posix_rel = f"01_base/community/{rel}"
        source_blobs.append((posix_rel, raw))
        tokens.update(
            _parse_scss_vars(raw.decode("utf-8", errors="replace"), posix_rel)
        )

    if edition == "enterprise" and "$o-enterprise-color" in tokens:
        tokens["$o-brand-odoo"]["raw"] = "$o-enterprise-color"
        tokens["$o-brand-primary"]["raw"] = "$o-enterprise-color"

    _resolve_aliases(tokens)
    for name, meta in tokens.items():
        meta["category"] = _classify_token(name, meta["raw"] or "")

    form_group_path = base_dir / FORM_GROUP_REL
    max_cols = 2
    if form_group_path.is_file():
        fg_raw = form_group_path.read_bytes()
        source_blobs.append((f"01_base/community/{FORM_GROUP_REL}", fg_raw))
        m = MAX_COLS_RE.search(fg_raw.decode("utf-8", errors="replace"))
        if m:
            max_cols = int(m.group(1))

    return {
        "schema_version": 1,
        "odoo_version": series,
        "edition": edition,
        "source_sha256": _source_digest(source_blobs),
        "layout_defaults": {
            "form_outer_group_max_cols": max_cols,
            "form_sheet_min_width": (tokens.get("$o-form-sheet-min-width") or {}).get(
                "resolved"
            )
            or "990px",
            "spacer": (tokens.get("$o-spacer") or {}).get("resolved") or "16px",
            "statusbar_height": (tokens.get("$o-statusbar-height") or {}).get(
                "resolved"
            )
            or "33px",
        },
        "scss_tokens": tokens,
    }


def _select_tokens(base: dict[str, Any], categories: set[str]) -> dict[str, Any]:
    return {
        name: {
            "value": meta["resolved"] or meta["raw"],
            "raw": meta["raw"],
            "source": meta["source"],
        }
        for name, meta in sorted(base["scss_tokens"].items())
        if meta.get("category") in categories
    }


def build_module_contract(
    base: dict[str, Any],
    module: str,
    ui_tier: str,
    opendesign_path: Path | None = None,
) -> dict[str, Any]:
    """Build Layer 2 per-module UI contract (`xml_layout_spec` or `design_tokens`)."""
    if ui_tier == "xml_only":
        return {
            "schema_version": 1,
            "module": module,
            "ui_tier": "xml_only",
            "odoo_version": base["odoo_version"],
            "edition": base["edition"],
            "base_source_sha256": base["source_sha256"],
            "approval_lock_sha256": None,
            "forbid_assets": [
                ".scss",
                ".css",
                "inline style",
                "static/src/**/*.js",
                "js_class",
            ],
            "form_grid": {
                "max_cols": base["layout_defaults"]["form_outer_group_max_cols"],
                "max_fields_per_col": 6,
                "sheet_min_width": base["layout_defaults"]["form_sheet_min_width"],
            },
            "rules": XML_RULES,
        }

    opendesign_sha = None
    opendesign_overrides: dict[str, Any] = {}
    if opendesign_path is not None:
        raw_od = opendesign_path.read_bytes()
        opendesign_sha = _sha256_bytes(raw_od)
        loaded = json.loads(raw_od.decode("utf-8"))
        if isinstance(loaded, dict):
            opendesign_overrides = loaded

    return {
        "schema_version": 1,
        "module": module,
        "ui_tier": "owl_scss",
        "odoo_version": base["odoo_version"],
        "edition": base["edition"],
        "base_source_sha256": base["source_sha256"],
        "opendesign_sha256": opendesign_sha,
        "approval_lock_sha256": None,
        "tokens": {
            "brand": _select_tokens(base, {"brand"}),
            "semantic": _select_tokens(base, {"semantic"}),
            "typography": _select_tokens(base, {"typography"}),
            "spacing": _select_tokens(base, {"spacing"}),
            "radius": _select_tokens(base, {"radius"}),
            "layout": _select_tokens(base, {"layout"}),
            "opendesign_overrides": opendesign_overrides,
        },
        "quantitative_gates": {
            "wcag_level": "AA",
            "cls_max": 0.1,
            "p95_scroll_frame_ms_max": 16.6,
            "inp_ms_max": 200,
        },
        "scss_rules": SCSS_RULES,
        "xml_rules": [r for r in XML_RULES if r != "XML-LAYOUT-010"],
    }


def _write_if_needed(path: Path, content: str, *, force: bool, dry_run: bool) -> str:
    if dry_run:
        return "dry-run"
    if path.exists() and not force:
        return "kept-existing"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    return "written"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Prototype AADR-02 2-layer Odoo design extractor"
    )
    parser.add_argument(
        "--repo-root", type=Path, default=Path(__file__).resolve().parents[2]
    )
    parser.add_argument(
        "--edition", choices=("community", "enterprise"), default="community"
    )
    parser.add_argument(
        "--module", help="Target module name for Layer 2 contract generation"
    )
    parser.add_argument(
        "--ui-tier", choices=("xml_only", "owl_scss"), default="xml_only"
    )
    parser.add_argument(
        "--opendesign", type=Path, help="Optional OpenDesign JSON override"
    )
    parser.add_argument(
        "--out-base", type=Path, help="Override Layer 1 base cache output path"
    )
    parser.add_argument(
        "--out-module", type=Path, help="Override Layer 2 module contract output path"
    )
    parser.add_argument(
        "--force", action="store_true", help="Overwrite existing module contract"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Print JSON output without writing files"
    )
    return parser


def _needs_base_refresh(base_path: Path, new_sha: str, force: bool) -> bool:
    if force:
        return True
    if not base_path.is_file():
        return False
    try:
        existing_sha = json.loads(base_path.read_text(encoding="utf-8")).get(
            "source_sha256"
        )
        return existing_sha != new_sha
    except (OSError, json.JSONDecodeError):
        return True


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for prototype AADR-02 two-layer design extraction."""
    args = _build_parser().parse_args(argv)
    root = args.repo_root.resolve()
    base = extract_base_design(root, edition=args.edition)
    base_rel = Path(
        f"harness/data/odoo_{base['odoo_version']}_{args.edition}_design_base.json"
    )
    base_path = args.out_base or (root / base_rel)
    base_json = _canonical_dumps(base)
    base_force = _needs_base_refresh(base_path, base["source_sha256"], args.force)
    base_status = _write_if_needed(
        base_path, base_json, force=base_force, dry_run=args.dry_run
    )

    if not args.module:
        if args.dry_run:
            sys.stdout.write(base_json)
        else:
            count = len(base["scss_tokens"])
            sys.stdout.write(f"[OK] base={base_path} ({base_status}) tokens={count}\n")
        return 0

    contract = build_module_contract(base, args.module, args.ui_tier, args.opendesign)
    filename = (
        "xml_layout_spec.json" if args.ui_tier == "xml_only" else "design_tokens.json"
    )
    mod_path = args.out_module or (root / "docs" / "02_specs" / args.module / filename)
    mod_json = _canonical_dumps(contract)
    mod_status = _write_if_needed(
        mod_path, mod_json, force=args.force, dry_run=args.dry_run
    )
    if args.dry_run:
        sys.stdout.write(mod_json)
    else:
        sys.stdout.write(
            f"[OK] base={base_path} ({base_status}) module={mod_path} ({mod_status})\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
