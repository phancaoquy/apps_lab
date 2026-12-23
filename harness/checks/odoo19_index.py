"""Odoo version-generic core and workspace metadata index for cross-module validation."""

from __future__ import annotations

import ast
import csv
import functools
import gzip
import json
import re
from pathlib import Path

from lxml import etree

from harness.config import (
    get_base_dir,
    get_effective_edition,
    get_enterprise_dir,
    load_harness_config,
)
from harness.standards.detector import _detect_from_release_py
from harness.standards.loader import DEFAULT_ODOO_VERSION, get_effective_odoo_version

LEGACY_CORE_INDEX_REL = Path("harness/data/odoo19_core_index.json.gz")
LEGACY_ENTERPRISE_INDEX_REL = Path("harness/data/odoo19_enterprise_index.json.gz")


def core_index_rel(version: str) -> Path:
    """Return repo-relative path to compressed Community core index for `version`."""
    return Path(f"harness/data/odoo_{version}_core_index.json.gz")


def enterprise_index_rel(version: str) -> Path:
    """Return repo-relative path to compressed Enterprise index for `version`."""
    return Path(f"harness/data/odoo_{version}_enterprise_index.json.gz")


def resolve_core_index_path(repo_root: Path, version: str | None = None) -> Path | None:
    """Resolve existing compressed Community core index matching `version`."""
    root = repo_root.resolve()
    ver = version or get_effective_odoo_version(root)
    candidates = [root / core_index_rel(ver)]
    if ver == "19.0":
        candidates.append(root / LEGACY_CORE_INDEX_REL)
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


CORE_INDEX_REL = core_index_rel(DEFAULT_ODOO_VERSION)
ENTERPRISE_INDEX_REL = enterprise_index_rel(DEFAULT_ODOO_VERSION)
XML_ID_TAGS = {"record", "template", "menuitem", "act_window", "report"}
BASE_BOOTSTRAP_XML_IDS = (
    "main_company",
    "main_partner",
    "user_root",
    "user_admin",
    "public_user",
    "public_partner",
    "group_user",
    "group_system",
    "group_public",
    "group_portal",
    "group_no_one",
    "group_multi_company",
    "group_multi_currency",
)
MODEL_BASES = {"Model", "TransientModel", "AbstractModel"}
XML_ID_ATTR_RE = re.compile(r"""<(?:record|template|menuitem|act_window|report)\b[^>]*\bid=["']([^"']+)["']""")


def _extract_models_from_py(py_file: Path) -> list[str]:
    """Extract newly defined Odoo model _name strings from a Python file via AST."""
    try:
        tree = ast.parse(py_file.read_text(encoding="utf-8", errors="replace"), filename=str(py_file))
    except SyntaxError:
        return []

    found: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        is_odoo_model = any(
            (isinstance(b, ast.Attribute) and b.attr in MODEL_BASES)
            or (isinstance(b, ast.Name) and b.id in MODEL_BASES)
            for b in node.bases
        )
        if not is_odoo_model:
            continue

        name_val: str | None = None
        inherit_vals: set[str] = set()
        for stmt in node.body:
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
                    if isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                        inherit_vals.add(stmt.value.value)
                    elif isinstance(stmt.value, (ast.List, ast.Tuple)):
                        for elt in stmt.value.elts:
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                inherit_vals.add(elt.value)

        if name_val and name_val not in inherit_vals:
            found.append(name_val)
    return found


def _normalize_xml_id(raw_id: str, module_name: str) -> str | None:
    """Normalize an XML/CSV id declared inside module_name; skip foreign module updates."""
    val = raw_id.strip()
    if not val:
        return None
    if "." in val:
        prefix, local = val.split(".", 1)
        if prefix != module_name:
            return None
        return local
    return val


def _extract_xml_ids_from_xml(xml_file: Path, module_name: str) -> list[str]:
    """Extract declared XML IDs from an Odoo data/view XML file."""
    ids: list[str] = []
    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        tree = etree.parse(str(xml_file), parser=parser)
        for elem in tree.getroot().iter():
            if not isinstance(elem.tag, str) or elem.tag not in XML_ID_TAGS:
                continue
            raw_id = elem.attrib.get("id")
            if raw_id:
                norm = _normalize_xml_id(raw_id, module_name)
                if norm:
                    ids.append(norm)
        return ids
    except (etree.ParseError, OSError, UnicodeDecodeError, ValueError):
        text = xml_file.read_text(encoding="utf-8", errors="replace")
        for match in XML_ID_ATTR_RE.finditer(text):
            norm = _normalize_xml_id(match.group(1), module_name)
            if norm:
                ids.append(norm)
        return ids


def _extract_xml_ids_from_csv(csv_file: Path, module_name: str) -> list[str]:
    """Extract declared record IDs from CSV data/security files."""
    ids: list[str] = []
    try:
        with csv_file.open("r", encoding="utf-8", errors="replace", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or "id" not in reader.fieldnames:
                return ids
            for row in reader:
                raw_id = row.get("id") or ""
                norm = _normalize_xml_id(raw_id, module_name)
                if norm:
                    ids.append(norm)
    except (OSError, UnicodeDecodeError, ValueError, csv.Error):
        return ids
    return ids


def scan_addon_metadata(addon_dir: Path) -> dict[str, list[str]]:
    """Scan a single addon directory for depends, defined models, and XML IDs."""
    module_name = addon_dir.name
    manifest_path = addon_dir / "__manifest__.py"
    depends: list[str] = []
    try:
        manifest = ast.literal_eval(manifest_path.read_text(encoding="utf-8"))
        if isinstance(manifest, dict):
            raw_deps = manifest.get("depends") or []
            if isinstance(raw_deps, (list, tuple)):
                depends = [d for d in raw_deps if isinstance(d, str) and d.strip()]
    except (SyntaxError, ValueError, TypeError, OSError):
        depends = []

    models_set: set[str] = set()
    xml_ids_set: set[str] = set()

    for py_file in addon_dir.rglob("*.py"):
        rel_parts = py_file.relative_to(addon_dir).parts
        if "tests" in rel_parts or "static" in rel_parts or py_file.name == "__manifest__.py":
            continue
        for model_name in _extract_models_from_py(py_file):
            models_set.add(model_name)
            xml_ids_set.add(f"model_{model_name.replace('.', '_')}")

    for xml_file in addon_dir.rglob("*.xml"):
        rel_parts = xml_file.relative_to(addon_dir).parts
        if "tests" in rel_parts or "static" in rel_parts:
            continue
        xml_ids_set.update(_extract_xml_ids_from_xml(xml_file, module_name))

    for csv_file in addon_dir.rglob("*.csv"):
        rel_parts = csv_file.relative_to(addon_dir).parts
        if "tests" in rel_parts or "static" in rel_parts:
            continue
        xml_ids_set.update(_extract_xml_ids_from_csv(csv_file, module_name))

    if module_name == "base":
        xml_ids_set.update(BASE_BOOTSTRAP_XML_IDS)

    return {
        "depends": sorted(set(depends)),
        "models": sorted(models_set),
        "xml_ids": sorted(xml_ids_set),
    }


def _scan_base_tree(base_dir: Path) -> dict[str, dict[str, list[str]]]:
    """Scan upstream 01_base/odoo/addons and 01_base/addons."""
    modules: dict[str, dict[str, list[str]]] = {}
    for addons_root in (base_dir / "odoo" / "addons", base_dir / "addons"):
        if not addons_root.is_dir():
            continue
        for manifest_path in sorted(addons_root.glob("*/__manifest__.py")):
            addon_dir = manifest_path.parent
            modules[addon_dir.name] = scan_addon_metadata(addon_dir)
    return dict(sorted(modules.items()))


def _scan_enterprise_tree(enterprise_dir: Path) -> dict[str, dict[str, list[str]]]:
    """Scan optional 01_enterprise/ (either root addons or addons/ subdir)."""
    modules: dict[str, dict[str, list[str]]] = {}
    candidates = [enterprise_dir, enterprise_dir / "addons"]
    for addons_root in candidates:
        if not addons_root.is_dir():
            continue
        for manifest_path in sorted(addons_root.glob("*/__manifest__.py")):
            addon_dir = manifest_path.parent
            modules[addon_dir.name] = scan_addon_metadata(addon_dir)
    return dict(sorted(modules.items()))


def build_core_index(repo_root: Path) -> tuple[Path, int]:
    """Build compressed Odoo core index (and optional Enterprise index) from 01_base."""
    root = repo_root.resolve()
    cfg = load_harness_config(root)
    base_dir = get_base_dir(root, cfg)
    if not (base_dir / "odoo" / "release.py").is_file():
        raise FileNotFoundError(f"Odoo base directory not found at {base_dir}")

    detected_ver, _ = _detect_from_release_py(base_dir)
    ver = detected_ver or get_effective_odoo_version(root, cfg)

    modules = _scan_base_tree(base_dir)
    out_path = root / core_index_rel(ver)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(modules, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    out_path.write_bytes(gzip.compress(payload.encode("utf-8"), compresslevel=9, mtime=0))
    if ver == "19.0":
        legacy_out = root / LEGACY_CORE_INDEX_REL
        if legacy_out.is_file() and legacy_out != out_path:
            legacy_out.unlink()

    ent_dir = get_enterprise_dir(root, cfg)
    if ent_dir.is_dir():
        ent_modules = _scan_enterprise_tree(ent_dir)
        ent_out = root / enterprise_index_rel(ver)
        ent_payload = json.dumps(ent_modules, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
        ent_out.write_bytes(gzip.compress(ent_payload.encode("utf-8"), compresslevel=9, mtime=0))
        if ver == "19.0":
            legacy_ent = root / LEGACY_ENTERPRISE_INDEX_REL
            if legacy_ent.is_file() and legacy_ent != ent_out:
                legacy_ent.unlink()

    _load_core_index_cached.cache_clear()
    return out_path, len(modules)


@functools.lru_cache(maxsize=4)
def _load_core_index_cached(index_path_str: str, mtime_ns: int) -> dict[str, dict[str, list[str]]]:
    """Load and cache compressed core index from disk."""
    with gzip.open(index_path_str, "rt", encoding="utf-8") as gz:
        data = json.load(gz)
    return data if isinstance(data, dict) else {}


def _load_ce_index(root: Path) -> dict[str, dict[str, list[str]]] | None:
    """Load upstream Odoo Community index matching active version without custom addons."""
    cfg = load_harness_config(root)
    ver = get_effective_odoo_version(root, cfg)
    candidates = [root / core_index_rel(ver)]
    if ver == "19.0":
        candidates.append(root / LEGACY_CORE_INDEX_REL)
    for index_path in candidates:
        if index_path.is_file():
            stat = index_path.stat()
            return dict(_load_core_index_cached(str(index_path), stat.st_mtime_ns))

    base_dir = get_base_dir(root, cfg)
    if (base_dir / "odoo" / "release.py").is_file():
        return _scan_base_tree(base_dir)

    pkg_root = Path(__file__).resolve().parents[2]
    pkg_candidates = [pkg_root / core_index_rel(ver)]
    if ver == "19.0":
        pkg_candidates.append(pkg_root / LEGACY_CORE_INDEX_REL)
    for package_index in pkg_candidates:
        if package_index.is_file():
            stat = package_index.stat()
            return dict(_load_core_index_cached(str(package_index), stat.st_mtime_ns))
    return None


def _load_ee_index(root: Path) -> dict[str, dict[str, list[str]]]:
    """Load upstream Odoo Enterprise index matching active version if present."""
    cfg = load_harness_config(root)
    ver = get_effective_odoo_version(root, cfg)
    candidates = [root / enterprise_index_rel(ver)]
    if ver == "19.0":
        candidates.append(root / LEGACY_ENTERPRISE_INDEX_REL)
    for ent_index_path in candidates:
        if ent_index_path.is_file():
            stat = ent_index_path.stat()
            return dict(_load_core_index_cached(str(ent_index_path), stat.st_mtime_ns))

    ent_dir = get_enterprise_dir(root, cfg)
    if ent_dir.is_dir():
        return _scan_enterprise_tree(ent_dir)

    pkg_root = Path(__file__).resolve().parents[2]
    pkg_candidates = [pkg_root / enterprise_index_rel(ver)]
    if ver == "19.0":
        pkg_candidates.append(pkg_root / LEGACY_ENTERPRISE_INDEX_REL)
    for package_ent_index in pkg_candidates:
        if package_ent_index.is_file():
            stat = package_ent_index.stat()
            return dict(_load_core_index_cached(str(package_ent_index), stat.st_mtime_ns))
    return {}


def load_upstream_core_index(repo_root: Path) -> dict[str, dict[str, list[str]]]:
    """Load upstream Odoo Community + Enterprise index without 02_modules/ overlay."""
    root = repo_root.resolve()
    combined = _load_ce_index(root) or {}
    combined.update(_load_ee_index(root))
    return combined


def load_combined_index(
    repo_root: Path,
    extra_addons: tuple[Path, ...] = (),
) -> dict[str, dict[str, list[str]]] | None:
    """Load core index overlaid with live 02_modules/ (and any extra addon paths)."""
    root = repo_root.resolve()
    combined = _load_ce_index(root)
    if combined is None:
        return None

    cfg = load_harness_config(root)
    if get_effective_edition(root, cfg) == "enterprise":
        combined.update(_load_ee_index(root))

    for tier in ("apps", "custom"):
        tier_dir = root / "02_modules" / tier
        if not tier_dir.is_dir():
            continue
        for manifest_path in sorted(tier_dir.glob("*/__manifest__.py")):
            addon_dir = manifest_path.parent
            combined[addon_dir.name] = scan_addon_metadata(addon_dir)

    for extra_dir in extra_addons:
        if (extra_dir / "__manifest__.py").is_file():
            combined[extra_dir.name] = scan_addon_metadata(extra_dir)

    return combined


def transitive_depends(
    module_name: str,
    index: dict[str, dict[str, list[str]]],
) -> set[str]:
    """Compute transitive dependency closure for module_name (always includes self and base)."""
    visited: set[str] = {"base", module_name}
    stack = [module_name]
    while stack:
        current = stack.pop()
        entry = index.get(current)
        if not entry:
            continue
        for dep in entry.get("depends", ()):
            if dep not in visited:
                visited.add(dep)
                stack.append(dep)
    return visited
