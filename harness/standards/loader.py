"""Versioned standards profile loader and version resolver."""

from __future__ import annotations

import copy
import os
import re
from pathlib import Path
from typing import Any

import yaml

from harness.config import _deep_merge, load_harness_config

DEFAULT_ODOO_VERSION = "19.0"
VERSION_STR_RE = re.compile(r"^\d+\.\d+$")

DEFAULT_STANDARDS_PROFILE: dict[str, Any] = {
    "odoo_version": DEFAULT_ODOO_VERSION,
    "status": "active",
    "owl_version": "2.8",
    "manifest": {
        "version_regex": r"^19\.0\.\d+\.\d+\.\d+$",
        "version_prefix": "19.0.",
        "forbidden_asset_bundles": ["web.assets_qunit"],
        "unit_test_bundle": "web.assets_unit_tests",
    },
    "xml": {
        "forbid_openerp_tag": True,
        "forbid_tree_tag": True,
        "forbid_tree_in_view_mode": True,
        "forbid_attrs_states": True,
        "forbid_t_raw": True,
        "forbid_t_esc": True,
        "require_t_key_in_owl_foreach": True,
        "forbid_cron_numbercall": True,
        "forbid_xml_groups_id": True,
    },
    "python": {
        "forbid_sql_constraints": True,
        "forbid_groups_id": True,
        "forbid_name_get": True,
        "forbid_self_cr": True,
        "forbid_odoo_osv": True,
        "forbid_read_group": True,
        "forbid_route_type_json": True,
        "forbid_check_access_rights": True,
        "forbid_raw_x2many_tuples": True,
        "require_model_create_multi": True,
        "warn_n_plus_one_in_self_loop": True,
    },
    "frontend": {
        "forbid_use_service_rpc": True,
        "forbid_odoo_define": True,
        "forbid_qunit": True,
    },
    "pylint": {
        "valid_odoo_versions": DEFAULT_ODOO_VERSION,
    },
}


def versions_dir(repo_root: Path | None = None) -> Path:
    """Return path to `harness/standards/versions/` in the workspace."""
    root = (repo_root or Path.cwd()).resolve()
    local_dir = root / "harness" / "standards" / "versions"
    if local_dir.is_dir():
        return local_dir
    return Path(__file__).resolve().parent / "versions"


def version_tuple(ver: str) -> tuple[int, ...]:
    """Parse dotted version string like '19.0' into a sortable integer tuple."""
    parts: list[int] = []
    for piece in ver.strip().split("."):
        try:
            parts.append(int(piece))
        except ValueError:
            parts.append(0)
    return tuple(parts) or (0, 0)


def list_available_versions(repo_root: Path | None = None) -> list[str]:
    """Return sorted Odoo major.minor versions under `standards/versions/`."""
    base = versions_dir(repo_root)
    if not base.is_dir():
        return []
    found = [
        p.name for p in base.iterdir() if p.is_dir() and VERSION_STR_RE.match(p.name)
    ]
    return sorted(found, key=version_tuple)


def get_effective_odoo_version(
    repo_root: Path | None = None,
    cfg: dict[str, Any] | None = None,
) -> str:
    """Resolve active Odoo version from env, config.yaml, or project detection."""
    env_ver = os.environ.get("ODOO_VERSION", "").strip()
    if VERSION_STR_RE.match(env_ver):
        return env_ver

    root = (repo_root or Path.cwd()).resolve()
    loaded = cfg if cfg is not None else load_harness_config(root)
    cfg_ver = str(
        loaded.get("plugins", {}).get("odoo_stack", {}).get("version", "auto")
    ).strip()
    if cfg_ver.lower() == "auto":
        from harness.standards.detector import detect_project_odoo_version

        return detect_project_odoo_version(root).version
    if VERSION_STR_RE.match(cfg_ver):
        return cfg_ver
    return DEFAULT_ODOO_VERSION


def _select_nearest_version(target: str, available: list[str]) -> str | None:
    if not available:
        return None
    if target in available:
        return target
    target_key = version_tuple(target)
    lower_or_eq = [v for v in available if version_tuple(v) <= target_key]
    if lower_or_eq:
        return lower_or_eq[-1]
    return available[0]


def _apply_version_defaults(profile: dict[str, Any], ver: str) -> dict[str, Any]:
    out = copy.deepcopy(profile)
    out["odoo_version"] = ver
    manifest = out.setdefault("manifest", {})
    manifest["version_prefix"] = f"{ver}."
    manifest["version_regex"] = rf"^{re.escape(ver)}\.\d+\.\d+\.\d+$"
    pylint = out.setdefault("pylint", {})
    pylint["valid_odoo_versions"] = ver
    return out


def load_standards_profile(
    version: str | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Load the deterministic standards profile for `version` (exact or fallback)."""
    root = (repo_root or Path.cwd()).resolve()
    effective_ver = (version or "").strip()
    if not VERSION_STR_RE.match(effective_ver):
        effective_ver = get_effective_odoo_version(root)

    vdir = versions_dir(root)
    exact_file = vdir / effective_ver / "profile.yaml"
    if exact_file.is_file():
        raw = yaml.safe_load(exact_file.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return _deep_merge(_apply_version_defaults(DEFAULT_STANDARDS_PROFILE, effective_ver), raw)
        return _apply_version_defaults(DEFAULT_STANDARDS_PROFILE, effective_ver)

    nearest = _select_nearest_version(effective_ver, list_available_versions(root))
    base_profile = copy.deepcopy(DEFAULT_STANDARDS_PROFILE)
    if nearest:
        near_file = vdir / nearest / "profile.yaml"
        if near_file.is_file():
            raw = yaml.safe_load(near_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                base_profile = _deep_merge(base_profile, raw)
    return _apply_version_defaults(base_profile, effective_ver)
