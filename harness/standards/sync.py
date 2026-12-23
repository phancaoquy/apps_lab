"""Automated Odoo + OCA standards reference crawler and deterministic profile sync."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import yaml

from harness.config import _deep_merge, get_base_dir, load_harness_config
from harness.standards.detector import (
    detect_project_odoo_version,
    probe_base_capabilities,
)
from harness.standards.loader import (
    DEFAULT_STANDARDS_PROFILE,
    VERSION_STR_RE,
    list_available_versions,
    load_standards_profile,
)
from harness.standards.primitives.http_fetch import fetch_url_text

_SID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

SOURCE_TEMPLATES: list[tuple[str, str, str]] = [
    (
        "coding_guidelines",
        "Odoo {ver} Coding Guidelines",
        "https://www.odoo.com/documentation/{ver}/contributing/development/coding_guidelines.html",
    ),
    (
        "backend_orm",
        "Odoo {ver} ORM API Reference",
        "https://www.odoo.com/documentation/{ver}/developer/reference/backend/orm.html",
    ),
    (
        "backend_security",
        "Odoo {ver} Security Reference",
        "https://www.odoo.com/documentation/{ver}/developer/reference/backend/security.html",
    ),
    (
        "backend_performance",
        "Odoo {ver} Performance Reference",
        "https://www.odoo.com/documentation/{ver}/developer/reference/backend/performance.html",
    ),
    (
        "backend_testing",
        "Odoo {ver} Testing Reference",
        "https://www.odoo.com/documentation/{ver}/developer/reference/backend/testing.html",
    ),
    (
        "backend_http",
        "Odoo {ver} Web Controllers Reference",
        "https://www.odoo.com/documentation/{ver}/developer/reference/backend/http.html",
    ),
    (
        "backend_actions",
        "Odoo {ver} Actions Reference",
        "https://www.odoo.com/documentation/{ver}/developer/reference/backend/actions.html",
    ),
    (
        "backend_data",
        "Odoo {ver} Data Files Reference",
        "https://www.odoo.com/documentation/{ver}/developer/reference/backend/data.html",
    ),
    (
        "backend_mixins",
        "Odoo {ver} Mixins Reference",
        "https://www.odoo.com/documentation/{ver}/developer/reference/backend/mixins.html",
    ),
    (
        "backend_module",
        "Odoo {ver} Manifest Reference",
        "https://www.odoo.com/documentation/{ver}/developer/reference/backend/module.html",
    ),
    (
        "backend_views",
        "Odoo {ver} View Architectures Reference",
        "https://www.odoo.com/documentation/{ver}/developer/reference/user_interface/view_architectures.html",
    ),
    (
        "backend_reports",
        "Odoo {ver} QWeb Reports Reference",
        "https://www.odoo.com/documentation/{ver}/developer/reference/backend/reports.html",
    ),
    (
        "backend_translations",
        "Odoo {ver} Translating Modules Reference",
        "https://www.odoo.com/documentation/{ver}/developer/howtos/translations.html",
    ),
    (
        "frontend_owl",
        "Odoo {ver} OWL Components Reference",
        "https://www.odoo.com/documentation/{ver}/developer/reference/frontend/owl_components.html",
    ),
    (
        "frontend_qweb",
        "Odoo {ver} QWeb Reference",
        "https://www.odoo.com/documentation/{ver}/developer/reference/frontend/qweb.html",
    ),
    (
        "frontend_assets",
        "Odoo {ver} Assets Reference",
        "https://www.odoo.com/documentation/{ver}/developer/reference/frontend/assets.html",
    ),
    (
        "frontend_testing",
        "Odoo {ver} Frontend Unit Testing Reference",
        "https://www.odoo.com/documentation/{ver}/developer/reference/frontend/unit_testing.html",
    ),
    (
        "oca_contributing",
        "OCA Technical Contributing Guidelines",
        "https://raw.githubusercontent.com/OCA/odoo-community.org/master/website/Contribution/CONTRIBUTING.rst",
    ),
    (
        "oca_readme_template",
        "OCA Module README Template",
        "https://raw.githubusercontent.com/OCA/maintainer-tools/master/template/module/README.rst",
    ),
    (
        "oca_pylint_odoo",
        "OCA pylint-odoo Rules Reference",
        "https://raw.githubusercontent.com/OCA/pylint-odoo/master/README.rst",
    ),
]


class _HtmlToTextParser(HTMLParser):
    """Stdlib HTML-to-text extractor skipping scripts, styles, and navigation chrome."""

    SKIP_TAGS = {"script", "style", "nav", "header", "footer", "noscript", "svg"}

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in self.SKIP_TAGS:
            self._skip_depth += 1
        elif tag.lower() in {
            "p",
            "h1",
            "h2",
            "h3",
            "h4",
            "li",
            "pre",
            "tr",
            "br",
            "div",
        }:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self._chunks.append(data)

    def get_text(self) -> str:
        raw = "".join(self._chunks)
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.splitlines()]
        return "\n".join(ln for ln in lines if ln) + "\n"


@dataclass(frozen=True)
class SyncOptions:
    """Options controlling standards crawling and profile/config synchronization."""

    version: str = "auto"
    offline: bool = False
    crawl: bool = True
    apply: bool = False
    timeout: int = 15


@dataclass(frozen=True)
class CrawlSummary:
    """Result of crawling official Odoo + OCA docs into `versions/<ver>/`."""

    version: str
    offline: bool
    fetched: int
    failed: dict[str, str]
    snapshots: dict[str, str]
    doc_signals: dict[str, bool]

    def to_dict(self) -> dict[str, Any]:
        """Serialize crawl summary to dictionary."""
        return asdict(self)


@dataclass(frozen=True)
class SyncReport:
    """Structured report for `odoo-harness sync-standards`."""

    version: str
    applied: bool
    profile_path: str
    base_capabilities: dict[str, Any]
    crawl: CrawlSummary
    profile_diff: list[dict[str, Any]]
    config_drift: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        """Serialize sync report to dictionary."""
        data = asdict(self)
        data["crawl"] = self.crawl.to_dict()
        return data


def _html_to_text(raw: str) -> str:
    if "<html" not in raw.lower() and "<!doctype" not in raw.lower():
        return raw.strip() + "\n"
    parser = _HtmlToTextParser()
    parser.feed(raw)
    parser.close()
    return parser.get_text()


def default_sources_payload(version: str) -> dict[str, Any]:
    """Generate default `sources.yaml` payload for a given Odoo version."""
    return {
        "odoo_version": version,
        "last_synced_utc": None,
        "sources": [
            {
                "id": sid,
                "title": title.format(ver=version),
                "url": url.format(ver=version),
            }
            for sid, title, url in SOURCE_TEMPLATES
        ],
        "snapshots": {},
    }


def ensure_version_folder(version: str, repo_root: Path) -> Path:
    """Ensure additive `versions/<version>/` exists without deleting others."""
    if not VERSION_STR_RE.match(version):
        raise ValueError(
            f"Invalid Odoo version {version!r}; expected '<major>.<minor>'."
        )

    vroot = repo_root / "harness" / "standards" / "versions" / version
    refs_dir = vroot / "references"
    refs_dir.mkdir(parents=True, exist_ok=True)
    gitkeep = refs_dir / ".gitkeep"
    if not gitkeep.exists():
        gitkeep.write_text("", encoding="utf-8", newline="\n")

    profile_path = vroot / "profile.yaml"
    if not profile_path.is_file():
        profile = load_standards_profile(version, repo_root)
        if version not in list_available_versions(repo_root) and float(version) >= 20.0:
            profile["status"] = "draft"
        profile_path.write_text(
            yaml.safe_dump(profile, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
            newline="\n",
        )

    sources_path = vroot / "sources.yaml"
    if not sources_path.is_file():
        sources_path.write_text(
            yaml.safe_dump(
                default_sources_payload(version), sort_keys=False, allow_unicode=True
            ),
            encoding="utf-8",
            newline="\n",
        )
    return vroot


def _extract_doc_signals(corpus: str) -> dict[str, bool]:
    if not corpus:
        return {}
    return {
        "mentions_models_constraint": "models.Constraint" in corpus,
        "mentions_fields_domain": "fields.Domain" in corpus
        or "odoo.fields.Domain" in corpus,
        "mentions_command_api": "Command." in corpus,
        "mentions_jsonrpc_route": "jsonrpc" in corpus,
        "mentions_hoot": "@odoo/hoot" in corpus or "web.assets_unit_tests" in corpus,
        "mentions_group_ids": "group_ids" in corpus,
        "mentions_list_tag": "<list>" in corpus,
    }


def crawl_standards_references(
    version: str,
    repo_root: Path,
    *,
    opts: SyncOptions | None = None,
    fetcher: Callable[[str, int], str] | None = None,
) -> CrawlSummary:
    """Fetch official Odoo + OCA reference pages into `versions/<ver>/references/`."""
    cfg = opts or SyncOptions(version=version)
    vroot = ensure_version_folder(version, repo_root)
    sources_path = vroot / "sources.yaml"
    data = yaml.safe_load(
        sources_path.read_text(encoding="utf-8")
    ) or default_sources_payload(version)
    existing_snaps = dict(data.get("snapshots") or {})
    if cfg.offline or not cfg.crawl:
        return CrawlSummary(
            version=version,
            offline=True,
            fetched=0,
            failed={},
            snapshots=existing_snaps,
            doc_signals={},
        )

    fetch_fn = fetcher or fetch_url_text
    failed: dict[str, str] = {}
    snapshots = dict(existing_snaps)
    fetched = 0
    corpus_parts: list[str] = []

    for item in data.get("sources") or []:
        sid = str(item.get("id", "")).strip()
        url = str(item.get("url", "")).strip()
        if not sid or not url:
            continue
        ref_dir = (vroot / "references").resolve()
        target = (ref_dir / f"{sid}.txt").resolve()
        if not _SID_RE.match(sid) or target.parent != ref_dir:
            failed[sid] = f"invalid source id {sid!r}"
            continue
        try:
            raw = fetch_fn(url, cfg.timeout)
            text = _html_to_text(raw)
            sha = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
            target.write_text(text, encoding="utf-8", newline="\n")
            snapshots[sid] = sha
            corpus_parts.append(text)
            fetched += 1
        except (OSError, ValueError, RuntimeError) as exc:
            failed[sid] = str(exc)

    data["last_synced_utc"] = datetime.now(UTC).isoformat()
    data["snapshots"] = snapshots
    sources_path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
        newline="\n",
    )
    return CrawlSummary(
        version=version,
        offline=False,
        fetched=fetched,
        failed=failed,
        snapshots=snapshots,
        doc_signals=_extract_doc_signals("\n".join(corpus_parts)),
    )


def _flatten_dict(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for key, val in data.items():
        full = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(val, dict):
            flat.update(_flatten_dict(val, full))
        else:
            flat[full] = val
    return flat


def _compute_profile_diff(
    current: dict[str, Any],
    proposed: dict[str, Any],
    source: str,
) -> list[dict[str, Any]]:
    cur_flat = _flatten_dict(current)
    prop_flat = _flatten_dict(proposed)
    diffs: list[dict[str, Any]] = []
    for key, prop_val in sorted(prop_flat.items()):
        cur_val = cur_flat.get(key)
        if cur_val != prop_val:
            diffs.append(
                {"key": key, "current": cur_val, "proposed": prop_val, "source": source}
            )
    return diffs


def update_pylint_valid_version(repo_root: Path, version: str) -> bool:
    """Update `valid-odoo-versions=<version>` in `.pylintrc-mandatory` and `.pylintrc`."""
    changed = False
    for name in (".pylintrc-mandatory", ".pylintrc"):
        rc_path = repo_root / name
        if not rc_path.is_file():
            continue
        original = rc_path.read_text(encoding="utf-8")
        updated = re.sub(
            r"(?m)^valid-odoo-versions\s*=.*$",
            f"valid-odoo-versions={version}",
            original,
        )
        if updated != original:
            rc_path.write_text(updated, encoding="utf-8", newline="\n")
            changed = True
    return changed


def update_pyproject_odoo_version(repo_root: Path, version: str) -> bool:
    """Update `[tool.odoo-lint] target-version` in `pyproject.toml` when present."""
    pp_path = repo_root / "pyproject.toml"
    if not pp_path.is_file():
        return False
    original = pp_path.read_text(encoding="utf-8")
    updated = re.sub(
        r'(?ms)(\[tool\.odoo-lint\][^\[]*?^\s*target-version\s*=\s*)["\'][^"\']*["\']',
        rf'\g<1>"{version}"',
        original,
        count=1,
    )
    if updated == original:
        return False
    pp_path.write_text(updated, encoding="utf-8", newline="\n")
    return True


def update_config_odoo_version(repo_root: Path, version: str) -> bool:
    """Update `odoo.version` in `harness/config.yaml` when not pinned to `'auto'`."""
    cfg_path = repo_root / "harness" / "config.yaml"
    if not cfg_path.is_file():
        return False
    original = cfg_path.read_text(encoding="utf-8")
    parsed = yaml.safe_load(original)
    if not isinstance(parsed, dict):
        return False
    cur = str(parsed.get("odoo", {}).get("version", "")).strip()
    if cur in {"auto", version}:
        return False
    updated = _replace_odoo_section_version(original, version)
    if updated is None or updated == original:
        return False
    try:
        check = yaml.safe_load(updated)
        new_ver = str(check["odoo"]["version"]).strip()
    except (yaml.YAMLError, KeyError, TypeError):
        return False
    if new_ver != version:
        return False
    cfg_path.write_text(updated, encoding="utf-8", newline="\n")
    return True


def _replace_odoo_section_version(text: str, version: str) -> str | None:
    """Replace `version:` strictly inside the top-level `odoo:` mapping; None when not found."""
    lines = text.splitlines(keepends=True)
    in_odoo = False
    ver_re = re.compile(r'^(\s+version\s*:\s*)["\']?[^"\'\s#]+["\']?')
    for idx, line in enumerate(lines):
        if re.match(r"^odoo\s*:\s*(#.*)?\r?\n?$", line):
            in_odoo = True
            continue
        if in_odoo and line.strip() and not line[0].isspace() and not line.startswith("#"):
            return None
        if in_odoo and ver_re.match(line):
            lines[idx] = ver_re.sub(rf'\g<1>"{version}"', line, count=1)
            return "".join(lines)
    return None


def _check_config_drift(repo_root: Path, version: str) -> list[dict[str, Any]]:
    drift: list[dict[str, Any]] = []
    cfg = load_harness_config(repo_root)
    cfg_ver = str(cfg.get("odoo", {}).get("version", "")).strip()
    if cfg_ver not in {"auto", version}:
        drift.append(
            {
                "file": "harness/config.yaml",
                "key": "odoo.version",
                "current": cfg_ver,
                "expected": version,
            }
        )
    rc_path = repo_root / ".pylintrc-mandatory"
    if rc_path.is_file():
        m = re.search(
            r"(?m)^valid-odoo-versions\s*=\s*(\S+)", rc_path.read_text(encoding="utf-8")
        )
        cur_rc = m.group(1) if m else ""
        if cur_rc != version:
            drift.append(
                {
                    "file": ".pylintrc-mandatory",
                    "key": "valid-odoo-versions",
                    "current": cur_rc,
                    "expected": version,
                }
            )
    return drift


def sync_standards(
    repo_root: Path,
    *,
    options: SyncOptions | None = None,
    fetcher: Callable[[str, int], str] | None = None,
) -> SyncReport:
    """Run version detect, `01_base` probe, doc crawl, and profile/config sync."""
    root = repo_root.resolve()
    opts = options or SyncOptions()
    target_ver = opts.version.strip()
    if not target_ver or target_ver.lower() == "auto":
        target_ver = detect_project_odoo_version(root).version

    vroot = ensure_version_folder(target_ver, root)
    profile_path = vroot / "profile.yaml"
    current_profile = _deep_merge(
        DEFAULT_STANDARDS_PROFILE,
        yaml.safe_load(profile_path.read_text(encoding="utf-8")) or {},
    )

    cfg = load_harness_config(root)
    base_caps = probe_base_capabilities(get_base_dir(root, cfg))
    crawl = crawl_standards_references(target_ver, root, opts=opts, fetcher=fetcher)

    diffs = (
        _compute_profile_diff(current_profile, base_caps, "01_base_probe")
        if base_caps
        else []
    )
    config_drift = _check_config_drift(root, target_ver)

    if opts.apply:
        merged = (
            _deep_merge(current_profile, base_caps) if base_caps else current_profile
        )
        profile_path.write_text(
            yaml.safe_dump(merged, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
            newline="\n",
        )
        update_config_odoo_version(root, target_ver)
        update_pylint_valid_version(root, target_ver)
        update_pyproject_odoo_version(root, target_ver)

    return SyncReport(
        version=target_ver,
        applied=opts.apply,
        profile_path=profile_path.relative_to(root).as_posix(),
        base_capabilities=base_caps,
        crawl=crawl,
        profile_diff=diffs,
        config_drift=config_drift,
    )
