"""Cross-platform sync & npm installer for the bundled slp-graph Gemini plugin."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

PLUGIN_NAME = "slp-graph"
REPO_PLUGIN_REL = Path("plugins") / PLUGIN_NAME
GEMINI_PLUGINS_REL = Path(".gemini") / "config" / "plugins"
GEMINI_PLUGINS_ENV = "GEMINI_PLUGINS_DIR"
NPM_STAMP_FILENAME = ".slp-sync-npm.sha256"

EXCLUDED_DIR_NAMES = frozenset({"node_modules", ".git", "__pycache__", ".pytest_cache"})
EXCLUDED_FILE_NAMES = frozenset({NPM_STAMP_FILENAME, ".DS_Store", "Thumbs.db"})
EXCLUDED_SUFFIXES = frozenset({".pyc", ".pyo", ".log", ".db", ".db-wal", ".db-shm"})


@dataclass(frozen=True)
class SlpSyncOptions:
    """Options controlling slp-graph directory sync and npm setup."""

    dry_run: bool = False
    skip_npm: bool = False
    force_npm: bool = False
    rebuild_ui: bool = False
    reverse: bool = False


@dataclass(frozen=True)
class SlpSyncReport:
    """Structured outcome of an slp-graph sync operation."""

    ok: bool
    source_dir: str
    target_dir: str
    dry_run: bool
    reverse: bool
    added: list[str]
    updated: list[str]
    unchanged: list[str]
    removed: list[str]
    npm_action: str
    ui_built: bool
    error: str | None = None

    def to_dict(self) -> dict[str, object]:
        """Serialize report to a JSON-friendly dictionary."""
        return asdict(self)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resolve_gemini_plugin_dir(
    explicit: str | Path | None = None,
    *,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    """Resolve Gemini slp-graph plugin path without double-nesting."""
    env_map = os.environ if env is None else env
    raw = str(explicit).strip() if explicit is not None else ""
    if not raw:
        raw = str(env_map.get(GEMINI_PLUGINS_ENV) or "").strip()
    if raw:
        base = Path(raw).expanduser().resolve()
    else:
        base = ((home or Path.home()) / GEMINI_PLUGINS_REL).expanduser().resolve()
    if base.name.casefold() == PLUGIN_NAME:
        return base
    return base / PLUGIN_NAME


def _is_excluded_rel(rel: Path) -> bool:
    if any(part in EXCLUDED_DIR_NAMES for part in rel.parts[:-1]):
        return True
    name = rel.name
    if name in EXCLUDED_FILE_NAMES or name in EXCLUDED_DIR_NAMES:
        return True
    return rel.suffix.casefold() in EXCLUDED_SUFFIXES


def _collect_sync_files(root: Path) -> dict[str, Path]:
    if not root.is_dir():
        return {}
    found: dict[str, Path] = {}
    for entry in sorted(root.rglob("*")):
        if not entry.is_file():
            continue
        rel = entry.relative_to(root)
        if _is_excluded_rel(rel):
            continue
        found[rel.as_posix()] = entry
    return found


def _prune_empty_dirs(root: Path) -> None:
    if not root.is_dir():
        return
    dirs = sorted(
        (p for p in root.rglob("*") if p.is_dir()),
        key=lambda p: len(p.parts),
        reverse=True,
    )
    for directory in dirs:
        rel = directory.relative_to(root)
        if any(part in EXCLUDED_DIR_NAMES for part in rel.parts):
            continue
        try:
            if not any(directory.iterdir()):
                directory.rmdir()
        except OSError:
            continue


def _mirror_tree(
    src_dir: Path,
    dst_dir: Path,
    *,
    dry_run: bool,
) -> tuple[list[str], list[str], list[str], list[str]]:
    src_files = _collect_sync_files(src_dir)
    dst_files = _collect_sync_files(dst_dir)
    added: list[str] = []
    updated: list[str] = []
    unchanged: list[str] = []

    for rel_posix, src_file in src_files.items():
        dst_file = dst_dir / rel_posix
        if rel_posix not in dst_files:
            added.append(rel_posix)
            if not dry_run:
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, dst_file)
            continue
        if _sha256_file(src_file) == _sha256_file(dst_file):
            unchanged.append(rel_posix)
            continue
        updated.append(rel_posix)
        if not dry_run:
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)

    removed = sorted(set(dst_files) - set(src_files))
    if not dry_run and removed:
        for rel_posix in removed:
            (dst_dir / rel_posix).unlink(missing_ok=True)
        _prune_empty_dirs(dst_dir)

    return added, updated, unchanged, removed


def _lockfile_hash(dst_dir: Path) -> tuple[str, bool]:
    lock_file = dst_dir / "package-lock.json"
    if lock_file.is_file():
        return _sha256_file(lock_file), True
    pkg_file = dst_dir / "package.json"
    if pkg_file.is_file():
        return _sha256_file(pkg_file), False
    return "", False


def _run_npm(
    npm_bin: str,
    args: list[str],
    cwd: Path,
) -> str | None:
    proc = subprocess.run(
        [npm_bin, *args],
        cwd=str(cwd),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    if proc.returncode == 0:
        return None
    detail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
    first_lines = " | ".join(line.strip() for line in detail.splitlines()[:5] if line)
    return f"NPM_CMD_FAILED ({' '.join(args)}): {first_lines}"


def _read_stamp(stamp_path: Path) -> str:
    if not stamp_path.is_file():
        return ""
    return stamp_path.read_text(encoding="utf-8").strip()


def _skip_npm_reason(cfg: SlpSyncOptions) -> str | None:
    if cfg.reverse:
        return "skipped_reverse"
    if cfg.dry_run:
        return "skipped_dry_run"
    if cfg.skip_npm:
        return "skipped_flag"
    return None


def _sync_npm_and_ui(
    dst_dir: Path,
    cfg: SlpSyncOptions,
) -> tuple[str, bool, str | None]:
    skip_reason = _skip_npm_reason(cfg)
    if skip_reason is not None:
        return skip_reason, False, None

    lock_hash, has_lock = _lockfile_hash(dst_dir)
    stamp_path = dst_dir / NPM_STAMP_FILENAME
    stored = _read_stamp(stamp_path)
    needs_npm = (
        cfg.force_npm
        or not (dst_dir / "node_modules").is_dir()
        or (bool(lock_hash) and stored != lock_hash)
    )
    needs_ui = cfg.rebuild_ui or not (dst_dir / "ui" / "dist" / "desk.html").is_file()
    if not needs_npm and not needs_ui:
        return "up_to_date", False, None

    npm_bin = shutil.which("npm")
    if not npm_bin:
        return "error", False, "NPM_NOT_FOUND: npm executable not found on PATH"

    npm_action = "up_to_date"
    if needs_npm:
        cmd_arg = "ci" if has_lock else "install"
        err = _run_npm(npm_bin, [cmd_arg], dst_dir)
        if err is not None:
            return "error", False, err
        if lock_hash:
            stamp_path.write_text(lock_hash + "\n", encoding="utf-8", newline="\n")
        npm_action = f"npm_{cmd_arg}"

    ui_built = False
    if needs_ui:
        err = _run_npm(npm_bin, ["run", "build:ui"], dst_dir)
        if err is not None:
            return npm_action, False, err
        ui_built = True

    return npm_action, ui_built, None


def sync_slp_graph(
    repo_root: Path,
    *,
    target_dir: str | Path | None = None,
    opts: SlpSyncOptions | None = None,
) -> SlpSyncReport:
    """Sync slp-graph between repo plugins/slp-graph and Gemini plugins dir."""
    cfg = opts or SlpSyncOptions()
    repo_plugin = repo_root.resolve() / REPO_PLUGIN_REL
    gemini_plugin = resolve_gemini_plugin_dir(target_dir)
    src_dir, dst_dir = (
        (gemini_plugin, repo_plugin) if cfg.reverse else (repo_plugin, gemini_plugin)
    )
    manifest = src_dir / "plugin.json"
    if not manifest.is_file():
        return SlpSyncReport(
            ok=False,
            source_dir=str(src_dir),
            target_dir=str(dst_dir),
            dry_run=cfg.dry_run,
            reverse=cfg.reverse,
            added=[],
            updated=[],
            unchanged=[],
            removed=[],
            npm_action="skipped_missing_source",
            ui_built=False,
            error=f"SLP_SOURCE_NOT_FOUND: missing {manifest}",
        )

    added, updated, unchanged, removed = _mirror_tree(
        src_dir, dst_dir, dry_run=cfg.dry_run
    )
    npm_action, ui_built, err = _sync_npm_and_ui(dst_dir, cfg)
    return SlpSyncReport(
        ok=(err is None),
        source_dir=str(src_dir),
        target_dir=str(dst_dir),
        dry_run=cfg.dry_run,
        reverse=cfg.reverse,
        added=added,
        updated=updated,
        unchanged=unchanged,
        removed=removed,
        npm_action=npm_action,
        ui_built=ui_built,
        error=err,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sync-slp-graph",
        description="Sync slp-graph between apps_lab and Gemini plugins directory",
    )
    parser.add_argument(
        "--repo-root",
        default=None,
        help="Repository root containing plugins/slp-graph (defaults to cwd)",
    )
    parser.add_argument(
        "--target",
        "--gemini-plugins-dir",
        dest="target",
        default=None,
        help="Override Gemini plugins directory or slp-graph plugin path",
    )
    parser.add_argument(
        "--reverse",
        action="store_true",
        help="Sync from Gemini plugins dir back into repo plugins/slp-graph",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview changes only")
    parser.add_argument(
        "--skip-npm",
        action="store_true",
        help="Mirror files without running npm ci/install",
    )
    parser.add_argument(
        "--force-npm",
        action="store_true",
        help="Force npm ci/install even if lockfile stamp matches",
    )
    parser.add_argument(
        "--rebuild-ui",
        action="store_true",
        help="Always run npm run build:ui after syncing",
    )
    parser.add_argument("--json", dest="as_json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for scripts/sync_slp_graph.py."""
    args = _build_parser().parse_args(argv)
    repo_root = Path(args.repo_root).resolve() if args.repo_root else Path.cwd()
    report = sync_slp_graph(
        repo_root,
        target_dir=args.target,
        opts=SlpSyncOptions(
            dry_run=bool(args.dry_run),
            skip_npm=bool(args.skip_npm),
            force_npm=bool(args.force_npm),
            rebuild_ui=bool(args.rebuild_ui),
            reverse=bool(args.reverse),
        ),
    )
    if args.as_json:
        print(json.dumps(report.to_dict(), indent=2))
    elif report.ok:
        tag = "DRY-RUN" if report.dry_run else "OK"
        print(
            f"[{tag}] slp-graph sync target={report.target_dir} "
            f"added={len(report.added)} updated={len(report.updated)} "
            f"unchanged={len(report.unchanged)} removed={len(report.removed)} "
            f"npm={report.npm_action} ui_built={report.ui_built}"
        )
    else:
        print(f"[ERROR] {report.error}", file=sys.stderr)
    return 0 if report.ok else 1


__all__ = [
    "EXCLUDED_DIR_NAMES",
    "EXCLUDED_FILE_NAMES",
    "EXCLUDED_SUFFIXES",
    "GEMINI_PLUGINS_ENV",
    "GEMINI_PLUGINS_REL",
    "NPM_STAMP_FILENAME",
    "PLUGIN_NAME",
    "REPO_PLUGIN_REL",
    "SlpSyncOptions",
    "SlpSyncReport",
    "main",
    "resolve_gemini_plugin_dir",
    "sync_slp_graph",
]
