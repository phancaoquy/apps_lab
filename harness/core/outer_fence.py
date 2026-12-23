"""Core AADR-04 Outer Tree-Diff Fence (FENCE-SCOPE-001) and post_commit static_gate sealer."""

from __future__ import annotations

import fnmatch
import json
import subprocess
from pathlib import Path
from typing import Any

from harness.core.checks.anti_gaming import check_unit_anti_gaming
from harness.core.checks.loc_budget import check_worktree_loc_budget
from harness.core.fsm.store import resolve_harness_dir
from harness.core.plugin_loader import (
    load_enabled_plugins,
    load_module_from_path,
    ordered_handlers,
)
from harness.core.validate_contract import load_schema_registry, validate_artifact

_CORE_FORBIDDEN_FALLBACK = (
    ".git/**",
    ".harness/**",
    ".github/**",
    ".agents/hooks.json",
    ".agents/skills/**",
    "HARNESS_LOCK.sha256",
    "**/tests/golden/**",
    "**/tests/ac/**",
    "**/approval_lock.json*",
    "**/decisions.jsonl",
)


def _norm(path_str: str) -> str:
    return path_str.strip().replace("\\", "/").strip("/")


def _load_forbidden_globs(root: Path) -> list[str]:
    globs = list(_CORE_FORBIDDEN_FALLBACK)
    cfg_path = root / "harness" / "config.yaml"
    if not cfg_path.is_file():
        return globs
    try:
        import yaml

        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        hitl_extra = (raw.get("hitl") or {}).get("agent_forbidden_writes") or []
        legacy_extra = (raw.get("aadr") or {}).get("agent_forbidden_writes") or []
        globs.extend(str(g) for g in (*hitl_extra, *legacy_extra) if isinstance(g, str))
        if (root / "harness" / "plugins").is_dir():
            for plugin in load_enabled_plugins(root):
                globs.extend(str(g) for g in plugin.manifest.get("forbidden_writes", []) if isinstance(g, str))
    except (OSError, ValueError):
        return sorted(set(globs))
    return sorted(set(globs))


def _matches_any(rel_posix: str, patterns: list[str]) -> bool:
    rel_l = rel_posix.lower()
    for pat in patterns:
        p_l = pat.replace("\\", "/").lstrip("./").lower()
        if p_l.startswith("**/"):
            if fnmatch.fnmatch(rel_l, p_l) or fnmatch.fnmatch(rel_l, p_l[3:]):
                return True
        elif fnmatch.fnmatch(rel_l, p_l):
            return True
    return False


def _git_changed_and_untracked(root: Path, base_sha: str) -> list[str]:
    diff = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", "-z", base_sha],
        cwd=str(root),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if diff.returncode != 0:
        raise RuntimeError(f"git diff failed (rc={diff.returncode}): {diff.stderr.strip()[:300]}")
    paths = [_norm(p) for p in diff.stdout.split("\0") if p.strip()]
    st = subprocess.run(
        ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"],
        cwd=str(root),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if st.returncode != 0:
        raise RuntimeError(f"git status failed (rc={st.returncode}): {st.stderr.strip()[:300]}")
    fields = st.stdout.split("\0")
    idx = 0
    while idx < len(fields):
        entry = fields[idx]
        idx += 1
        if len(entry) < 4 or entry[:2] == "!!":
            continue
        paths.append(_norm(entry[3:]))
        if (entry[0] in "RC" or entry[1] in "RC") and idx < len(fields):
            paths.append(_norm(fields[idx]))
            idx += 1
    return sorted({p for p in paths if p})


def _invoke_fence_handler(plugin_dir: Path, entrypoint: str, ctx: dict[str, Any]) -> dict[str, Any] | int | None:
    rel_py, fn_name = entrypoint.split(":", 1)
    target = (plugin_dir / rel_py).resolve()
    mod = load_module_from_path(target, mod_name=f"_fence_{plugin_dir.name}_{target.stem}")
    return getattr(mod, fn_name)(ctx)


def _run_plugin_fence(root: Path, ctx: dict[str, Any]) -> list[dict[str, Any]]:
    if not (root / "harness" / "config.yaml").is_file() or not (root / "harness" / "plugins").is_dir():
        return []
    plugins = load_enabled_plugins(root)
    pmap = {p.plugin_id: p for p in plugins}
    violations: list[dict[str, Any]] = []
    for event in ("OuterFence", "EndOfTask"):
        for h in ordered_handlers(plugins, event):
            res = _invoke_fence_handler(pmap[h.plugin_id].plugin_dir, h.entrypoint, {"repo_root": str(root), **ctx})
            if isinstance(res, int) and res != 0:
                violations.append({"plugin_id": h.plugin_id, "event": event, "exit_code": res, "status": "FAIL"})
            elif isinstance(res, dict) and (
                str(res.get("status", "PASS")).upper() not in {"PASS", "OK", "SKIP"} or int(res.get("exit_code", 0)) != 0
            ):
                violations.append({"plugin_id": h.plugin_id, "event": event, **res})
    return violations


def _hard_reset_worktree(root: Path, base_sha: str) -> None:
    subprocess.run(["git", "reset", "--hard", base_sha], cwd=str(root), check=False, capture_output=True)
    subprocess.run(["git", "clean", "-fd"], cwd=str(root), check=False, capture_output=True)


def run_outer_fence(
    repo_root: Path,
    task_id: str,
    base_sha: str,
    target_unit_path: str,
    *,
    target_unit: str | None = None,
    reset_on_violation: bool = True,
) -> dict[str, Any]:
    """Enforce FENCE-SCOPE-001 + EndOfTask hooks; revert TAMPER_ABORT (exit 30) on out-of-scope edits."""
    root = repo_root.resolve()
    unit_rel = _norm(target_unit_path)
    try:
        changed = _git_changed_and_untracked(root, base_sha)
    except RuntimeError as exc:
        return {
            "status": "TAMPER_ABORT",
            "exit_code": 30,
            "rule_id": "FENCE-GIT-ERROR",
            "changed_files": [],
            "violations": [{"rule_id": "FENCE-GIT-ERROR", "message": str(exc)}],
        }
    forbidden = _load_forbidden_globs(root)
    scope_violations = [
        {"rule_id": "FENCE-SCOPE-001", "path": rel}
        for rel in changed
        if not (rel == unit_rel or rel.startswith(f"{unit_rel}/")) or _matches_any(rel, forbidden)
    ]

    plugin_v = _run_plugin_fence(root, {
        "task_id": task_id, "base_sha": base_sha, "target_unit_path": unit_rel,
        "target_unit": target_unit or Path(unit_rel).name,
    })
    if scope_violations or any(int(v.get("exit_code", 1)) == 30 for v in plugin_v):
        if reset_on_violation:
            _hard_reset_worktree(root, base_sha)
        return {
            "status": "TAMPER_ABORT",
            "exit_code": 30,
            "rule_id": "FENCE-SCOPE-001",
            "changed_files": changed,
            "violations": scope_violations + plugin_v,
        }

    unit_dir = root / unit_rel
    gaming = check_unit_anti_gaming(unit_dir) if unit_dir.is_dir() else []
    loc_res = check_worktree_loc_budget(root, unit_rel, base_sha=base_sha)
    if plugin_v or gaming or loc_res["exit_code"] != 0:
        return {
            "status": "FAIL",
            "exit_code": 1,
            "changed_files": changed,
            "violations": plugin_v + gaming,
            "loc_budget": loc_res,
        }
    return {"status": "PASS", "exit_code": 0, "changed_files": changed, "violations": []}


def _resolve_registry(root: Path) -> dict[str, Any]:
    if (root / "harness" / "core" / "schemas" / "registry.json").is_file():
        return load_schema_registry(root)
    return load_schema_registry(Path(__file__).resolve().parents[2])


def _is_harness_lock_valid(root: Path) -> bool:
    if not (root / "HARNESS_LOCK.sha256").is_file():
        return False
    from harness.checks.freeze_lock import verify_harness_lock_file

    return not verify_harness_lock_file(root)


def seal_static_gate_post_commit(
    repo_root: Path,
    task_id: str,
    commit_sha: str,
    dep_manifest_sha256: str | None,
) -> Path:
    """Seal .harness/runs/<tid>/static_gate.json at stage=post_commit against commit W."""
    root = repo_root.resolve()
    out_path = resolve_harness_dir(root) / "runs" / task_id / "static_gate.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    prev: dict[str, Any] = json.loads(out_path.read_text(encoding="utf-8")) if out_path.is_file() else {}
    payload = {
        "schema_version": 1,
        "task_id": task_id,
        "stage": "post_commit",
        "commit_sha": commit_sha,
        "dep_manifest_sha256": dep_manifest_sha256,
        "harness_lock_valid": _is_harness_lock_valid(root),
        "outer_fence_valid": True,
        "status": "PASS",
        "tiers": prev.get("tiers") or {"fast_ast": "PASS", "unit_pytest": "PASS", "plugin_hooks": "PASS"},
        "violations": list(prev.get("violations") or []),
        "suppression_directives_found": int(prev.get("suppression_directives_found", 0)),
    }
    errors = validate_artifact(_resolve_registry(root)["static_gate"], payload)
    if errors:
        raise ValueError(f"Invalid post_commit static_gate: {errors}")
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    return out_path
