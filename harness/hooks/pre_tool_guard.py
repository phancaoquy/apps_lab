"""PreToolUse guardrail hook: protects 01_base/ and blocks destructive git flags."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from harness.checks.freeze_lock import is_frozen_harness_path

AGENT_FORBIDDEN_WRITE_FILENAMES = {
    "APPROVED.lock",
    "HARNESS_LOCK.sha256",
    "CODEOWNERS",
    "approvals.jsonl",
}
AGENT_FORBIDDEN_WRITE_RELS = {
    "docs/06_project/approvals.jsonl",
    "project/approvals.jsonl",
    ".github/CODEOWNERS",
    "HARNESS_LOCK.sha256",
}

DANGEROUS_COMMAND_PATTERNS = (
    (re.compile(r"--no-verify\b"), "do not bypass pre-commit hooks (--no-verify)."),
    (re.compile(r"\bgit\s+push\b[^\n]*(--force\b|-f\b)"), "force push is blocked."),
    (re.compile(r"\bgit\s+reset\s+--hard\b"), "destructive git reset --hard is blocked."),
    (
        re.compile(r"\bgit\s+clean\b[^\n]*-[a-zA-Z]*f"),
        "destructive git clean -f is blocked.",
    ),
    (
        re.compile(r"\bgit\s+branch\b[^\n]*\s-D\b"),
        "destructive git branch -D is blocked.",
    ),
    (
        re.compile(r"\bodoo-harness\b[^\n]*\bapprove\b"),
        "human-only approval gate: agents cannot execute `odoo-harness approve`. Ask the human reviewer to run it.",
    ),
    (
        re.compile(r"\bmemory_lock\b[^\n]*\bapprove_artifact\b"),
        "human-only approval gate: agents cannot invoke approve_artifact via shell.",
    ),
    (
        re.compile(
            r"(?:\b(?:rm|del|Remove-Item|mv|Move-Item|Set-Content|Out-File)\b[^\n]*(?:APPROVED\.lock|HARNESS_LOCK\.sha256|(?:docs[/\\]06_project|project)[/\\]approvals\.jsonl|\.github[/\\]CODEOWNERS)"
            r"|\bsed\s+-i[^\n]*(?:APPROVED\.lock|HARNESS_LOCK\.sha256|(?:docs[/\\]06_project|project)[/\\]approvals\.jsonl|\.github[/\\]CODEOWNERS)"
            r"|>\s*[\"']?[^\"'\s]*(?:APPROVED\.lock|HARNESS_LOCK\.sha256|(?:docs[/\\]06_project|project)[/\\]approvals\.jsonl|\.github[/\\]CODEOWNERS))",
            re.IGNORECASE,
        ),
        "approval locks and ledgers are human-owned; shell mutations are blocked.",
    ),
    (
        re.compile(
            r"(?:\b(?:rm|del|Remove-Item|mv|Move-Item|Set-Content|Out-File)\b[^\n]*(?:01_base|01_enterprise|docs[/\\]00_raw_inputs)"
            r"|\bsed\s+-i[^\n]*(?:01_base|01_enterprise|docs[/\\]00_raw_inputs)"
            r"|>\s*[\"']?[^\"'\s]*(?:01_base|01_enterprise|docs[/\\]00_raw_inputs))",
            re.IGNORECASE,
        ),
        "01_base/, 01_enterprise/, and docs/00_raw_inputs/ are read-only; shell mutations are blocked.",
    ),
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _is_inside(target: Path, parent: Path) -> bool:
    try:
        target.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def evaluate_pre_tool(payload: dict[str, object], repo_root: Path | None = None) -> dict[str, str]:
    """Evaluate a PreToolUse hook payload and return allow/deny decision."""
    root = (repo_root or _repo_root()).resolve()
    tool_call = payload.get("toolCall") or {}
    if not isinstance(tool_call, dict):
        return {"decision": "allow"}

    tool_name = str(tool_call.get("name", ""))
    args = tool_call.get("args") or {}
    if not isinstance(args, dict):
        return {"decision": "allow"}

    if tool_name in {"write_file", "edit_file"}:
        raw_path = args.get("Path") or args.get("TargetFile") or args.get("file_path") or ""
        if isinstance(raw_path, str) and raw_path.strip():
            target_path = Path(raw_path)
            if not target_path.is_absolute():
                target_path = root / target_path
            if _is_inside(target_path, root / "01_base") or _is_inside(target_path, root / "01_enterprise"):
                return {
                    "decision": "deny",
                    "reason": (
                        "01_base/ and 01_enterprise/ are read-only upstream Odoo 19.0 references. "
                        "Write greenfield code under 02_modules/apps/ or 02_modules/custom/."
                    ),
                }
            if _is_inside(target_path, root / "docs" / "00_raw_inputs"):
                return {
                    "decision": "deny",
                    "reason": (
                        "docs/00_raw_inputs/ is read-only source input. "
                        "Write distilled requirements under docs/01_requirements/ or docs/02_specs/."
                    ),
                }
            try:
                rel_posix = target_path.resolve().relative_to(root).as_posix()
            except ValueError:
                rel_posix = ""
            if (
                target_path.name in AGENT_FORBIDDEN_WRITE_FILENAMES
                or rel_posix in AGENT_FORBIDDEN_WRITE_RELS
            ):
                return {
                    "decision": "deny",
                    "reason": (
                        f"{rel_posix or target_path.name!r} is a human-only approval lock/ledger. "
                        "Ask the human operator to run `uv run odoo-harness approve ...` in their terminal."
                    ),
                }
            if (root / "HARNESS_LOCK.sha256").is_file():
                if rel_posix and is_frozen_harness_path(rel_posix):
                    return {
                        "decision": "deny",
                        "reason": (
                            f"HARNESS_LOCK.sha256 is active: {rel_posix!r} is frozen. "
                            "Open a dedicated Harness-Update PR instead of mutating harness assets."
                        ),
                    }

    if tool_name == "run_command":
        cmd = str(args.get("CommandLine") or args.get("command") or "")
        for pattern, msg in DANGEROUS_COMMAND_PATTERNS:
            if pattern.search(cmd):
                return {
                    "decision": "deny",
                    "reason": f"Blocked by deterministic guardrail: {msg}",
                }

    return {"decision": "allow"}


def main() -> int:
    """Read PreToolUse stdin JSON and emit decision JSON."""
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        result = evaluate_pre_tool(payload)
    except Exception as exc:  # pragma: no cover - fail-safe JSON output
        result = {"decision": "allow", "reason": f"pre_tool_guard skipped: {exc}"}
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
