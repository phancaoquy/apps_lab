"""Stack-agnostic Core LOC budget guard for commit W (AADR-04:AC-15)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from harness.checks.code_org import count_js_sloc, count_python_sloc
from harness.checks.loc_budget import _classify_diff_path, parse_unified_diff_loc

LIMITS_BY_LIFECYCLE = {"update": 1000, "new": 4000}


def _count_untracked_sloc(root: Path, unit_rel: str) -> tuple[int, list[str]]:
    """Count added SLOC in untracked Python/JS source files under unit_rel."""
    st = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all", "--", unit_rel],
        cwd=str(root),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    added = 0
    files: list[str] = []
    for ln in st.stdout.splitlines():
        if not ln.startswith("?? "):
            continue
        rel = ln[3:].strip().strip('"').replace("\\", "/")
        if _classify_diff_path(rel, {".py", ".js"}) != "source":
            continue
        fpath = root / rel
        if fpath.is_file():
            txt = fpath.read_text(encoding="utf-8", errors="replace")
            added += count_python_sloc(txt) if fpath.suffix == ".py" else count_js_sloc(txt)
            files.append(rel)
    return added, files


def _count_full_tree_sloc(root: Path, unit_rel: str) -> tuple[int, list[str], dict[str, int]]:
    """Count total Python/JS source SLOC across the unit directory tree."""
    added = 0
    files: list[str] = []
    excluded = {"test_or_formal": 0, "generated_or_lock": 0, "non_source": 0}
    unit_dir = root / unit_rel
    for fpath in sorted(unit_dir.rglob("*")) if unit_dir.is_dir() else []:
        if not fpath.is_file():
            continue
        rel = fpath.relative_to(root).as_posix()
        kind = _classify_diff_path(rel, {".py", ".js"})
        if kind != "source":
            excluded[kind] = excluded.get(kind, 0) + 1
            continue
        txt = fpath.read_text(encoding="utf-8", errors="replace")
        added += count_python_sloc(txt) if fpath.suffix == ".py" else count_js_sloc(txt)
        files.append(rel)
    return added, files, excluded


def check_worktree_loc_budget(
    repo_root: Path,
    target_unit_path: str,
    *,
    base_sha: str | None = None,
    lifecycle_mode: str = "update",
) -> dict[str, Any]:
    """Verify AADR-04:AC-15 SLOC cap (update <= 1000 diff SLOC; new <= 4000 source SLOC)."""
    root = repo_root.resolve()
    unit_rel = target_unit_path.strip("/").replace("\\", "/")
    hard_limit = LIMITS_BY_LIFECYCLE.get(lifecycle_mode, 1000)

    if base_sha:
        proc = subprocess.run(
            ["git", "diff", "-U0", base_sha, "--", unit_rel],
            cwd=str(root),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        added_loc, deleted_loc, files_counted, files_excluded = parse_unified_diff_loc(proc.stdout)
        untracked_loc, untracked_files = _count_untracked_sloc(root, unit_rel)
        added_loc += untracked_loc
        files_counted.extend(untracked_files)
    else:
        deleted_loc = 0
        added_loc, files_counted, files_excluded = _count_full_tree_sloc(root, unit_rel)

    ok = added_loc <= hard_limit
    return {
        "lifecycle_mode": lifecycle_mode,
        "status": "PASS" if ok else "FAIL",
        "exit_code": 0 if ok else 1,
        "added_loc": added_loc,
        "deleted_loc": deleted_loc,
        "hard_limit": hard_limit,
        "files_counted": sorted(set(files_counted)),
        "files_excluded": files_excluded,
    }
