"""Collect workspace files and extract searchable symbols."""

from __future__ import annotations

import ast
import os
from pathlib import Path

from harness.config import (
    get_base_dir,
    get_enterprise_dir,
    load_harness_config,
)
from harness.core.adapters.code_search import is_excluded_path
from harness.search_index_pkg.types import (
    ALLOWED_STATIC_SUBDIRS,
    CODE_SUFFIXES,
    DOC_SUFFIXES,
    EXCLUDED_DIRS,
    EXCLUDED_STATIC_SUBDIRS,
    JS_EXPORT_RE,
    JS_OWL_COMPONENT_RE,
    MD_AC_RE,
    MD_ADR_RE,
    MD_HEADING_RE,
    XML_ID_RE,
    IndexedFile,
    SymbolRecord,
)


def _should_prune_dir(
    parent_name: str,
    dir_name: str,
    *,
    skip_data: bool = False,
) -> bool:
    if skip_data and dir_name == "data":
        return True
    if dir_name in EXCLUDED_DIRS and dir_name != "static":
        return True
    return parent_name == "static" and (
        dir_name in EXCLUDED_STATIC_SUBDIRS or dir_name not in ALLOWED_STATIC_SUBDIRS
    )


def _kind_for_code_suffix(suffix: str) -> str:
    return {".py": "py", ".xml": "xml", ".js": "js"}.get(suffix, "csv")


def _walk_addon_tree(
    addon_dir: Path,
    *,
    root: Path,
    scope: str,
    module_name: str,
) -> list[IndexedFile]:
    items: list[IndexedFile] = []
    if not addon_dir.is_dir():
        return items
    skip_l10n_data = scope in {"base", "enterprise"} and module_name.startswith("l10n_")
    for dirpath, dirnames, filenames in os.walk(addon_dir):
        current = Path(dirpath)
        dirnames[:] = sorted(
            d
            for d in dirnames
            if not _should_prune_dir(current.name, d, skip_data=skip_l10n_data)
        )
        for fname in sorted(filenames):
            fpath = current / fname
            suffix = fpath.suffix.lower()
            is_acl = fname == "ir.model.access.csv"
            if suffix not in CODE_SUFFIXES and not is_acl:
                continue
            if fname.endswith((".min.js", ".map", ".po", ".pot")):
                continue
            rel = fpath.resolve().relative_to(root).as_posix()
            if is_excluded_path(rel):
                continue
            items.append(
                IndexedFile(
                    path=fpath,
                    rel_path=rel,
                    scope=scope,
                    kind=_kind_for_code_suffix(suffix),
                    module=module_name,
                )
            )
    return items


def _collect_tier_addons(
    root: Path,
    parent_dir: Path,
    scope: str,
    *,
    ignored_addons: set[str] | None = None,
) -> list[IndexedFile]:
    if not parent_dir.is_dir():
        return []
    skip = ignored_addons or set()
    items: list[IndexedFile] = []
    for sub in sorted(parent_dir.iterdir()):
        if sub.is_dir() and sub.name not in skip and (sub / "__manifest__.py").is_file():
            items.extend(
                _walk_addon_tree(sub, root=root, scope=scope, module_name=sub.name)
            )
    return items


def _collect_doc_files(root: Path) -> list[IndexedFile]:
    items: list[IndexedFile] = []
    candidates: list[tuple[Path, str]] = []
    for fixed in ("AGENTS.md", "CODING_STANDARDS.md"):
        p = root / fixed
        if p.is_file():
            candidates.append((p, "project"))
    for folder, mod_hint in (
        ("docs", "docs"),
        ("specs", "spec"),
        ("project", "project"),
    ):
        base_dir = root / folder
        if not base_dir.is_dir():
            continue
        for p in sorted(base_dir.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in DOC_SUFFIXES:
                continue
            rel = p.resolve().relative_to(root).as_posix()
            if rel.startswith("docs/00_raw_inputs/"):
                continue
            hint = mod_hint
            if folder == "specs" or rel.startswith("docs/02_specs/"):
                hint = p.stem
            elif rel.startswith("docs/06_project/"):
                hint = "project"
            candidates.append((p, hint))
    for p, mod_hint in candidates:
        items.append(
            IndexedFile(
                path=p,
                rel_path=p.resolve().relative_to(root).as_posix(),
                scope="docs",
                kind="doc",
                module=mod_hint,
            )
        )
    return items


def _collect_standards_files(root: Path) -> list[IndexedFile]:
    from harness.standards.loader import get_effective_odoo_version

    ver = get_effective_odoo_version(root)
    ver_dir = root / "harness" / "standards" / "versions" / ver
    if not ver_dir.is_dir():
        return []
    items: list[IndexedFile] = []
    candidates: list[Path] = []
    for fixed in ("profile.yaml", "generated_facts.md"):
        p = ver_dir / fixed
        if p.is_file():
            candidates.append(p)
    ref_dir = ver_dir / "references"
    if ref_dir.is_dir():
        for p in sorted(ref_dir.rglob("*")):
            if p.is_file() and p.suffix.lower() in {".txt", ".md", ".yaml", ".json"}:
                candidates.append(p)
    for p in candidates:
        items.append(
            IndexedFile(
                path=p,
                rel_path=p.resolve().relative_to(root).as_posix(),
                scope="standards",
                kind="doc",
                module=f"odoo-{ver}",
            )
        )
    return items


def _collect_scope_files(root: Path, scopes: tuple[str, ...]) -> list[IndexedFile]:
    items: list[IndexedFile] = []
    cfg = load_harness_config(root)
    ignored = {
        str(x)
        for x in (
            cfg.get("plugins", {}).get("odoo_stack", {}).get("third_party_addons")
            or []
        )
    }
    if "modules" in scopes:
        for tier in ("apps", "custom"):
            tier_ignored = ignored if tier == "apps" else set()
            items.extend(
                _collect_tier_addons(
                    root, root / "02_modules" / tier, "modules", ignored_addons=tier_ignored
                )
            )
    if "docs" in scopes:
        items.extend(_collect_doc_files(root))
    if "standards" in scopes:
        items.extend(_collect_standards_files(root))
    if "base" in scopes:
        base_dir = get_base_dir(root, cfg)
        core_base = base_dir / "odoo" / "addons" / "base"
        items.extend(
            _walk_addon_tree(core_base, root=root, scope="base", module_name="base")
        )
        items.extend(_collect_tier_addons(root, base_dir / "addons", "base"))
    if "enterprise" in scopes:
        ent_dir = get_enterprise_dir(root, cfg)
        items.extend(_collect_tier_addons(root, ent_dir, "enterprise"))
    return items


def _extract_odoo_model_attrs(cls: ast.ClassDef) -> tuple[str | None, list[str]]:
    name_val: str | None = None
    inherits: list[str] = []
    for stmt in cls.body:
        if not isinstance(stmt, ast.Assign):
            continue
        for target in stmt.targets:
            if not isinstance(target, ast.Name):
                continue
            if (
                target.id == "_name"
                and isinstance(stmt.value, ast.Constant)
                and isinstance(stmt.value.value, str)
            ):
                name_val = stmt.value.value
            elif target.id == "_inherit":
                if isinstance(stmt.value, ast.Constant) and isinstance(
                    stmt.value.value, str
                ):
                    inherits.append(stmt.value.value)
                elif isinstance(stmt.value, (ast.List, ast.Tuple)):
                    inherits.extend(
                        elt.value
                        for elt in stmt.value.elts
                        if isinstance(elt, ast.Constant)
                        and isinstance(elt.value, str)
                    )
    return name_val, inherits


def _extract_python_symbols(
    text: str,
    item: IndexedFile,
) -> tuple[str, list[SymbolRecord]]:
    symbols: list[SymbolRecord] = []
    try:
        tree = ast.parse(text, filename=item.rel_path)
    except (SyntaxError, ValueError):
        return Path(item.rel_path).name, symbols

    title = Path(item.rel_path).name
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            symbols.append(SymbolRecord("class", node.name, item.module, node.lineno))
            if title == Path(item.rel_path).name:
                title = f"{node.name} ({item.rel_path})"
            name_val, inherits = _extract_odoo_model_attrs(node)
            if name_val:
                symbols.append(
                    SymbolRecord("model", name_val, item.module, node.lineno, node.name)
                )
            for inh in inherits:
                if inh != name_val:
                    symbols.append(
                        SymbolRecord(
                            "model",
                            inh,
                            item.module,
                            node.lineno,
                            f"inherit:{node.name}",
                        )
                    )
        elif item.scope == "modules" and isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            symbols.append(SymbolRecord("func", node.name, item.module, node.lineno))
    return title, symbols


def _extract_xml_symbols(
    text: str,
    item: IndexedFile,
) -> tuple[str, list[SymbolRecord]]:
    symbols: list[SymbolRecord] = []
    seen: set[str] = set()
    for match in XML_ID_RE.finditer(text):
        raw_id = match.group(2).strip()
        if not raw_id:
            continue
        lineno = text.count("\n", 0, match.start()) + 1
        qual = raw_id if "." in raw_id else f"{item.module}.{raw_id}"
        for sym_name in (qual, raw_id.split(".", 1)[-1]):
            if sym_name not in seen:
                seen.add(sym_name)
                symbols.append(
                    SymbolRecord(
                        "xml_id", sym_name, item.module, lineno, match.group(1)
                    )
                )
    return f"{Path(item.rel_path).name} ({item.module})", symbols


def _extract_js_symbols(
    text: str,
    item: IndexedFile,
) -> tuple[str, list[SymbolRecord]]:
    symbols: list[SymbolRecord] = []
    title = Path(item.rel_path).name
    for match in JS_OWL_COMPONENT_RE.finditer(text):
        lineno = text.count("\n", 0, match.start()) + 1
        comp = match.group(1)
        symbols.append(SymbolRecord("owl_component", comp, item.module, lineno))
        title = f"{comp} ({item.rel_path})"
    for match in JS_EXPORT_RE.finditer(text):
        lineno = text.count("\n", 0, match.start()) + 1
        symbols.append(SymbolRecord("js_export", match.group(1), item.module, lineno))
    return title, symbols


def _extract_doc_symbols(
    text: str,
    item: IndexedFile,
) -> tuple[str, list[SymbolRecord]]:
    symbols: list[SymbolRecord] = []
    heading = MD_HEADING_RE.search(text)
    title = heading.group(1).strip() if heading else Path(item.rel_path).name
    seen: set[tuple[str, str]] = set()
    for pattern, kind in ((MD_AC_RE, "ac"), (MD_ADR_RE, "adr")):
        for match in pattern.finditer(text):
            key = (kind, match.group(1))
            if key in seen:
                continue
            seen.add(key)
            lineno = text.count("\n", 0, match.start()) + 1
            symbols.append(SymbolRecord(kind, match.group(1), item.module, lineno))
    return title, symbols


def _extract_content(item: IndexedFile, text: str) -> tuple[str, list[SymbolRecord]]:
    if item.kind == "py":
        return _extract_python_symbols(text, item)
    if item.kind == "xml":
        return _extract_xml_symbols(text, item)
    if item.kind == "js":
        return _extract_js_symbols(text, item)
    if item.kind == "doc":
        return _extract_doc_symbols(text, item)
    return Path(item.rel_path).name, []
