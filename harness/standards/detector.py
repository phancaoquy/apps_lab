"""Project Odoo version detector and offline base capability probe."""

from __future__ import annotations

import ast
import re
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from harness.config import (
    get_base_dir,
    get_effective_edition,
    get_enterprise_dir,
    load_harness_config,
)
from harness.standards.loader import DEFAULT_ODOO_VERSION, VERSION_STR_RE

COMPOSE_ODOO_RE = re.compile(
    r"^\s*image\s*:\s*(?:docker\.io/library/)?odoo:(\d+\.\d+)",
    re.MULTILINE,
)
SERIE_RE = re.compile(r"""^\s*serie\s*=\s*["'](\d+\.\d+)["']""", re.MULTILINE)
VERSION_INFO_RE = re.compile(
    r"^\s*version_info\s*=\s*\(\s*(\d+)\s*,\s*(\d+)",
    re.MULTILINE,
)
MANIFEST_SERIE_RE = re.compile(r"^(\d+\.\d+)\.\d+\.\d+\.\d+$")
OWL_VERSION_RE = re.compile(r"""version\s*=\s*["'](\d+\.\d+\.\d+)["']""")


@dataclass(frozen=True)
class VersionDetection:
    """Resolved Odoo/OWL/test runtime metadata and provenance evidence."""

    version: str
    source: str
    owl_version: str | None
    unit_test_framework: str | None
    edition: str
    evidence: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        """Serialize detection outcome to a JSON-friendly dictionary."""
        return asdict(self)


def _detect_from_release_py(base_dir: Path) -> tuple[str | None, str | None]:
    release_file = base_dir / "odoo" / "release.py"
    if not release_file.is_file():
        return None, None
    text = release_file.read_text(encoding="utf-8", errors="ignore")
    serie_m = SERIE_RE.search(text)
    if serie_m:
        return serie_m.group(1), str(release_file)
    info_m = VERSION_INFO_RE.search(text)
    if info_m:
        return f"{info_m.group(1)}.{info_m.group(2)}", str(release_file)
    return None, None


def _detect_from_compose(repo_root: Path) -> tuple[str | None, str | None]:
    for rel in ("docker/docker-compose.yml", "docker-compose.yml"):
        compose_path = repo_root / rel
        if not compose_path.is_file():
            continue
        text = compose_path.read_text(encoding="utf-8", errors="ignore")
        match = COMPOSE_ODOO_RE.search(text)
        if match:
            return match.group(1), rel
    return None, None


def _detect_from_manifests(repo_root: Path) -> tuple[str | None, str | None]:
    counts: Counter[str] = Counter()
    for tier in ("apps", "custom"):
        tier_dir = repo_root / "02_modules" / tier
        if not tier_dir.is_dir():
            continue
        for manifest in sorted(tier_dir.glob("*/__manifest__.py")):
            try:
                parsed = ast.literal_eval(manifest.read_text(encoding="utf-8"))
            except (OSError, SyntaxError, ValueError):
                continue
            if isinstance(parsed, dict):
                match = MANIFEST_SERIE_RE.match(str(parsed.get("version", "")).strip())
                if match:
                    counts[match.group(1)] += 1
    if not counts:
        return None, None
    winner, total = counts.most_common(1)[0]
    return winner, f"02_modules/*/__manifest__.py ({total} addon(s))"


def _detect_owl_and_test_fw(base_dir: Path) -> tuple[str | None, str | None]:
    owl_version: str | None = None
    owl_js = base_dir / "addons" / "web" / "static" / "lib" / "owl" / "owl.js"
    if owl_js.is_file():
        raw_owl = owl_js.read_text(encoding="utf-8", errors="ignore")
        match = OWL_VERSION_RE.search(raw_owl)
        if match:
            owl_version = match.group(1)

    unit_fw: str | None = None
    web_manifest = base_dir / "addons" / "web" / "__manifest__.py"
    if web_manifest.is_file():
        m_text = web_manifest.read_text(encoding="utf-8", errors="ignore")
        if "web.assets_unit_tests" in m_text:
            unit_fw = "hoot"
        elif "web.assets_qunit" in m_text:
            unit_fw = "qunit"
    return owl_version, unit_fw


def _collect_version_candidates(
    root: Path,
    base_dir: Path,
    cfg: dict[str, Any],
) -> tuple[str, str, dict[str, str]]:
    evidence: dict[str, str] = {}
    version: str | None = None
    source = "default"
    probes = (
        ("release_py", "01_base/release.py", _detect_from_release_py(base_dir)),
        ("docker_compose", "", _detect_from_compose(root)),
        ("manifests", "manifests", _detect_from_manifests(root)),
    )
    for key, src_label, (ver, detail) in probes:
        if ver:
            evidence[key] = f"{ver} ({detail})"
            if version is None:
                version = ver
                source = src_label or str(detail)

    cfg_ver = str(
        cfg.get("plugins", {}).get("odoo_stack", {}).get("version", "")
    ).strip()
    if VERSION_STR_RE.match(cfg_ver):
        evidence["config_yaml"] = cfg_ver
        if version is None:
            version = cfg_ver
            source = "harness/config.yaml"
    return version or DEFAULT_ODOO_VERSION, source, evidence


def detect_project_odoo_version(repo_root: Path | None = None) -> VersionDetection:
    """Auto-detect project Odoo version, OWL version, test runner, and edition."""
    root = (repo_root or Path.cwd()).resolve()
    cfg = load_harness_config(root)
    base_dir = get_base_dir(root, cfg)
    ent_dir = get_enterprise_dir(root, cfg)
    edition = get_effective_edition(root, cfg)
    has_ent = any(ent_dir.glob("*/__manifest__.py")) or any(
        (ent_dir / "addons").glob("*/__manifest__.py")
    )
    if edition == "community" and has_ent:
        edition = "enterprise"

    version, source, evidence = _collect_version_candidates(root, base_dir, cfg)
    owl_version, unit_fw = _detect_owl_and_test_fw(base_dir)
    if owl_version:
        evidence["owl_js"] = owl_version
    if unit_fw:
        evidence["unit_test_framework"] = unit_fw

    return VersionDetection(
        version=version,
        source=source,
        owl_version=owl_version,
        unit_test_framework=unit_fw,
        edition=edition,
        evidence=evidence,
    )


def _read_optional(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore") if path.is_file() else ""


def _read_first_existing(paths: list[Path]) -> str:
    return "\n".join(_read_optional(p) for p in paths if p.is_file())


def _probe_python_and_xml(base_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    xml_flags: dict[str, Any] = {}
    py_flags: dict[str, Any] = {}

    cron_txt = _read_optional(
        base_dir / "odoo" / "addons" / "base" / "models" / "ir_cron.py"
    )
    if cron_txt:
        xml_flags["forbid_cron_numbercall"] = "numbercall =" not in cron_txt

    users_txt = _read_optional(
        base_dir / "odoo" / "addons" / "base" / "models" / "res_users.py"
    )
    if users_txt and "group_ids = fields.Many2many" in users_txt:
        renamed = "groups_id = fields.Many2many" not in users_txt
        py_flags["forbid_groups_id"] = renamed
        xml_flags["forbid_xml_groups_id"] = renamed

    orm_dir = base_dir / "odoo" / "orm"
    models_txt = _read_first_existing(
        [orm_dir / "models.py", base_dir / "odoo" / "models.py"]
    )
    table_txt = _read_first_existing(
        [orm_dir / "table_objects.py", base_dir / "odoo" / "models.py"]
    )
    if models_txt:
        py_flags["forbid_sql_constraints"] = "class Constraint" in table_txt
        py_flags["forbid_read_group"] = "formatted_read_group" in models_txt
        py_flags["forbid_check_access_rights"] = "def check_access(" in models_txt
        py_flags["forbid_name_get"] = "def name_get(" not in models_txt
        cr_match = re.search(
            r"(?:@[^\n]+\n\s*)*def _cr\s*\(", models_txt
        )
        py_flags["forbid_self_cr"] = (
            cr_match is None or "@api.deprecated" in cr_match.group(0)
        )

    fields_txt = _read_first_existing(
        [
            orm_dir / "commands.py",
            orm_dir / "domains.py",
            orm_dir / "fields.py",
            base_dir / "odoo" / "fields.py",
        ]
    )
    if fields_txt:
        py_flags["forbid_raw_x2many_tuples"] = "class Command" in fields_txt
        py_flags["forbid_odoo_osv"] = "class Domain" in fields_txt

    http_txt = _read_optional(base_dir / "odoo" / "http.py")
    if http_txt and '"jsonrpc"' in http_txt:
        py_flags["forbid_route_type_json"] = True
    return xml_flags, py_flags


def _probe_frontend_caps(
    base_dir: Path,
) -> tuple[dict[str, Any], dict[str, Any], str | None]:
    fe_flags: dict[str, Any] = {}
    man_flags: dict[str, Any] = {}
    web_manifest = _read_optional(base_dir / "addons" / "web" / "__manifest__.py")
    if web_manifest:
        has_hoot = "web.assets_unit_tests" in web_manifest
        has_qunit = "web.assets_qunit" in web_manifest
        uses_hoot = has_hoot and not has_qunit
        fe_flags["forbid_qunit"] = uses_hoot
        if uses_hoot:
            man_flags["unit_test_bundle"] = "web.assets_unit_tests"
            man_flags["forbidden_asset_bundles"] = ["web.assets_qunit"]
        elif has_qunit:
            man_flags["unit_test_bundle"] = "web.assets_qunit"
            man_flags["forbidden_asset_bundles"] = []

    owl_version, _ = _detect_owl_and_test_fw(base_dir)
    owl_short = ".".join(owl_version.split(".")[:2]) if owl_version else None
    return fe_flags, man_flags, owl_short


def probe_base_capabilities(base_dir: Path) -> dict[str, Any]:
    """Probe Odoo core files under `base_dir` for deterministic rule flags."""
    if not base_dir.is_dir() or not (base_dir / "odoo").is_dir():
        return {}
    xml_flags, py_flags = _probe_python_and_xml(base_dir)
    fe_flags, man_flags, owl_short = _probe_frontend_caps(base_dir)
    out: dict[str, Any] = {}
    for key, val in (
        ("manifest", man_flags),
        ("xml", xml_flags),
        ("python", py_flags),
        ("frontend", fe_flags),
    ):
        if val:
            out[key] = val
    if owl_short:
        out["owl_version"] = owl_short
    return out
