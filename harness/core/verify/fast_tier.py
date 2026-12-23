"""AADR-05 Fast Tier runner (static/VerifyFast + AST-partitioned pure pytest)."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from harness.core.checks.anti_gaming import check_unit_anti_gaming
from harness.core.plugin_loader import (
    load_enabled_plugins,
    load_module_from_path,
    ordered_handlers,
)

_NODE_INLINE_RE = re.compile(r"^(\S+::\S+)\s+(PASSED|FAILED|ERROR|SKIPPED)\b", re.MULTILINE)


@dataclass(frozen=True)
class FastOptions:
    """Options controlling Fast Tier verification execution."""

    target_unit_path: str | None = None
    task_id: str = "T-LOCAL"
    ac_id: str | None = None
    state: str = "AADR04_EXEC_LOOP"
    write_artifacts: bool = True


def build_fail_delta(
    task_id: str,
    failed_tier: str,
    active_goal: dict[str, str],
    commit_sha: str | None = None,
) -> dict[str, Any]:
    """Build compact <=900-char FailDeltaPayload matching proof_state.v1.json."""
    goal = {
        "rule_id": str(active_goal.get("rule_id") or "VERIFY-FAIL"),
        "location": str(active_goal.get("location") or "")[:160],
        "message": str(active_goal.get("message") or "Verification failed")[:350],
        "hint": str(active_goal.get("hint") or "Fix failing check and re-run verify")[:200],
    }
    payload: dict[str, Any] = {
        "schema_version": 1,
        "task_id": task_id,
        "commit_sha": commit_sha,
        "failed_tier": failed_tier,
        "status": "FAIL",
        "active_goal": goal,
    }
    while len(json.dumps(payload)) > 900 and len(goal["message"]) > 40:
        goal["message"] = goal["message"][:-30] + "..."
    return payload


def resolve_unit_dir(root: Path, target_unit: str, target_unit_path: str | None) -> Path:
    """Resolve unit directory from explicit path, contract, or plugin globs."""
    if target_unit_path:
        return (root / target_unit_path.strip("/")).resolve()
    spec = root / "docs" / "02_specs" / target_unit / "ac_contract.json"
    if spec.is_file():
        data = json.loads(spec.read_text(encoding="utf-8"))
        ws = data.get("write_scope") if isinstance(data.get("write_scope"), dict) else {}
        raw_p = ws.get("target_unit_path") or data.get("target_unit_path")
        if raw_p:
            return (root / str(raw_p).strip("/")).resolve()
    if (root / "harness" / "config.yaml").is_file() and (root / "harness" / "plugins").is_dir():
        for plugin in load_enabled_plugins(root):
            for pattern in plugin.manifest.get("unit_path_globs", []):
                if isinstance(pattern, str) and pattern.endswith("*"):
                    candidate = pattern[:-1] + target_unit
                    path = (root / candidate).resolve()
                    if path.is_dir():
                        return path
    source = root / "src" / target_unit
    return source.resolve() if source.is_dir() else (root / target_unit).resolve()


def _direct_imports(py_file: Path) -> set[str]:
    try:
        tree = ast.parse(py_file.read_text(encoding="utf-8", errors="replace"), filename=str(py_file))
    except SyntaxError:
        return set()
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module)
    return mods


def partition_tests_by_prefixes(unit_dir: Path, prefixes: tuple[str, ...], patterns: tuple[str, ...] = ("tests/test_*.py",)) -> tuple[list[Path], list[Path]]:
    """Split test files into (pure_files, stack_files) via AST import prefix inspection."""
    matched: list[Path] = []
    for pat in patterns:
        matched.extend(sorted(p for p in unit_dir.glob(pat) if p.is_file()))
    pure: list[Path] = []
    stack: list[Path] = []
    norm_pfx = tuple(p.rstrip(".") for p in prefixes if p)
    for tfile in sorted(set(matched)):
        imps = _direct_imports(tfile)
        if norm_pfx and any(m == px or m.startswith(f"{px}.") for px in norm_pfx for m in imps):
            stack.append(tfile)
        else:
            pure.append(tfile)
    return pure, stack


def _load_plugin_fn(plugin_dir: Path, entrypoint: str, prefix: str) -> Any:
    rel_py, fn_name = entrypoint.split(":", 1)
    target = (plugin_dir / rel_py).resolve()
    key = f"_{prefix}_{hashlib.sha256(str(target).encode('utf-8')).hexdigest()[:10]}"
    mod = load_module_from_path(target, mod_name=key, cache=True)
    return getattr(mod, fn_name)


def dispatch_verify_fast(root: Path, unit: str, unit_dir: Path, state: str) -> tuple[list[dict[str, Any]], tuple[str, ...]]:
    """Run enabled VerifyFast handlers in (priority, plugin_id) order; return (violations, stack_prefixes)."""
    if not ((root / "harness" / "config.yaml").is_file() and (root / "harness" / "plugins").is_dir()):
        return [], ()
    plugins = load_enabled_plugins(root)
    prefixes = tuple(str(px) for p in plugins for px in p.manifest.get("stack_test_import_prefixes", []))
    pmap = {p.plugin_id: p for p in plugins}
    resolved_unit_dir = unit_dir.resolve()
    try:
        unit_rel = resolved_unit_dir.relative_to(root.resolve()).as_posix()
    except ValueError:
        unit_rel = str(resolved_unit_dir)
    viols: list[dict[str, Any]] = []
    for h in ordered_handlers(plugins, "VerifyFast"):
        fn = _load_plugin_fn(pmap[h.plugin_id].plugin_dir, h.entrypoint, "aadr05_vf")
        res = fn(
            {
                "repo_root": str(root),
                "target_unit": unit,
                "target_unit_path": unit_rel,
                "unit_dir": str(resolved_unit_dir),
                "state": state,
            }
        )
        viols.extend((res or {}).get("violations", []))
    return viols, prefixes


def run_pure_pytest(root: Path, files: list[Path], unit_rel: str, *, seed: int | None = None) -> dict[str, Any]:
    """Execute pytest on pure unit files with normalized <unit_rel_posix> node IDs."""
    if not files:
        return {"passed": 0, "failed": 0, "skipped": 0, "errors": 0, "nodes": [], "failed_nodes": [], "raw": ""}
    cmd = [sys.executable, "-m", "pytest", "-v", "--tb=line", "--no-header"]
    if seed is not None:
        cmd.extend(["--hypothesis-seed", str(seed), "--hypothesis-show-statistics"])
    cmd.extend(f.relative_to(root).as_posix() for f in files)
    proc = subprocess.run(cmd, cwd=str(root), check=False, capture_output=True, text=True, encoding="utf-8", errors="replace")
    raw = proc.stdout + "\n" + proc.stderr
    counts = {"PASSED": 0, "FAILED": 0, "ERROR": 0, "SKIPPED": 0}
    passed_nodes: list[str] = []
    failed_nodes: list[str] = []
    pfx = unit_rel.strip("/") + "/"
    for node, status in _NODE_INLINE_RE.findall(raw):
        norm = node.replace("\\", "/").removeprefix(pfx)
        counts[status] += 1
        if status == "PASSED":
            passed_nodes.append(norm)
        else:
            failed_nodes.append(norm)
    return {
        "passed": counts["PASSED"],
        "failed": counts["FAILED"] + (1 if proc.returncode not in (0, 5) and counts["FAILED"] + counts["ERROR"] == 0 else 0),
        "skipped": counts["SKIPPED"],
        "errors": counts["ERROR"],
        "nodes": passed_nodes,
        "failed_nodes": failed_nodes,
        "raw": raw,
    }


def _emit_fail_if_allowed(root: Path, task_id: str, payload: dict[str, Any], allow_write: bool) -> dict[str, Any]:
    if allow_write and os.environ.get("ODOO_HARNESS_AGENT") != "1":
        out = root / ".harness" / "runs" / task_id / "proof_state.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    return payload


def run_fast_tier(repo_root: Path, target_unit: str, opts: FastOptions | None = None) -> dict[str, Any]:
    """Execute Fast Tier (<1.5s static + VerifyFast + pure pytest), short-circuiting on first fail."""
    opt = opts or FastOptions()
    root = repo_root.resolve()
    unit_dir = resolve_unit_dir(root, target_unit, opt.target_unit_path)
    unit_rel = unit_dir.relative_to(root).as_posix()

    core_v = [v for v in check_unit_anti_gaming(unit_dir) if v.get("severity") == "ERROR"] if unit_dir.is_dir() else []
    if core_v:
        v0 = core_v[0]
        return _emit_fail_if_allowed(root, opt.task_id, build_fail_delta(opt.task_id, "fast", {"rule_id": v0["rule_id"], "location": v0["path"], "message": v0["message"], "hint": "Remove anti-gaming violations"}), opt.write_artifacts)

    plug_v, prefixes = dispatch_verify_fast(root, target_unit, unit_dir, opt.state)
    errs = [v for v in plug_v if v.get("severity") == "ERROR"]
    if errs:
        v0 = errs[0]
        return _emit_fail_if_allowed(root, opt.task_id, build_fail_delta(opt.task_id, "fast", {"rule_id": v0["rule_id"], "location": v0["path"], "message": v0["message"], "hint": "Fix VerifyFast violation"}), opt.write_artifacts)

    pure_files, _stack_files = partition_tests_by_prefixes(unit_dir, prefixes)
    py_res = run_pure_pytest(root, pure_files, unit_rel)
    if py_res["failed"] > 0 or py_res["errors"] > 0:
        loc = (py_res["failed_nodes"] or [unit_rel])[0]
        return _emit_fail_if_allowed(root, opt.task_id, build_fail_delta(opt.task_id, "fast", {"rule_id": "UNIT-TEST-FAIL", "location": loc, "message": py_res["raw"][-300:], "hint": "Fix failing pure unit test"}), opt.write_artifacts)
    return {"status": "PASS", "tier": "fast", "unit_ac": py_res, "stack_prefixes": list(prefixes)}
