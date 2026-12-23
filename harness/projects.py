"""Multi-project Odoo registry and central harness synchronization."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml

from harness.installer import (
    PROVENANCE_REL,
    InstallOptions,
    _source_commit,
    install_or_update,
)
from harness.standards import detect_project_odoo_version


@dataclass(frozen=True)
class ProjectEntry:
    """Registered external Odoo project managed from the central harness."""

    name: str
    path: str
    version: str = "auto"
    edition: str = "auto"

    def to_dict(self) -> dict[str, str]:
        """Serialize entry for `projects.yaml`."""
        return asdict(self)


@dataclass(frozen=True)
class ProjectStatus:
    """Live inspection state of a registered consumer Odoo repository."""

    name: str
    path: str
    exists: bool
    configured_version: str
    detected_version: str | None
    owl_version: str | None
    edition: str
    installed_commit: str | None
    central_commit: str
    in_sync: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize status entry to JSON-friendly dict."""
        return asdict(self)


@dataclass(frozen=True)
class ProjectSyncResult:
    """Outcome of syncing central harness core into a registered project."""

    name: str
    path: str
    ok: bool
    error: str = ""
    report: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize sync result to JSON-friendly dict."""
        return asdict(self)


def default_registry_path(repo_root: Path) -> Path:
    """Return workspace-local central registry path (`.harness/projects.yaml`)."""
    return repo_root.resolve() / ".harness" / "projects.yaml"


def load_registry(registry_path: Path) -> dict[str, ProjectEntry]:
    """Load registered projects from YAML."""
    if not registry_path.is_file():
        return {}
    raw = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return {}
    projects = raw.get("projects")
    if not isinstance(projects, dict):
        return {}
    entries: dict[str, ProjectEntry] = {}
    for name, item in sorted(projects.items()):
        if not isinstance(item, dict):
            continue
        entries[str(name)] = ProjectEntry(
            name=str(name),
            path=str(item.get("path", "")),
            version=str(item.get("version", "auto")),
            edition=str(item.get("edition", "auto")),
        )
    return entries


def save_registry(registry_path: Path, entries: dict[str, ProjectEntry]) -> None:
    """Persist registered projects cleanly as YAML."""
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "projects": {
            k: {
                "path": entries[k].path,
                "version": entries[k].version,
                "edition": entries[k].edition,
            }
            for k in sorted(entries)
        },
    }
    registry_path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
        newline="\n",
    )


def register_project(
    entry: ProjectEntry,
    *,
    registry_path: Path,
) -> ProjectEntry:
    """Register or update a consumer Odoo repository in `.harness/projects.yaml`."""
    entries = load_registry(registry_path)
    normalized = ProjectEntry(
        name=entry.name.strip(),
        path=str(Path(entry.path).resolve()),
        version=entry.version.strip() or "auto",
        edition=entry.edition.strip() or "auto",
    )
    if not normalized.name:
        raise ValueError("Project name must not be empty.")
    entries[normalized.name] = normalized
    save_registry(registry_path, entries)
    return normalized


def unregister_project(name: str, *, registry_path: Path) -> bool:
    """Remove a project entry from the central registry."""
    entries = load_registry(registry_path)
    if name not in entries:
        return False
    del entries[name]
    save_registry(registry_path, entries)
    return True


def _installed_commit(target_dir: Path) -> str | None:
    prov = target_dir / PROVENANCE_REL
    if not prov.is_file():
        return None
    try:
        data = json.loads(prov.read_text(encoding="utf-8"))
        val = data.get("source_commit")
        return str(val) if val else None
    except (OSError, json.JSONDecodeError):
        return None


def list_projects(
    source_root: Path,
    *,
    registry_path: Path,
) -> list[ProjectStatus]:
    """Inspect health, detected version, and sync state of all registered projects."""
    central_commit = _source_commit(source_root.resolve())
    entries = load_registry(registry_path)
    statuses: list[ProjectStatus] = []
    for entry in entries.values():
        target = Path(entry.path)
        exists = target.is_dir()
        detected_ver: str | None = None
        owl_ver: str | None = None
        edition = entry.edition
        inst_commit: str | None = None
        if exists:
            det = detect_project_odoo_version(target)
            detected_ver = det.version
            owl_ver = det.owl_version
            if edition == "auto":
                edition = det.edition
            inst_commit = _installed_commit(target)
        statuses.append(
            ProjectStatus(
                name=entry.name,
                path=entry.path,
                exists=exists,
                configured_version=entry.version,
                detected_version=detected_ver,
                owl_version=owl_ver,
                edition=edition,
                installed_commit=inst_commit,
                central_commit=central_commit,
                in_sync=(bool(inst_commit) and inst_commit == central_commit),
            )
        )
    return statuses


def sync_projects(
    source_root: Path,
    *,
    names: list[str] | None = None,
    opts: InstallOptions | None = None,
    registry_path: Path,
) -> list[ProjectSyncResult]:
    """Install/update central harness into selected (or all) registered projects."""
    entries = load_registry(registry_path)
    targets = (
        [entries[n] for n in names if n in entries] if names else list(entries.values())
    )
    base_opts = opts or InstallOptions(mode="merge", is_update=True)
    results: list[ProjectSyncResult] = []
    for entry in targets:
        target = Path(entry.path)
        if not target.is_dir() and not base_opts.dry_run:
            results.append(
                ProjectSyncResult(
                    name=entry.name,
                    path=entry.path,
                    ok=False,
                    error=f"Target directory does not exist: {entry.path}",
                )
            )
            continue
        proj_opts = InstallOptions(
            mode=base_opts.mode,
            dry_run=base_opts.dry_run,
            is_update=True,
            odoo_version=entry.version,
            plugins=base_opts.plugins,
        )
        rep = install_or_update(source_root, target, opts=proj_opts)
        results.append(
            ProjectSyncResult(
                name=entry.name,
                path=entry.path,
                ok=rep.ok,
                report=rep.to_dict(),
            )
        )
    return results
