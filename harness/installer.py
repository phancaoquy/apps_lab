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
        or rel_posix.endswith((".pyc", ".pyo"))
        or rel_posix.startswith((".harness/", ".harness-core/", ".audit/"))
        or is_skill_fixture
    )


def expand_install_manifest(source_root: Path) -> list[str]:
    """Expand scripts/harness-install-files.txt into sorted posix paths."""
    root = source_root.resolve()
    manifest_file = root / MANIFEST_FILE_REL
    if not manifest_file.is_file():
        raise FileNotFoundError(f"Install manifest not found: {manifest_file}")

    selected: set[str] = set()
    for raw in manifest_file.read_text(encoding="utf-8").splitlines():
        entry = raw.strip()
        if not entry or entry.startswith("#"):
            continue
        for match in sorted(root.glob(entry)):
            if not match.is_file():
                continue
            rel = match.resolve().relative_to(root).as_posix()
            if not _is_excluded_payload(rel):
                selected.add(rel)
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


def install_or_update(
    source_root: Path,
    target_root: Path,
    *,
    opts: InstallOptions | None = None,
) -> InstallReport:
    """Install or update managed Harness payload into a consumer Odoo repository."""
    cfg = opts or InstallOptions()
    if cfg.mode not in {"merge", "force"}:
        raise ValueError(f"Unsupported mode {cfg.mode!r}; expected 'merge' or 'force'.")

    src = source_root.resolve()
    dst = target_root.resolve()
    if not cfg.dry_run:
        for rel_dir in CONSUMER_DIRS:
            (dst / rel_dir).mkdir(parents=True, exist_ok=True)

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
    for rel in expand_install_manifest(src):
        _, sha = _apply_entry(rel, (src, dst), (prev_files, stamp, cfg), buckets)
        new_manifest[rel] = sha

    commit = _source_commit(src)
    prov_path = dst / PROVENANCE_REL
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

    return InstallReport(
        ok=(len(buckets["conflicts"]) == 0),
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
    )
