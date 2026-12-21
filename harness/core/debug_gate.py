"""Core AADR-04 Debug Gate (OPEN -> READY_TO_FIX repro sealing) for bugfix tasks."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from harness.core.checks.anti_gaming import check_unit_anti_gaming
from harness.core.fsm.store import StateStore
from harness.core.plugin_loader import load_enabled_plugins, ordered_handlers

_FAILED_NODE_RE = re.compile(r"^FAILED\s+(\S+)", re.MULTILINE)


def _find_debug_task(store: StateStore, task_id: str | None) -> dict[str, Any]:
    tid = task_id or os.environ.get("ODOO_HARNESS_TASK_ID")
    if tid:
        task = store.get_task(tid)
        if task is None:
            raise ValueError(f"Unknown task_id: {tid}")
        return task
    with store._tx(write=False) as conn:
        rows = conn.execute("SELECT * FROM tasks WHERE state = 'AADR04_DEBUG_GATE'").fetchall()
    if len(rows) == 1:
        return dict(rows[0])
    if not rows:
        raise ValueError("No active task in AADR04_DEBUG_GATE state")
    raise ValueError("Multiple tasks in AADR04_DEBUG_GATE; pass task_id / ODOO_HARNESS_TASK_ID")


def _load_ac_contract(root: Path, target_unit: str) -> dict[str, Any]:
    cand = root / "docs" / "02_specs" / target_unit / "ac_contract.json"
    if cand.is_file():
        return json.loads(cand.read_text(encoding="utf-8"))
    return {}


def _resolve_repro_files(worktree_root: Path, task: dict[str, Any]) -> tuple[Path, tuple[str, ...], list[Path]]:
    unit = str(task["target_unit"])
    contract = _load_ac_contract(worktree_root, unit)
    ws = contract.get("write_scope") if isinstance(contract.get("write_scope"), dict) else {}
    unit_rel = str(ws.get("target_unit_path") or contract.get("target_unit_path") or f"02_modules/custom/{unit}").strip("/")
    unit_dir = worktree_root / unit_rel
    globs: list[str] = [str(g) for g in (contract.get("repro_test_globs") or [])]
    if not globs and (worktree_root / "harness" / "config.yaml").is_file() and (worktree_root / "harness" / "plugins").is_dir():
        for p in load_enabled_plugins(worktree_root):
            globs.extend(str(g) for g in p.manifest.get("repro_test_globs", []))
    repro_globs = tuple(globs or ["tests/test_bug_*.py"])
    matched: list[Path] = []
    for pat in repro_globs:
        matched.extend(sorted(p for p in unit_dir.glob(pat) if p.is_file()))
    return unit_dir, repro_globs, sorted(set(matched))


def _check_repro_preseal(
    wt_root: Path,
    unit_info: tuple[str, Path, tuple[str, ...]],
    files: list[Path],
) -> list[dict[str, Any]]:
    unit_name, unit_dir, repro_globs = unit_info
    violations = check_unit_anti_gaming(unit_dir, repro_globs=repro_globs, in_debug_gate=True)
    for fpath in files:
        try:
            compile(fpath.read_text(encoding="utf-8"), str(fpath), "exec")
        except SyntaxError as exc:
            violations.append({"rule_id": "REPRO-SYNTAX-001", "file": str(fpath), "message": str(exc)})
    if not ((wt_root / "harness" / "config.yaml").is_file() and (wt_root / "harness" / "plugins").is_dir()):
        return violations
    plugins = load_enabled_plugins(wt_root)
    pmap = {p.plugin_id: p for p in plugins}
    for idx, h in enumerate(ordered_handlers(plugins, "VerifyFast")):
        rel_py, fn_name = h.entrypoint.split(":", 1)
        target = (pmap[h.plugin_id].plugin_dir / rel_py).resolve()
        mod_name = f"_aadr_dbg_vf_{idx}_{hashlib.sha256(str(target).encode('utf-8')).hexdigest()[:8]}"
        spec = importlib.util.spec_from_file_location(mod_name, str(target))
        if spec is None or spec.loader is None:
            continue
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)
        for fpath in files:
            res = getattr(mod, fn_name)({"repo_root": str(wt_root), "target_unit": unit_name, "edited_path": fpath.relative_to(wt_root).as_posix(), "state": "AADR04_DEBUG_GATE"})
            violations.extend(v for v in (res or {}).get("violations", []) if v.get("severity") == "ERROR")
    return violations


def _sha256_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def run_debug_repro(
    repo_root: Path,
    *,
    task_id: str | None = None,
    cmd_override: list[str] | None = None,
) -> dict[str, Any]:
    """Verify repro test fails RED cleanly, anti-gaming passes, then seal hashes & READY_TO_FIX."""
    root = repo_root.resolve()
    store = StateStore.from_repo(root)
    task = _find_debug_task(store, task_id)
    if task["state"] != "AADR04_DEBUG_GATE" or task["debug_gate_state"] != "OPEN":
        raise ValueError(f"Task {task['task_id']} is not OPEN in AADR04_DEBUG_GATE")

    wt = (root / str(task["worktree_path"])).resolve() if task.get("worktree_path") else root
    unit_dir, repro_globs, files = _resolve_repro_files(wt, task)
    if not files:
        return {"status": "OPEN", "debug_gate_state": "OPEN", "exit_code": 1, "reason": "no_repro_files", "violations": []}

    preseal = _check_repro_preseal(wt, (str(task["target_unit"]), unit_dir, repro_globs), files)
    if preseal:
        return {"status": "OPEN", "debug_gate_state": "OPEN", "exit_code": 1, "reason": "preseal_failed", "violations": preseal}

    cmd = cmd_override or [sys.executable, "-m", "pytest", "--tb=line", "-q", *[f.relative_to(wt).as_posix() for f in files]]
    proc = subprocess.run(cmd, cwd=str(wt), check=False, capture_output=True, text=True, encoding="utf-8", errors="replace")
    failed_nodes = sorted(set(_FAILED_NODE_RE.findall(proc.stdout + "\n" + proc.stderr)))
    if proc.returncode != 1 or not failed_nodes:
        reason = "passed_unexpectedly" if proc.returncode == 0 else f"collection_or_error_rc_{proc.returncode}"
        return {"status": "OPEN", "debug_gate_state": "OPEN", "exit_code": 1, "reason": reason, "stdout": proc.stdout[-400:]}

    hashes = {f.relative_to(wt).as_posix(): _sha256_file(f) for f in files}
    store.update_task(
        str(task["task_id"]),
        debug_gate_state="READY_TO_FIX",
        repro_test_hashes=json.dumps(hashes, sort_keys=True),
        repro_test_nodes=json.dumps(failed_nodes),
    )
    return {
        "task_id": task["task_id"],
        "status": "READY_TO_FIX",
        "debug_gate_state": "READY_TO_FIX",
        "exit_code": 0,
        "repro_test_hashes": hashes,
        "repro_test_nodes": failed_nodes,
    }


def get_debug_status(repo_root: Path, *, task_id: str | None = None) -> dict[str, Any]:
    """Return current FSM debug_gate status and sealed repro artifacts."""
    root = repo_root.resolve()
    store = StateStore.from_repo(root)
    task = _find_debug_task(store, task_id) if task_id else None
    if task is None:
        with store._tx(write=False) as conn:
            row = conn.execute("SELECT * FROM tasks WHERE debug_gate_state IS NOT NULL ORDER BY task_id LIMIT 1").fetchone()
            task = dict(row) if row is not None else None
    if task is None:
        return {"active": False, "debug_gate_state": None, "repro_test_hashes": {}, "repro_test_nodes": []}
    return {
        "active": True,
        "task_id": task["task_id"],
        "state": task["state"],
        "debug_gate_state": task["debug_gate_state"],
        "repro_test_hashes": json.loads(task["repro_test_hashes"] or "{}"),
        "repro_test_nodes": json.loads(task["repro_test_nodes"] or "[]"),
    }
