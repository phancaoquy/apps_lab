"""Odoo SCSS UI rules (SCSS-STD-001..005): naming, vars, placement, !important, nesting depth."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_OE_CLASS_RE = re.compile(r"\.oe_[A-Za-z0-9_-]+")
_KEBAB_O_CLASS_RE = re.compile(r"\.o-[A-Za-z0-9_-]+")
_BAD_SCSS_VAR_RE = re.compile(r"(?<![\w-])\$(?!o-)[a-z][A-Za-z0-9_-]*\s*:")
_BAD_CSS_PROP_RE = re.compile(r"(?<![\w-])--(?!(?:[A-Z][A-Za-z0-9]*-|o-[a-z0-9]+-))[a-z][a-z0-9_-]*\s*:")
_HEX_COLOR_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
_TOKEN_FILE_NAMES = frozenset({"tokens.scss", "variables.scss", "primary_variables.scss", "tokens.css", "variables.css"})
_PRINT_MEDIA_RE = re.compile(r"@(?:media\s+print\b|include\s+media-only\s*\(\s*print\s*\))", re.IGNORECASE)
_IMPORTANT_RE = re.compile(r"!\s*important\b", re.IGNORECASE)


def _v(rule_id: str, rel: str, line: int, message: str) -> dict[str, Any]:
    return {"rule_id": rule_id, "path": rel, "line": max(1, int(line)), "severity": "ERROR", "message": message}


def _strip_scss_comments(line: str) -> str:
    idx = line.find("//")
    return line[:idx] if idx >= 0 else line


def _check_nesting_and_important(lines: list[str], rel: str) -> list[dict[str, Any]]:
    viols: list[dict[str, Any]] = []
    depth = 0
    print_depths: list[int] = []
    for lineno, raw in enumerate(lines, start=1):
        clean = _strip_scss_comments(raw)
        is_print_open = bool(_PRINT_MEDIA_RE.search(clean)) and "{" in clean
        in_print_on_line = bool(print_depths) or is_print_open
        max_line_depth = depth
        for ch in clean:
            if ch == "{":
                depth += 1
                max_line_depth = max(max_line_depth, depth)
                if is_print_open:
                    print_depths.append(depth)
                    is_print_open = False
                    in_print_on_line = True
            elif ch == "}":
                depth = max(0, depth - 1)
                while print_depths and depth < print_depths[-1]:
                    print_depths.pop()
        if _IMPORTANT_RE.search(clean) and not in_print_on_line:
            viols.append(_v("SCSS-STD-004", rel, lineno, "!important is banned outside print media queries"))
        if max_line_depth > 3:
            viols.append(_v("SCSS-STD-005", rel, lineno, f"SCSS nesting depth {max_line_depth} exceeds limit 3"))
    return viols


def scan_scss_file(root: Path, unit_name: str, fpath: Path) -> list[dict[str, Any]]:
    """Enforce SCSS-STD-001..005 on a .scss or .css file inside an Odoo module."""
    try:
        rel = fpath.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        rel = fpath.as_posix()
    if fpath.suffix.lower() not in {".scss", ".css"}:
        return []
    lines = fpath.read_text(encoding="utf-8", errors="replace").splitlines()
    viols: list[dict[str, Any]] = []
    if "/static/src/" not in f"/{rel}":
        viols.append(_v("SCSS-STD-003", rel, 1, "SCSS/CSS files must reside under static/src/"))

    is_token_file = fpath.name.lower() in _TOKEN_FILE_NAMES
    for lineno, raw in enumerate(lines, start=1):
        clean = _strip_scss_comments(raw)
        if _OE_CLASS_RE.search(clean) or _KEBAB_O_CLASS_RE.search(clean):
            viols.append(_v("SCSS-STD-001", rel, lineno, f"Use .o_{unit_name}_* snake_case selectors (ban .oe_*/.o-*)"))
        if _BAD_SCSS_VAR_RE.search(clean) or _BAD_CSS_PROP_RE.search(clean):
            viols.append(_v("SCSS-STD-002", rel, lineno, "Variables must use --<Component>-*, --o-<module>-*, or $o-*"))
        if not is_token_file and _HEX_COLOR_RE.search(clean):
            viols.append(_v("SCSS-STD-002", rel, lineno, "Hardcoded hex colors are banned outside token/variable files"))

    viols.extend(_check_nesting_and_important(lines, rel))
    return viols
