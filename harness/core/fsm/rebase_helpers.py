"""Conflict rebase helpers and in-memory decisions.jsonl merge for AADR-07:AC-05 recovery."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from harness.core.decisions_store import resolve_decisions_path, sha256_file
from harness.core.fsm.engine import project_stage_skills
from harness.core.fsm.store import StateStore, resolve_harness_dir


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=str(cwd), check=False, capture_output=True, text=True, encoding="utf-8", errors="replace")


def save_stale_patch(worktree: Path, shas: tuple[str, str], target_unit: str, out_path: Path) -> Path:
    """Export B..W diff excluding decisions.jsonl into .harness/runs/<tid>/stale_patch.diff."""
    base_sha, w_sha = shas
    out_path.parent.mkdir(parents=True, exist_ok=True)
    proc = _git(worktree, "diff", base_sha, w_sha, "--", ".", f":!docs/02_specs/{target_unit}/decisions.jsonl")
    out_path.write_text(proc.stdout, encoding="utf-8", newline="\n")
    return out_path


def merge_decisions_in_memory(main_lines: list[str], wt_lines: list[str]) -> tuple[list[dict[str, Any]], bool]:
    """Deterministically merge append-only DEC-YYYY-NNN lines by decision_id; detect conflicting edits."""
    by_id: dict[str, dict[str, Any]] = {}
    for ln in main_lines:
        if ln.strip():
            rec = json.loads(ln)
            by_id[str(rec["decision_id"])] = rec
    for ln in wt_lines:
        if not ln.strip():
            continue
        rec = json.loads(ln)
        did = str(rec["decision_id"])
        if did in by_id and by_id[did] != rec:
            return [], True
        by_id[did] = rec
    merged = [by_id[k] for k in sorted(by_id)]
    return merged, False


def detect_locked_spec_conflict(worktree: Path, base_sha: str, default_branch: str, target_unit: str) -> bool:
    """Return True if default_branch mutated unit BA/spec/golden/ac (excluding decisions.jsonl) since merge-base."""
    mb = _git(worktree, "merge-base", base_sha, default_branch).stdout.strip()
    if not mb:
        return False
    proc = _git(
        worktree,
        "diff",
        "--name-only",
        mb,
        default_branch,
        "--",
        f"docs/01_requirements/{target_unit}.md",
        f"docs/02_specs/{target_unit}",
        f":!docs/02_specs/{target_unit}/decisions.jsonl",
    )
    return bool(proc.stdout.strip())


def rebase_worktree_for_retry(
    repo_root: Path,
    wt: Path,
    task: dict[str, Any],
    default_branch: str = "main",
) -> str:
    """Rebase or re-anchor worktree onto default_branch; route AADR01 on spec conflict else AADR02."""
    unit = str(task["target_unit"])
    tid = str(task["task_id"])
    base_sha = str(task.get("pre_exec_base_sha") or "")
    w_sha = str(task.get("approved_worktree_sha") or "")
    if base_sha and w_sha and (wt / ".git").exists():
        save_stale_patch(wt, (base_sha, w_sha), unit, resolve_harness_dir(repo_root) / "runs" / tid / "stale_patch.diff")

    dec_rel = f"docs/02_specs/{unit}/decisions.jsonl"
    wt_dec_lines = (wt / dec_rel).read_text(encoding="utf-8").splitlines() if (wt / dec_rel).is_file() else []
    main_dec_show = _git(wt, "show", f"{default_branch}:{dec_rel}")
    main_dec_lines = main_dec_show.stdout.splitlines() if main_dec_show.returncode == 0 else []
    merged_decs, dec_conflict = merge_decisions_in_memory(main_dec_lines, wt_dec_lines)
    spec_conflict = bool(base_sha and detect_locked_spec_conflict(wt, base_sha, default_branch, unit))

    store = StateStore.from_repo(repo_root)
    if (wt / ".git").exists():
        _git(wt, "reset", "--hard", default_branch)

    if spec_conflict or dec_conflict:
        for lock_f in (wt / "docs" / "02_specs" / unit).glob("approval_lock.json*"):
            lock_f.unlink()
        store.update_task(tid, pre_exec_base_sha=None, approved_worktree_sha=None, decisions_sha256=None, debug_gate_state=None)
        project_stage_skills(repo_root, wt, tid, "AADR01_WAIT_APPROVAL")
        return "AADR01_WAIT_APPROVAL"

    if merged_decs:
        dec_path = resolve_decisions_path(repo_root, unit, task_id=tid)
        dec_path.parent.mkdir(parents=True, exist_ok=True)
        dec_path.write_text("\n".join(json.dumps(r) for r in merged_decs) + "\n", encoding="utf-8", newline="\n")
        store.update_task(tid, decisions_sha256=sha256_file(dec_path))

    store.update_task(tid, pre_exec_base_sha=None, approved_worktree_sha=None)
    project_stage_skills(repo_root, wt, tid, "AADR04_EXEC_LOOP")
    return "AADR02_DESIGN_GATE"
