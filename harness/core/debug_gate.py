"""Core AADR-04 Debug Gate (OPEN -> READY_TO_FIX repro sealing) for bugfix tasks."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness.core.checks.anti_gaming import check_unit_anti_gaming
from harness.core.fsm.store import StateStore
from harness.core.plugin_loader import (
    load_enabled_plugins,
    load_module_from_path,
    ordered_handlers,
)
from harness.core.verify.fast_tier import resolve_unit_dir

_FAILED_NODE_RE = re.compile(r"^FAILED\s+(\S+)", re.MULTILINE)


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _debug_dir(root: Path) -> Path:
    return root / ".harness" / "debug"


def _session_path(root: Path, bug_id: str) -> Path:
    clean = bug_id.strip()
    if not clean or "/" in clean or "\\" in clean or ".." in clean:
        raise ValueError(f"Invalid bug_id {bug_id!r}.")
    return _debug_dir(root) / f"{clean}.json"


def _load_session(root: Path, bug_id: str) -> dict[str, Any]:
    path = _session_path(root, bug_id)
    if not path.is_file():
        raise ValueError(f"Debug session {bug_id!r} not found under .harness/debug/.")
    return json.loads(path.read_text(encoding="utf-8"))


def _save_session(root: Path, data: dict[str, Any]) -> Path:
    path = _session_path(root, str(data["bug_id"]))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def _run_repro_command(root: Path, cmd: str) -> tuple[int, str]:
    tokens = shlex.split(cmd, posix=True)
    if not tokens:
        raise ValueError("Reproduction command must be non-empty.")
    proc = subprocess.run(tokens, cwd=str(root), check=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    return proc.returncode, (proc.stdout + "\n" + proc.stderr).strip()


def debug_start(root: Path, bug_id: str, *, module: str, details: tuple[list[str], str]) -> dict[str, Any]:
    """Initialize a legacy local debug session."""
    ac_ids, symptom = details
    clean_sym = symptom.strip()
    clean_acs = [item.strip() for item in ac_ids if item.strip()]
    if not clean_sym:
        raise ValueError("Symptom description must be non-empty.")
    if not clean_acs:
        raise ValueError("At least one target AC-XX ID is required.")
    now = _utc_now()
    data: dict[str, Any] = {"bug_id": bug_id.strip(), "module": module.strip(), "ac_ids": clean_acs, "symptom": clean_sym, "status": "OPEN", "repro_cmd": None, "red_exit_code": None, "red_output_sha256": None, "red_excerpt": None, "root_cause": None, "fix_plan": None, "impact_summary": None, "green_exit_code": None, "created_utc": now, "updated_utc": now}
    _save_session(root, data)
    return data


def debug_repro(root: Path, bug_id: str, *, cmd: str) -> dict[str, Any]:
    """Run a local repro and require a non-zero RED failure."""
    data = _load_session(root, bug_id)
    rc, output = _run_repro_command(root, cmd)
    if rc == 0:
        raise ValueError(f"Reproduction command exited 0 (did not reproduce bug): {cmd!r}. Write a failing minimal test/command first.")
    data.update({"repro_cmd": cmd, "red_exit_code": rc, "red_output_sha256": hashlib.sha256(output.encode("utf-8", errors="replace")).hexdigest()[:16], "red_excerpt": output[-400:], "status": "RED_CONFIRMED", "updated_utc": _utc_now()})
    _save_session(root, data)
    return data


def debug_propose(root: Path, bug_id: str, *, root_cause: str, fix_plan: str, impact_summary: dict[str, Any] | None = None) -> dict[str, Any]:
    """Record root cause, plan, and optional precomputed impact details."""
    data = _load_session(root, bug_id)
    if data.get("status") not in {"RED_CONFIRMED", "READY_TO_FIX"}:
        raise ValueError(f"Cannot propose fix for {bug_id!r} in status {data.get('status')!r}; run `odoo-harness debug repro` first to confirm RED failure.")
    if not root_cause.strip() or not fix_plan.strip():
        raise ValueError("Both --root-cause and --fix-plan must be non-empty.")
    data.update({"root_cause": root_cause.strip(), "fix_plan": fix_plan.strip(), "impact_summary": impact_summary, "status": "READY_TO_FIX", "updated_utc": _utc_now()})
    _save_session(root, data)
    return data


def debug_verify(root: Path, bug_id: str) -> dict[str, Any]:
    """Verify the local repro now passes GREEN."""
    data = _load_session(root, bug_id)
    if data.get("status") != "READY_TO_FIX":
        raise ValueError(f"Cannot verify {bug_id!r} in status {data.get('status')!r}; expected READY_TO_FIX.")
    cmd = str(data.get("repro_cmd") or "").strip()
    if not cmd:
        raise ValueError(f"Debug session {bug_id!r} is missing repro_cmd.")
    rc, output = _run_repro_command(root, cmd)
    if rc:
        raise ValueError(f"Debug fix check failed (exit={rc}) for {bug_id!r}:\n{output[-400:]}")
    data.update({"green_exit_code": 0, "status": "RESOLVED", "updated_utc": _utc_now()})
    _save_session(root, data)
    return data


def list_debug_sessions(root: Path, *, active_only: bool = False) -> list[dict[str, Any]]:
    """Return local debug sessions from .harness/debug/."""
    folder = _debug_dir(root)
    if not folder.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for path in sorted(folder.glob("*.json")):
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(obj, dict) and not (active_only and obj.get("status") == "RESOLVED"):
            items.append(obj)
    return items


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
    unit_rel = ws.get("target_unit_path") or contract.get("target_unit_path")
    unit_dir = resolve_unit_dir(worktree_root, unit, str(unit_rel) if unit_rel else None)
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
        sys.modules.pop(mod_name, None)
        mod = load_module_from_path(target, mod_name=mod_name, cache=True)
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
