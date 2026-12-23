"""Shared CLI formatting, stdio, and agent-denial helpers."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TextIO

from harness.cli_pkg._compat import cli_mod
from harness.runner import GateResult

CURATED_SKILLS = [
    "odoo-auto-develop",
    "odoo-ui-design",
    "odoo-testing",
    "odoo-security-review",
    "odoo-report-design",
]


def _tool_exists(resolved: str) -> bool:
    """Return True if resolved tool path exists on disk or on PATH."""
    return Path(resolved).is_file() or cli_mod().shutil.which(resolved) is not None


def _ensure_utf8_stdio() -> None:
    """Reconfigure stdout and stderr to UTF-8 with replacement on Windows."""
    for stream in (sys.stdout, sys.stderr):
        reconfig = getattr(stream, "reconfigure", None)
        if callable(reconfig):
            try:
                reconfig(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def _safe_print(text: str, *, file: TextIO | None = None) -> None:
    """Print text safely even if the stream uses a narrow encoding like cp1252."""
    target = sys.stdout if file is None else file
    try:
        print(text, file=target)
    except UnicodeEncodeError:
        enc = getattr(target, "encoding", None) or "ascii"
        sanitized = text.encode(enc, errors="replace").decode(enc, errors="replace")
        print(sanitized, file=target)


def _print_gate_results(results: list[GateResult]) -> None:
    """Print gate execution summary and failure details."""
    for gate in results:
        status = "SKIP" if gate.skipped else ("PASS" if gate.passed else "FAIL")
        print(f"[{status:4s}] {gate.name} ({gate.duration_s:.2f}s)")
        if not gate.passed:
            if gate.stdout.strip():
                _safe_print(gate.stdout.strip())
            if gate.stderr.strip():
                _safe_print(gate.stderr.strip(), file=sys.stderr)


def _deny_agent_human_action(args: argparse.Namespace, action: str) -> int:
    message = f"Human-only gate: {action} is blocked when ODOO_HARNESS_AGENT=1."
    if getattr(args, "json_output", False):
        print(json.dumps({"error": message}, indent=2))
    else:
        print(f"Error: {message}", file=sys.stderr)
    return 1
