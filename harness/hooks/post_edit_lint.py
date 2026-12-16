"""PostToolUse fast-lint hook: checks edited 02_modules files immediately."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from harness.checks.anti_gaming import check_anti_gaming
from harness.checks.naming_conventions import check_naming_conventions
from harness.checks.odoo19_structural import check_addons
from harness.runner import find_node_bin, find_venv_bin
from harness.standards import get_effective_odoo_version

WATCHED_SUFFIXES = {".py", ".xml", ".csv", ".js", ".po", ".pot"}
ODL_SUFFIXES = {".py", ".xml", ".csv", ".po", ".pot"}


def _repo_root() -> Path:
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
    if not _is_inside(target_path, root / "02_modules"):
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
        gaming_viols = check_anti_gaming([target_path], repo_root=root)
        if gaming_viols:
            findings.append(
                "[anti-gaming]\n" + "\n".join(v.format_line() for v in gaming_viols)
            )

    if suffix in ODL_SUFFIXES:
        odl_msg = _run_odl_inner_loop(target_path, root)
        if odl_msg:
            findings.append(odl_msg)

    if not findings:
        return {}

    combined = "\n\n".join(findings)
    return {
        "overwriteResult": (
            f"File saved, but deterministic Odoo {odoo_ver} / OCA fast-check found violations "
            f"to fix immediately:\n\n{combined}"
        )
    }


def main() -> int:
    """Read PostToolUse stdin JSON and emit hook JSON."""
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        result = evaluate_post_tool(payload)
    except Exception:  # pragma: no cover - never break tool loop
        result = {}
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
