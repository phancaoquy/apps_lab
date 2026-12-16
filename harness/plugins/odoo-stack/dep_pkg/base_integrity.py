"""DEP-001 Core RO Integrity (01_base/{community,enterprise}/ & docs/00_raw_inputs/)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path
from typing import Any

from . import (
    canonical_json,
    load_sibling,
    resolve_primary_repo_root,
    sha256_bytes,
    sha256_file,
)


def _scan_tree_manifest(folder: Path, root: Path) -> dict[str, dict[str, Any]]:
    manifest: dict[str, dict[str, Any]] = {}
    if not folder.is_dir():
        return manifest
    for p in sorted(folder.rglob("*"), key=lambda x: x.as_posix()):
        if p.is_file() and "__pycache__" not in p.parts:
            st = p.stat()
            manifest[p.relative_to(root).as_posix()] = {
                "sha256": sha256_file(p),
                "size": st.st_size,
                "mtime_ns": st.st_mtime_ns,
            }
    return manifest


def _git_out(cwd: Path, *args: str) -> tuple[int, str]:
    proc = subprocess.run(["git", *args], cwd=str(cwd), check=False, capture_output=True, text=True, encoding="utf-8")
    return proc.returncode, proc.stdout.strip()


def init_base(repo_root: Path, *, lock_ro: bool = False) -> dict[str, Any]:
    """Create .harness/core_baseline.json for 01_base/{community,enterprise}/ and docs/00_raw_inputs/."""
    root = resolve_primary_repo_root(repo_root)
    payload: dict[str, Any] = {"schema_version": 1, "editions": {}, "raw_inputs": _scan_tree_manifest(root / "docs" / "00_raw_inputs", root)}
    for ed in ("community", "enterprise"):
        ed_dir = root / "01_base" / ed
        if not ed_dir.is_dir():
            continue
        if (ed_dir / ".git").exists():
            rc, head = _git_out(ed_dir, "rev-parse", "HEAD")
            payload["editions"][ed] = {"mode": "git", "pinned_head_sha": head if rc == 0 else ""}
        else:
            files = _scan_tree_manifest(ed_dir, root)
            rel_sha = sha256_bytes(canonical_json(files).encode("utf-8"))
            payload["editions"][ed] = {"mode": "tree", "tree_sha256": rel_sha, "files": files}
        if lock_ro:
            for item in ed_dir.rglob("*"):
                if item.is_file():
                    os.chmod(item, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
    bpath = root / ".harness" / "core_baseline.json"
    bpath.parent.mkdir(parents=True, exist_ok=True)
    bpath.write_text(canonical_json(payload), encoding="utf-8", newline="\n")
    return payload


def _verify_tree_entries(root: Path, folder: Path, baseline_files: dict[str, dict[str, Any]], *, fast_stat: bool) -> list[str]:
    modified: list[str] = []
    if not folder.is_dir():
        return modified
    seen: set[str] = set()
    for p in sorted(folder.rglob("*"), key=lambda x: x.as_posix()):
        if not p.is_file() or "__pycache__" in p.parts:
            continue
        rel = p.relative_to(root).as_posix()
        seen.add(rel)
        exp = baseline_files.get(rel)
        if exp is None:
            modified.append(rel)
            continue
        st = p.stat()
        if fast_stat and st.st_size == exp["size"] and st.st_mtime_ns == exp["mtime_ns"]:
            continue
        if sha256_file(p) != exp["sha256"]:
            modified.append(rel)
    modified.extend(sorted(set(baseline_files) - seen))
    return modified


def check_base_integrity(repo_root: Path, *, fast_stat: bool = False) -> dict[str, Any]:
    """Verify DEP-001 over primary repo 01_base/ and docs/00_raw_inputs/."""
    _ = load_sibling("__init__")
    primary = resolve_primary_repo_root(repo_root)
    bpath = primary / ".harness" / "core_baseline.json"
    modified: list[str] = []
    violations: list[dict[str, Any]] = []
    rel_sha = sha256_file(primary / "01_base" / "community" / "odoo" / "release.py") if (primary / "01_base" / "community" / "odoo" / "release.py").is_file() else "sha256:" + "0" * 64
    ent_dir = primary / "01_base" / "enterprise"
    ent_sha = sha256_file(ent_dir / ".git") if (ent_dir / ".git").is_file() else None

    if bpath.is_file():
        baseline = json.loads(bpath.read_text(encoding="utf-8"))
        for ed, meta in (baseline.get("editions") or {}).items():
            ed_dir = primary / "01_base" / ed
            if meta.get("mode") == "git":
                rc_s, dirty = _git_out(ed_dir, "status", "--porcelain", "--untracked-files=all")
                rc_h, head = _git_out(ed_dir, "rev-parse", "HEAD")
                if rc_s == 0 and dirty:
                    modified.extend(line.strip().split()[-1] for line in dirty.splitlines() if line.strip())
                if rc_h != 0 or head != meta.get("pinned_head_sha"):
                    modified.append(f"01_base/{ed}:HEAD")
            else:
                modified.extend(_verify_tree_entries(primary, ed_dir, meta.get("files") or {}, fast_stat=fast_stat))
        modified.extend(_verify_tree_entries(primary, primary / "docs" / "00_raw_inputs", baseline.get("raw_inputs") or {}, fast_stat=fast_stat))

    for mod_rel in sorted(set(modified)):
        violations.append({"rule_id": "DEP-001", "severity": "ERROR", "path": mod_rel, "message": f"Read-only base/raw input modified or untracked: {mod_rel}"})
    return {
        "violations": violations,
        "core_modified_files": sorted(set(modified)),
        "community_release_sha256": rel_sha,
        "enterprise_enabled": ent_dir.is_dir(),
        "enterprise_sha256": ent_sha,
    }
