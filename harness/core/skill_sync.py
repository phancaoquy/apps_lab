"""2-Zone skill SSOT -> gitignored .agents/skills/ projection & manifest engine (SKILL-GOV-001/002)."""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
from pathlib import Path
from typing import Any

from harness.core.plugin_loader import Plugin, load_enabled_plugins

IGNORED_NAMES = frozenset({"__pycache__", ".DS_Store"})


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def clear_readonly(path: Path) -> None:
    """Clear read-only attributes recursively before rmtree/worktree removal on Windows/POSIX."""
    if not path.exists():
        return
    for item in [path, *path.rglob("*")]:
        try:
            mode = item.stat().st_mode
            if not (mode & stat.S_IWRITE):
                os.chmod(item, mode | stat.S_IWRITE)
        except OSError:
            continue


def _set_readonly(path: Path) -> None:
    for item in path.rglob("*"):
        if item.is_file():
            try:
                mode = item.stat().st_mode
                os.chmod(item, mode & ~stat.S_IWUSR & ~stat.S_IWGRP & ~stat.S_IWOTH)
            except OSError:
                continue


def collect_active_skills(
    repo_root: Path,
    plugins: list[Plugin] | None = None,
) -> dict[str, Path]:
    """Collect active {skill_name: skill_dir} from Core SSOT and enabled plugins."""
    root = repo_root.resolve()
    active: dict[str, Path] = {}
    core_dir = root / "harness" / "core" / "skills"
    if core_dir.is_dir():
        for entry in sorted(core_dir.iterdir()):
            if entry.is_dir() and (entry / "SKILL.md").is_file():
                active[entry.name] = entry

    loaded = plugins if plugins is not None else load_enabled_plugins(root)
    for plugin in loaded:
        for rel in plugin.manifest.get("skills", []):
            skill_md = (plugin.plugin_dir / str(rel)).resolve()
            if not skill_md.is_file():
                raise ValueError(f"Plugin {plugin.plugin_id!r} missing declared skill: {rel}")
            skill_dir = skill_md.parent
            if skill_dir.name in active:
                raise ValueError(f"Duplicate active skill name across Core/plugins: {skill_dir.name!r}")
            active[skill_dir.name] = skill_dir
    return dict(sorted(active.items()))


def _tree_hashes(skill_dir: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in sorted(skill_dir.rglob("*")):
        if not item.is_file() or any(part in IGNORED_NAMES for part in item.parts):
            continue
        out[item.relative_to(skill_dir).as_posix()] = _sha256_file(item)
    return out


def _copy_skill_tree(src: Path, dst: Path) -> None:
    if dst.exists():
        clear_readonly(dst)
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))


def write_projected_manifest(skills_dir: Path, out_path: Path) -> str:
    """Write deterministic recursive SHA-256 manifest of projected skills directory."""
    entries: list[str] = []
    if skills_dir.is_dir():
        for item in sorted(skills_dir.rglob("*")):
            if not item.is_file() or any(part in IGNORED_NAMES for part in item.parts):
                continue
            rel = item.relative_to(skills_dir).as_posix()
            entries.append(f"{_sha256_file(item)}  {rel}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(entries) + ("\n" if entries else "")
    out_path.write_text(text, encoding="utf-8", newline="\n")
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def sync_skills(
    repo_root: Path,
    *,
    target_dir: Path | None = None,
    allowed_skills: set[str] | list[str] | None = None,
    read_only: bool = False,
) -> dict[str, Any]:
    """Project Core + enabled plugin skills deterministically into target_dir (.agents/skills/)."""
    root = repo_root.resolve()
    dest = (target_dir or (root / ".agents" / "skills")).resolve()
    dest.mkdir(parents=True, exist_ok=True)

    active = collect_active_skills(root)
    if allowed_skills is not None:
        allow_set = set(allowed_skills)
        missing = allow_set - set(active.keys())
        if missing:
            raise ValueError(f"Unknown allowed_skills requested for stage projection: {sorted(missing)}")
        active = {k: v for k, v in active.items() if k in allow_set}

    added: list[str] = []
    updated: list[str] = []
    removed: list[str] = []
    unchanged: list[str] = []

    existing = {d.name: d for d in sorted(dest.iterdir()) if d.is_dir()}
    for name in sorted(set(existing) - set(active)):
        clear_readonly(existing[name])
        shutil.rmtree(existing[name])
        removed.append(name)

    for name, src_dir in active.items():
        dst_dir = dest / name
        if not dst_dir.exists():
            _copy_skill_tree(src_dir, dst_dir)
            if read_only:
                _set_readonly(dst_dir)
            added.append(name)
        elif _tree_hashes(src_dir) != _tree_hashes(dst_dir):
            _copy_skill_tree(src_dir, dst_dir)
            if read_only:
                _set_readonly(dst_dir)
            updated.append(name)
        else:
            unchanged.append(name)

    changed = len(added) + len(updated) + len(removed)
    return {
        "target_dir": str(dest),
        "projected": sorted(active.keys()),
        "added": added,
        "updated": updated,
        "removed": removed,
        "unchanged": unchanged,
        "changed": changed,
    }
