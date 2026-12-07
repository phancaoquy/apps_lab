"""PostToolUse fast-lint hook: checks edited 02_modules files immediately."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from harness.checks.odoo19_structural import check_addons

WATCHED_SUFFIXES = {".py", ".xml", ".csv"}


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _is_inside(target: Path, parent: Path) -> bool:
    try:
        target.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _ruff_exe(root: Path) -> str:
    win_exe = root / ".venv" / "Scripts" / "ruff.exe"
    if win_exe.is_file():
        return str(win_exe)
    posix_exe = root / ".venv" / "bin" / "ruff"
    if posix_exe.is_file():
        return str(posix_exe)
    return "ruff"


def evaluate_post_tool(payload: dict[str, object], repo_root: Path | None = None) -> dict[str, str]:
    """Run fast Ruff + Odoo 19 structural checks on edited 02_modules files."""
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

    if target_path.suffix.lower() == ".py":
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        proc = subprocess.run(
            [
                _ruff_exe(root),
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

    violations = check_addons([target_path], repo_root=root)
    if violations:
        findings.append(
            "[odoo19-structural]\n" + "\n".join(v.format_line() for v in violations)
        )

    if not findings:
        return {}

    combined = "\n\n".join(findings)
    return {
        "overwriteResult": (
            "File saved, but deterministic OCA 19.0 fast-check found violations "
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
