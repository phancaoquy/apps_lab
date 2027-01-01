"""Deterministic installer & 3-way updater for apps_lab Odoo Harness."""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MANIFEST_FILE_REL = Path("scripts") / "harness-install-files.txt"
PROVENANCE_REL = Path(".harness-core") / "manifest.json"
HARNESS_BEGIN = "<!-- HARNESS:BEGIN -->"
HARNESS_END = "<!-- HARNESS:END -->"
CONSUMER_DIRS = (
    "01_base/community",
    "01_base/enterprise",
    "02_modules/apps",
    "02_modules/custom",
    "docs/00_raw_inputs",
    "docs/01_requirements",
    "docs/02_specs",
    "docs/03_adr",
    "docs/04_plans/active",
    "docs/04_plans/completed",
    "docs/05_workflows",
    "docs/06_project",
)


@dataclass(frozen=True)
class InstallOptions:
    """Options controlling harness installation or upgrade behavior."""

    mode: str = "merge"
    dry_run: bool = False
    is_update: bool = False
    odoo_version: str = "auto"
    plugins: tuple[str, ...] | None = None
    sync_slp_graph: bool = False
    gemini_plugins_dir: str | None = None
    skip_slp_npm: bool = False


_GENERIC_DIRS = (
    "docs/00_raw_inputs",
    "docs/01_requirements",
    "docs/02_specs",
    "docs/03_adr",
    "docs/04_plans/active",
    "docs/04_plans/completed",
    "docs/05_workflows",
    "docs/06_project",
)
_ODOO_ONLY_PREFIXES = ("harness/standards/", "harness/data/", "docker/", ".pylintrc")


@dataclass(frozen=True)
class InstallReport:
    """Structured installation or update outcome."""

    ok: bool
    mode: str
    dry_run: bool
    source_commit: str
    target_root: str
    manifest_path: str
    added: list[str]
    updated: list[str]
    unchanged: list[str]
    conflicts: list[str]
    backed_up: list[str]
    detected_version: str = "19.0"
    slp_graph_sync: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, object]:
        """Serialize install/update report to JSON-friendly dictionary."""
        return asdict(self)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _source_commit(source_root: Path) -> str:
    proc = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=str(source_root),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )
    return proc.stdout.strip() if proc.returncode == 0 else "unknown"


def _is_excluded_payload(rel_posix: str) -> bool:
    parts = Path(rel_posix).parts
    is_skill_fixture = rel_posix.startswith(".agents/skills/") and any(
        seg in {"fixtures", "test", "tests"} for seg in parts
    )
    return (
        "__pycache__" in parts
        or "node_modules" in parts
        or rel_posix.endswith((".pyc", ".pyo", ".db", ".db-wal", ".db-shm"))
        or rel_posix.startswith((".harness/", ".harness-core/", ".audit/"))
        or is_skill_fixture
    )


def _resolve_plugins(source_root: Path, requested: tuple[str, ...]) -> list[str]:
    resolved: list[str] = []
    queue = list(requested)
    seen: set[str] = set()
    while queue:
        pid = queue.pop(0).strip()
        if not pid or pid in seen:
            continue
        manifest = source_root / "harness" / "plugins" / pid / "plugin.json"
        if not manifest.is_file():
            raise ValueError(f"Unknown plugin id {pid!r}: missing {manifest}")
        seen.add(pid)
        resolved.append(pid)
        data = json.loads(manifest.read_text(encoding="utf-8"))
        for dep in data.get("depends_on", []):
            if str(dep) not in seen:
                queue.append(str(dep))
    return resolved


def _collect_plugin_files(root: Path, resolved_plugins: list[str] | None) -> list[str]:
    files: list[str] = []
    for pid in resolved_plugins or []:
        p_dir = root / "harness" / "plugins" / pid
        for match in sorted(p_dir.rglob("*")):
            if match.is_file():
                rel = match.resolve().relative_to(root).as_posix()
                if not _is_excluded_payload(rel):
                    files.append(rel)
    return files


def _resolve_effective_plugins(
    source_root: Path,
    plugins: tuple[str, ...] | None,
) -> list[str] | None:
    if plugins is not None:
        return _resolve_plugins(source_root, plugins)
    cfg_path = source_root / "harness" / "config.yaml"
    plugins_dir = source_root / "harness" / "plugins"
    if cfg_path.is_file() and plugins_dir.is_dir():
        import yaml

        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        enabled = raw.get("enabled_plugins") if isinstance(raw, dict) else None
        if isinstance(enabled, list) and enabled:
            return _resolve_plugins(source_root, tuple(str(x) for x in enabled))
    return None


def expand_install_manifest(
    source_root: Path,
    *,
    plugins: tuple[str, ...] | None = None,
) -> list[str]:
    """Expand scripts/harness-install-files.txt (plus optional plugin trees) into sorted posix paths."""
    root = source_root.resolve()
    manifest_file = root / MANIFEST_FILE_REL
    if not manifest_file.is_file():
        raise FileNotFoundError(f"Install manifest not found: {manifest_file}")

    resolved_plugins = _resolve_effective_plugins(root, plugins)
    include_odoo = resolved_plugins is None or "odoo-stack" in resolved_plugins

    selected: set[str] = set()
    for raw in manifest_file.read_text(encoding="utf-8").splitlines():
        entry = raw.strip()
        if not entry or entry.startswith("#"):
            continue
        for match in sorted(root.glob(entry)):
            if not match.is_file():
                continue
            rel = match.resolve().relative_to(root).as_posix()
            if not _is_excluded_payload(rel) and (include_odoo or not rel.startswith(_ODOO_ONLY_PREFIXES)):
                selected.add(rel)
    selected.update(_collect_plugin_files(root, resolved_plugins))
    return sorted(selected)


def _extract_managed_block(text: str) -> str:
    start = text.find(HARNESS_BEGIN)
    end = text.find(HARNESS_END)
    if start == -1 or end == -1 or end < start:
        return text
    return text[start : end + len(HARNESS_END)]


def _merge_agents_md(source_bytes: bytes, target_path: Path) -> bytes:
    """Replace only the HARNESS:BEGIN/END block in existing consumer AGENTS.md."""
    src_text = source_bytes.decode("utf-8", errors="replace").replace("\r\n", "\n")
    if not target_path.is_file():
        return src_text.encode("utf-8")
    dst_text = (
        target_path.read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n")
    )
    block = _extract_managed_block(src_text)
    d_start = dst_text.find(HARNESS_BEGIN)
    d_end = dst_text.find(HARNESS_END)
    if d_start != -1 and d_end != -1 and d_end >= d_start:
        merged = dst_text[:d_start] + block + dst_text[d_end + len(HARNESS_END) :]
    else:
        sep = "\n\n" if dst_text and not dst_text.endswith("\n\n") else ""
        merged = dst_text.rstrip() + sep + block + "\n"
    return merged.encode("utf-8")


def _load_provenance(target_root: Path) -> dict[str, str]:
    prov_file = target_root / PROVENANCE_REL
    if not prov_file.is_file():
        return {}
    try:
        data = json.loads(prov_file.read_text(encoding="utf-8"))
        files = data.get("files", {})
        return (
            {str(k): str(v) for k, v in files.items()}
            if isinstance(files, dict)
            else {}
        )
    except (OSError, json.JSONDecodeError):
        return {}


def _write_bytes_safe(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _seed_missing_project_state(target_root: Path) -> None:
    """Create valid empty consumer state files without taking ownership of them."""
    defaults = {
        "features.json": b'{"schema_version": 1, "features": []}\n',
        "tasks.json": b'{"schema_version": 1, "tasks": []}\n',
        "timeline.jsonl": b"",
    }
    state_dir = target_root / "docs" / "06_project"
    for name, payload in defaults.items():
        path = state_dir / name
        try:
            with path.open("xb") as state_file:
                state_file.write(payload)
        except FileExistsError:
            # Project state belongs to the consumer, even in force mode.
            continue


def _handle_conflict(
    rel: str,
    payloads: tuple[bytes, bytes],
    context: tuple[Path, str, InstallOptions],
    lists: tuple[list[str], list[str], list[str]],
) -> str:
    incoming, current = payloads
    target_root, stamp, opts = context
    updated, conflicts, backed_up = lists
    if opts.mode == "force":
        backup_path = target_root / ".harness-core" / "backups" / stamp / rel
        if not opts.dry_run:
            _write_bytes_safe(backup_path, current)
            _write_bytes_safe(target_root / rel, incoming)
        backed_up.append(rel)
        updated.append(rel)
        return _sha256_bytes(incoming)

    incoming_path = target_root / ".harness-core" / "incoming" / rel
    if not opts.dry_run:
        _write_bytes_safe(incoming_path, incoming)
    conflicts.append(rel)
    return _sha256_bytes(current)


def _apply_entry(
    rel: str,
    roots: tuple[Path, Path],
    state: tuple[dict[str, str], str, InstallOptions],
    buckets: dict[str, list[str]],
) -> tuple[str, str]:
    src_root, dst_root = roots
    prev_files, stamp, opts = state
    src_bytes = (src_root / rel).read_bytes()
    dst_file = dst_root / rel
    if rel == "AGENTS.md":
        incoming = _merge_agents_md(src_bytes, dst_file)
    else:
        incoming = src_bytes
    inc_sha = _sha256_bytes(incoming)

    if not dst_file.is_file():
        if not opts.dry_run:
            _write_bytes_safe(dst_file, incoming)
        buckets["added"].append(rel)
        return rel, inc_sha

    cur_bytes = dst_file.read_bytes()
    cur_sha = _sha256_bytes(cur_bytes)
    if cur_sha == inc_sha:
        buckets["unchanged"].append(rel)
        return rel, inc_sha

    base_sha = prev_files.get(rel)
    if (base_sha is not None and cur_sha == base_sha) or rel == "AGENTS.md":
        if not opts.dry_run:
            _write_bytes_safe(dst_file, incoming)
        buckets["updated"].append(rel)
        return rel, inc_sha

    recorded_sha = _handle_conflict(
        rel,
        (incoming, cur_bytes),
        (dst_root, stamp, opts),
        (buckets["updated"], buckets["conflicts"], buckets["backed_up"]),
    )
    return rel, prev_files.get(rel, recorded_sha)


def _apply_plugin_config_and_skills(dst: Path, resolved_plugins: list[str], manifest: dict[str, str]) -> None:
    import yaml

    cfg_path = dst / "harness" / "config.yaml"
    if cfg_path.is_file():
        cfg_data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        if isinstance(cfg_data, dict):
            cfg_data["enabled_plugins"] = resolved_plugins
            cfg_path.write_text(yaml.safe_dump(cfg_data, sort_keys=False), encoding="utf-8", newline="\n")
            if "harness/config.yaml" in manifest:
                manifest["harness/config.yaml"] = _sha256_bytes(cfg_path.read_bytes())
    if (dst / "harness" / "core" / "skills").is_dir():
        from harness.core.skill_sync import sync_skills

        sync_skills(dst)


_MUTATED_PAYLOAD_RELS = (
    "harness/config.yaml",
    ".pylintrc-mandatory",
    ".pylintrc",
    "pyproject.toml",
)


def _refresh_mutated_manifest(dst: Path, manifest: dict[str, str], conflicts: list[str]) -> None:
    """Record on-disk hashes of files rewritten after copy so later updates see no false drift."""
    for rel in _MUTATED_PAYLOAD_RELS:
        path = dst / rel
        if rel in manifest and rel not in conflicts and path.is_file():
            manifest[rel] = _sha256_bytes(path.read_bytes())


def _finalize_version(dst: Path, cfg: InstallOptions, include_odoo: bool) -> str:
    if not include_odoo:
        return "generic"
    from harness.standards import (
        detect_project_odoo_version,
        update_config_odoo_version,
        update_pylint_valid_version,
        update_pyproject_odoo_version,
    )

    resolved_ver = cfg.odoo_version.strip()
    if not resolved_ver or resolved_ver.lower() == "auto":
        resolved_ver = detect_project_odoo_version(dst).version
    if not cfg.dry_run:
        update_config_odoo_version(dst, resolved_ver)
        update_pylint_valid_version(dst, resolved_ver)
        update_pyproject_odoo_version(dst, resolved_ver)
    return resolved_ver


def _maybe_sync_slp_graph(src: Path, cfg: InstallOptions) -> dict[str, Any] | None:
    if not cfg.sync_slp_graph:
        return None
    if not (src / "plugins" / "slp-graph" / "plugin.json").is_file():
        return None
    from harness.core.slp_plugin_sync import SlpSyncOptions, sync_slp_graph

    report = sync_slp_graph(
        src,
        target_dir=cfg.gemini_plugins_dir,
        opts=SlpSyncOptions(dry_run=cfg.dry_run, skip_npm=cfg.skip_slp_npm),
    )
    return report.to_dict()


def install_or_update(
    source_root: Path,
    target_root: Path,
    *,
    opts: InstallOptions | None = None,
) -> InstallReport:
    """Install or update managed Harness payload into a consumer repository."""
    cfg = opts or InstallOptions()
    if cfg.mode not in {"merge", "force"}:
        raise ValueError(f"Unsupported mode {cfg.mode!r}; expected 'merge' or 'force'.")

    src = source_root.resolve()
    dst = target_root.resolve()
    resolved_plugins = _resolve_effective_plugins(src, cfg.plugins)
    include_odoo = resolved_plugins is None or "odoo-stack" in resolved_plugins
    if not cfg.dry_run:
        dirs = CONSUMER_DIRS if include_odoo else _GENERIC_DIRS
        for rel_dir in dirs:
            (dst / rel_dir).mkdir(parents=True, exist_ok=True)
        _seed_missing_project_state(dst)

    prev_files = _load_provenance(dst)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    buckets: dict[str, list[str]] = {
        "added": [],
        "updated": [],
        "unchanged": [],
        "conflicts": [],
        "backed_up": [],
    }
    new_manifest: dict[str, str] = {}
    for rel in expand_install_manifest(src, plugins=cfg.plugins):
        _, sha = _apply_entry(rel, (src, dst), (prev_files, stamp, cfg), buckets)
        new_manifest[rel] = sha

    commit = _source_commit(src)
    prov_path = dst / PROVENANCE_REL
    resolved_ver = _finalize_version(dst, cfg, include_odoo)

    if not cfg.dry_run:
        if resolved_plugins is not None:
            _apply_plugin_config_and_skills(dst, resolved_plugins, new_manifest)
        _refresh_mutated_manifest(dst, new_manifest, buckets["conflicts"])
        prov_payload: dict[str, Any] = {
            "version": "2.0",
            "odoo_version": resolved_ver,
            "source_commit": commit,
            "updated_at_utc": datetime.now(UTC).isoformat(),
            "files": new_manifest,
        }
        _write_bytes_safe(
            prov_path,
            (json.dumps(prov_payload, indent=2, sort_keys=True) + "\n").encode("utf-8"),
        )

    slp_sync = _maybe_sync_slp_graph(src, cfg)
    slp_ok = True if slp_sync is None else bool(slp_sync.get("ok"))
    return InstallReport(
        ok=(len(buckets["conflicts"]) == 0) and slp_ok,
        mode=cfg.mode,
        dry_run=cfg.dry_run,
        source_commit=commit,
        target_root=str(dst),
        manifest_path=str(prov_path),
        added=buckets["added"],
        updated=buckets["updated"],
        unchanged=buckets["unchanged"],
        conflicts=buckets["conflicts"],
        backed_up=buckets["backed_up"],
        detected_version=resolved_ver,
        slp_graph_sync=slp_sync,
    )
