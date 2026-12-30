"""PostToolUse fast-lint hook: checks edited 02_modules files immediately."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from harness.checks.check_types import Violation
from harness.checks.naming_conventions import check_naming_conventions
from harness.checks.odoo19_structural import check_addons
from harness.core.checks.anti_gaming import check_lean_sorry, check_unit_anti_gaming
from harness.runner import find_node_bin, find_venv_bin
from harness.standards import get_effective_odoo_version

WATCHED_SUFFIXES = {
    ".py",
    ".xml",
    ".csv",
    ".js",
    ".po",
    ".pot",
    ".scss",
    ".css",
    ".md",
    ".markdown",
    ".txt",
    ".text",
    ".rst",
    ".adoc",
    ".asciidoc",
    ".org",
    ".rtf",
    ".log",
}
ODL_SUFFIXES = {".py", ".xml", ".csv", ".po", ".pot"}


def _repo_root() -> Path:
    cwd = Path.cwd().resolve()
    for candidate in (cwd, *cwd.parents):
        if (candidate / "harness" / "config.yaml").is_file() or (candidate / ".agents" / "hooks.json").is_file():
            return candidate
    return Path(__file__).resolve().parents[2]


def _is_inside(target: Path, parent: Path) -> bool:
    try:
        target.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _resolve_odl_bin(root: Path) -> str | None:
    """Return path to `odl` binary if installed, otherwise None."""
    candidate = find_venv_bin("odl", root)
    if Path(candidate).is_file():
        return candidate
    return shutil.which("odl")


def _run_odl_inner_loop(target_path: Path, root: Path) -> str | None:
    """Run fast Rust `odl` inner-loop check when available (fail-open if missing)."""
    odl_bin = _resolve_odl_bin(root)
    if not odl_bin:
        return None
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    odoo_ver = get_effective_odoo_version(root)
    cfg_file = root / "pyproject.toml"
    cmd = [odl_bin, "check", "--version", odoo_ver, "-q"]
    if cfg_file.is_file():
        cmd.extend(["--config", str(cfg_file)])
    cmd.append(str(target_path))
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(root),
            env=env,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        output = (proc.stdout or proc.stderr).strip()
        if output:
            return "[odl (inner-loop)]\n" + output
    return None


def evaluate_post_tool(payload: dict[str, object], repo_root: Path | None = None) -> dict[str, str]:
    """Run fast Ruff + Odoo / OCA structural checks on edited 02_modules files."""
    if payload.get("error"):
        return {}

    tool_call = payload.get("toolCall") or {}
    if not isinstance(tool_call, dict):
        return {}

    if str(tool_call.get("name", "")) not in {"write_file", "edit_file"}:
        return {}

    args = tool_call.get("args") or {}
    if not isinstance(args, dict):
        return {}

    raw_path = args.get("Path") or args.get("TargetFile") or args.get("file_path") or ""
    if not isinstance(raw_path, str) or not raw_path.strip():
        return {}

    root = (repo_root or _repo_root()).resolve()
    target_path = Path(raw_path)
    if not target_path.is_absolute():
        target_path = root / target_path
    target_path = target_path.resolve()

    if not target_path.is_file():
        return {}
    if target_path.suffix.lower() not in WATCHED_SUFFIXES:
        return {}
    unit_root_hint = args.get("target_unit_path") or payload.get("target_unit_path")
    scope_parent = (root / str(unit_root_hint)) if unit_root_hint else (root / "02_modules")
    if not _is_inside(target_path, scope_parent):
        return {}

    findings: list[str] = []
    suffix = target_path.suffix.lower()
    odoo_ver = get_effective_odoo_version(root)

    if suffix == ".py":
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        proc = subprocess.run(
            [
                find_venv_bin("ruff", root),
                "check",
                "--config",
                str(root / ".ruff.toml"),
                str(target_path),
            ],
            cwd=str(root),
            check=False,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if proc.returncode != 0:
            output = (proc.stdout or proc.stderr).strip()
            if output:
                findings.append("[ruff]\n" + output)

    elif suffix == ".js":
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["ODOO_VERSION"] = odoo_ver
        proc = subprocess.run(
            [
                find_node_bin("eslint", root),
                "--config",
                str(root / "eslint.config.cjs"),
                str(target_path),
            ],
            cwd=str(root),
            check=False,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if proc.returncode != 0:
            output = (proc.stdout or proc.stderr).strip()
            if output:
                findings.append("[eslint]\n" + output)

    elif suffix in {".po", ".pot"}:
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        proc = subprocess.run(
            [
                find_venv_bin("oca-checks-po", root),
                str(target_path),
            ],
            cwd=str(root),
            check=False,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if proc.returncode != 0:
            output = (proc.stdout or proc.stderr).strip()
            if output:
                findings.append("[oca-checks-po]\n" + output)

    if suffix in {".py", ".xml", ".csv"}:
        violations = check_addons([target_path], repo_root=root)
        if violations:
            findings.append(
                "[odoo19-structural]\n" + "\n".join(v.format_line() for v in violations)
            )
    if suffix in {".py", ".xml"}:
        name_viols = check_naming_conventions([target_path], repo_root=root)
        if name_viols:
            findings.append(
                "[naming-conventions]\n"
                + "\n".join(v.format_line() for v in name_viols)
            )
    if suffix == ".py":
        gaming_viols = [Violation(**item) for item in check_lean_sorry(target_path, repo_root=root)]
        if gaming_viols:
            findings.append(
                "[anti-gaming]\n" + "\n".join(v.format_line() for v in gaming_viols)
            )

    if suffix in ODL_SUFFIXES:
        odl_msg = _run_odl_inner_loop(target_path, root)
        if odl_msg:
            findings.append(odl_msg)

    task_id = str(payload.get("task_id") or os.environ.get("ODOO_HARNESS_TASK_ID") or "").strip()
    plugin_msgs = _dispatch_verify_fast_and_emit(root, target_path, payload, findings, task_id=task_id)
    findings.extend(plugin_msgs)

    if not findings:
        return {}

    combined = "\n\n".join(findings)
    return {
        "overwriteResult": (
            f"File saved, but deterministic Odoo {odoo_ver} / OCA fast-check found violations "
            f"to fix immediately:\n\n{combined}"
        )
    }


def _infer_unit(root: Path, target_path: Path, payload: dict[str, object]) -> tuple[str, Path]:
    if payload.get("target_unit"):
        u = str(payload["target_unit"])
        up = Path(str(payload.get("target_unit_path") or "")).resolve() if payload.get("target_unit_path") else target_path.parent
        return u, root / up if not up.is_absolute() else up
    rel = target_path.resolve().relative_to(root.resolve()).as_posix()
    parts = rel.split("/")
    if len(parts) >= 3 and parts[0] == "02_modules":
        return parts[2], root / parts[0] / parts[1] / parts[2]
    return parts[0], target_path.parent


def _is_harness_lock_valid(root: Path) -> bool:
    if not (root / "HARNESS_LOCK.sha256").is_file():
        return False
    from harness.checks.freeze_lock import verify_harness_lock_file

    return not verify_harness_lock_file(root)


def _run_verify_fast_handlers(
    root: Path,
    unit: str,
    rel_file: str,
    stage: str,
) -> tuple[str, list[dict[str, Any]], list[str]]:
    if not ((root / "harness" / "config.yaml").is_file() and (root / "harness" / "plugins").is_dir()):
        return "SKIP", [], []
    from harness.core.plugin_loader import (
        load_enabled_plugins,
        load_module_from_path,
        ordered_handlers,
    )

    plugins = load_enabled_plugins(root)
    pmap = {p.plugin_id: p for p in plugins}
    handlers = ordered_handlers(plugins, "VerifyFast")
    plugin_tier = "PASS" if handlers else "SKIP"
    viols: list[dict[str, Any]] = []
    plugin_msgs: list[str] = []
    for h in handlers:
        rel_py, fn_name = h.entrypoint.split(":", 1)
        mod_name = f"vf_{h.plugin_id}_{Path(rel_py).stem}"
        mod = load_module_from_path((pmap[h.plugin_id].plugin_dir / rel_py).resolve(), mod_name=mod_name, cache=True)
        res = getattr(mod, fn_name)({"repo_root": str(root), "target_unit": unit, "edited_path": rel_file, "stage": stage, "state": stage})
        for pv in (res or {}).get("violations", []):
            sev = str(pv.get("severity") or "ERROR")
            viols.append({"rule_id": str(pv.get("rule_id") or "VERIFY-FAST"), "path": str(pv.get("path") or rel_file), "line": int(pv.get("line") or 1), "severity": sev, "message": str(pv.get("message") or "")})
            if sev == "ERROR":
                plugin_tier = "FAIL"
                plugin_msgs.append(f"[{pv.get('rule_id')}] {pv.get('message')}")
    return plugin_tier, viols, plugin_msgs


def _dispatch_verify_fast_and_emit(
    root: Path,
    target_path: Path,
    payload: dict[str, object],
    ast_findings: list[str],
    *,
    task_id: str = "",
) -> list[str]:
    unit, unit_dir = _infer_unit(root, target_path, payload)
    rel_file = target_path.resolve().relative_to(root.resolve()).as_posix()
    core_viols = check_unit_anti_gaming(unit_dir) if unit_dir.is_dir() else []
    viols: list[dict[str, Any]] = [
        {"rule_id": str(v["rule_id"]), "path": str(v["path"]), "line": int(v["line"]), "severity": str(v["severity"]), "message": str(v.get("message", ""))}
        for v in core_viols
    ]
    for msg in ast_findings:
        viols.append({"rule_id": "POST-EDIT-001", "path": rel_file, "line": 1, "severity": "ERROR", "message": msg})

    stage = str(payload.get("state") or os.environ.get("ODOO_HARNESS_STAGE") or "AADR04_EXEC_LOOP")
    plugin_tier, plugin_viols, plugin_msgs = _run_verify_fast_handlers(root, unit, rel_file, stage)
    viols.extend(plugin_viols)

    if not task_id:
        return plugin_msgs

    dep_p = root / ".harness" / "runs" / task_id / "dep_manifest.json"
    dep_sha = ("sha256:" + hashlib.sha256(dep_p.read_bytes()).hexdigest()) if dep_p.is_file() else None
    has_err = any(v["severity"] == "ERROR" for v in viols)
    gate_payload = {
        "schema_version": 1,
        "task_id": task_id,
        "stage": "post_edit",
        "commit_sha": None,
        "dep_manifest_sha256": dep_sha,
        "harness_lock_valid": _is_harness_lock_valid(root),
        "outer_fence_valid": None,
        "status": "FAIL" if has_err else "PASS",
        "tiers": {
            "fast_ast": "FAIL" if (ast_findings or core_viols) else "PASS",
            "unit_pytest": "SKIP",
            "plugin_hooks": plugin_tier,
        },
        "violations": viols,
        "suppression_directives_found": 0,
    }
    out_p = root / ".harness" / "runs" / task_id / "static_gate.json"
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(gate_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return plugin_msgs


def main() -> int:
    """Read PostToolUse stdin JSON and emit hook JSON."""
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        result = evaluate_post_tool(payload)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
        json.JSONDecodeError,
        subprocess.SubprocessError,
    ):  # pragma: no cover - never break tool loop
        result = {}
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
