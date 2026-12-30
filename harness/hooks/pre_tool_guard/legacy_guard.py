"""Legacy Stage 1 PreToolUse fallback for non-agent interactive local sessions."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import cast

from harness.checks.freeze_lock import is_frozen_harness_path
from harness.checks.text_policy import check_unsolicited_text_file_write
from harness.config import get_specs_dir

AGENT_FORBIDDEN_WRITE_FILENAMES = {
    "APPROVED.lock",
    "approval_lock.json",
    "approval_lock.json.sig",
    "design_contract.json",
    "design_contract.json.sig",
    "decisions.jsonl",
    "allowed_signers",
    "HARNESS_LOCK.sha256",
    "CODEOWNERS",
    "approvals.jsonl",
}
AGENT_FORBIDDEN_WRITE_RELS = {
    "docs/06_project/approvals.jsonl",
    "docs/06_project/module_releases.jsonl",
    "project/approvals.jsonl",
    ".github/CODEOWNERS",
    ".github/allowed_signers",
    "HARNESS_LOCK.sha256",
}

_GIT_GLOBAL_FLAGS = r"(?:\s+(?:-[Cc]\s+\S+|--(?:git-dir|work-tree)(?:=|\s+)\S+|--no-pager))*\s+"
_SHELL_MUTATORS = r"(?:rm|del|ri|Remove-Item|mv|mi|Move-Item|cp|cpi|Copy-Item|Set-Content|sc|Add-Content|ac|Out-File|New-Item|ni|tee|Tee-Object|touch|truncate|chmod|chown)"


def _normalize_cmd(cmd: str) -> str:
    return re.sub(r"(?:\\|`)\r?\n", " ", cmd)


def _malformed_payload(payload: dict[str, object]) -> bool:
    tool_call = payload.get("toolCall")
    return not isinstance(tool_call, dict) or (
        "args" in tool_call and not isinstance(tool_call["args"], dict)
    )

DANGEROUS_COMMAND_PATTERNS = (
    (re.compile(r"--no-verify\b"), "do not bypass pre-commit hooks (--no-verify)."),
    (re.compile(r"\bgit" + _GIT_GLOBAL_FLAGS + r"push\b"), "direct/force git push is blocked; pushing to remote is a human-only release action."),
    (re.compile(r"\brm\b[^\n]*(?:-(?:[a-zA-Z]*r[a-zA-Z]*f|[a-zA-Z]*f[a-zA-Z]*r)\b|(?:--recursive\b[^\n]*--force\b|--force\b[^\n]*--recursive\b))"), "destructive recursive force delete (rm -rf) is blocked."),
    (re.compile(r"\b(?:Remove-Item|ri|del)\b[^\n]*(?:-Recurse\b[^\n]*-Force\b|-Force\b[^\n]*-Recurse\b)", re.IGNORECASE), "destructive Remove-Item -Recurse -Force is blocked."),
    (re.compile(r"\bgit" + _GIT_GLOBAL_FLAGS + r"reset\s+--hard\b"), "destructive git reset --hard is blocked."),
    (re.compile(r"\bgit" + _GIT_GLOBAL_FLAGS + r"clean\b[^\n]*-[a-zA-Z]*f"), "destructive git clean -f is blocked."),
    (re.compile(r"\bgit" + _GIT_GLOBAL_FLAGS + r"branch\b[^\n]*\s-D\b"), "destructive git branch -D is blocked."),
    (re.compile(r"(?:\bodoo-harness\b|\bharness\.cli\b)[^\n]*\bapprove\b"), "human-only approval gate: agents cannot execute `odoo-harness approve`."),
    (re.compile(r"(?:\bodoo-harness\b|\bharness\.cli\b)[^\n]*\bharness\s+unlock\b"), "human-only gate: agents cannot execute `odoo-harness harness unlock`."),
    (re.compile(r"(?:\bmemory_lock\b[^\n]*\b(?:unseal_harness|approve_artifact)\b|\b(?:unseal_harness|approve_artifact)\s*\()"), "human-only gate: agents cannot invoke approval or unseal functions."),
    (re.compile(r"(?:\bodoo-harness\b|\bharness\.cli\b)[^\n]*\breview\s+decide\b"), "human-only HITL-4/5 gate: agents cannot execute `odoo-harness review decide`."),
    (re.compile(r"(?:\bodoo-harness\b|\bharness\.cli\b)[^\n]*\bfsm\s+unlock\b"), "human-only HITL-3 gate: agents cannot execute `odoo-harness fsm unlock`."),
    (re.compile(r"(?:\bodoo-harness\b|\bharness\.cli\b)[^\n]*\bfsm\s+abort\b[^\n]*--keep-main\b"), "human-only gate: agents cannot execute `odoo-harness fsm abort --keep-main`."),
    (re.compile(r"(?:\bodoo-harness\b|\bharness\.cli\b)[^\n]*\btask\b[^\n]*\bdone\b[^\n]*--no-require-verified\b"), "--no-require-verified is blocked; task completion requires verified Stage 1 evidence."),
    (
        re.compile(
            r"(?:\b" + _SHELL_MUTATORS + r"\b[^\n]*(?:APPROVED\.lock|approval_lock\.json(?:\.sig)?|design_contract\.json(?:\.sig)?|decisions\.jsonl|HARNESS_LOCK\.sha256|(?:docs[/\\]06_project|project)[/\\]approvals\.jsonl|\.github[/\\](?:CODEOWNERS|allowed_signers))"
            r"|\bsed\s+-i[^\n]*(?:APPROVED\.lock|approval_lock\.json(?:\.sig)?|design_contract\.json(?:\.sig)?|decisions\.jsonl|HARNESS_LOCK\.sha256|(?:docs[/\\]06_project|project)[/\\]approvals\.jsonl|\.github[/\\](?:CODEOWNERS|allowed_signers))"
            r"|>>?\s*[\"']?[^\"'\s]*(?:APPROVED\.lock|approval_lock\.json(?:\.sig)?|design_contract\.json(?:\.sig)?|decisions\.jsonl|HARNESS_LOCK\.sha256|(?:docs[/\\]06_project|project)[/\\]approvals\.jsonl|\.github[/\\](?:CODEOWNERS|allowed_signers)))",
            re.IGNORECASE,
        ),
        "approval locks and ledgers are human-owned; shell mutations are blocked.",
    ),
    (
        re.compile(
            r"(?:\b" + _SHELL_MUTATORS + r"\b[^\n]*(?:(?:^|[\s\"'\\./])harness[/\\]|\.agents[/\\]hooks\.json|docs[/\\]02_specs[/\\]templates[/\\])"
            r"|\bsed\s+-i[^\n]*(?:harness[/\\]|\.agents[/\\]hooks\.json|docs[/\\]02_specs[/\\]templates)"
            r"|>>?\s*[\"']?[^\"'\s]*(?:harness[/\\]|\.agents[/\\]hooks\.json|docs[/\\]02_specs[/\\]templates))",
            re.IGNORECASE,
        ),
        "frozen harness assets cannot be mutated via shell.",
    ),
    (
        re.compile(
            r"(?:\b" + _SHELL_MUTATORS + r"\b[^\n]*(?:01_base|01_enterprise|docs[/\\]00_raw_inputs)"
            r"|\bsed\s+-i[^\n]*(?:01_base|01_enterprise|docs[/\\]00_raw_inputs)"
            r"|>>?\s*[\"']?[^\"'\s]*(?:01_base|01_enterprise|docs[/\\]00_raw_inputs))",
            re.IGNORECASE,
        ),
        "01_base/, 01_enterprise/, and docs/00_raw_inputs/ are read-only; shell mutations are blocked.",
    ),
)


def _is_inside(target: Path, parent: Path) -> bool:
    try:
        target.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _active_debug_lock_reason(root: Path, mod_name: str, sub_rel: str) -> str | None:
    prod_roots = ("models/", "domain/", "views/", "controllers/", "static/", "wizard/", "wizards/", "report/", "reports/")
    if not sub_rel.startswith(prod_roots):
        return None
    debug_dir = root / ".harness" / "debug"
    if not debug_dir.is_dir():
        return None
    for json_file in sorted(debug_dir.glob("*.json")):
        try:
            data = json.loads(json_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if data.get("module") == mod_name and data.get("status") in {"OPEN", "RED_CONFIRMED"}:
            return (
                f"Active debug session {data.get('bug_id')!r} for {mod_name!r} is in "
                f"status {data.get('status')!r}. Complete repro before editing production code."
            )
    return None


def _check_legacy_write(
    root: Path,
    raw_path: str,
    *,
    tool_name: str = "write_file",
) -> dict[str, str] | None:
    target_path = Path(raw_path)
    if not target_path.is_absolute():
        target_path = root / target_path
    if _is_inside(target_path, root / "01_base") or _is_inside(target_path, root / "01_enterprise"):
        return {"decision": "deny", "reason": "01_base/ and 01_enterprise/ are read-only upstream Odoo references."}
    if _is_inside(target_path, root / "docs" / "00_raw_inputs"):
        return {"decision": "deny", "reason": "docs/00_raw_inputs/ is read-only source input."}
    try:
        rel_posix = target_path.resolve().relative_to(root).as_posix()
    except ValueError:
        rel_posix = ""
    if target_path.name in AGENT_FORBIDDEN_WRITE_FILENAMES or rel_posix in AGENT_FORBIDDEN_WRITE_RELS:
        return {"decision": "deny", "reason": f"{rel_posix or target_path.name!r} is a human-only approval lock/ledger."}
    if (root / "HARNESS_LOCK.sha256").is_file() and rel_posix and is_frozen_harness_path(rel_posix):
        return {"decision": "deny", "reason": f"HARNESS_LOCK.sha256 is active: {rel_posix!r} is frozen."}
    if rel_posix:
        text_deny = check_unsolicited_text_file_write(rel_posix, root, tool_name)
        if text_deny is not None:
            return text_deny
    parts = rel_posix.split("/")
    if len(parts) >= 4 and parts[0] == "02_modules" and parts[1] in {"apps", "custom"}:
        mod_name, sub_rel = parts[2], "/".join(parts[3:])
        spec_mod_dir = get_specs_dir(root) / mod_name
        has_lock = (spec_mod_dir / "approval_lock.json").is_file() or (spec_mod_dir / "APPROVED.lock").is_file()
        if sub_rel.startswith(("tests/golden/", "tests/ac/")) and has_lock:
            return {"decision": "deny", "reason": f"{rel_posix!r} is protected by {mod_name} approval lock."}
        dbg_reason = _active_debug_lock_reason(root, mod_name, sub_rel)
        if dbg_reason:
            return {"decision": "deny", "reason": dbg_reason}
    return None


def _check_legacy_read(root: Path, raw_path: str) -> dict[str, str] | None:
    target_path = Path(raw_path)
    if not target_path.is_absolute():
        target_path = root / target_path
    if _is_inside(target_path, root / "01_base") or _is_inside(target_path, root / "01_enterprise"):
        return {"decision": "deny", "reason": "Direct raw reads on 01_base/ and 01_enterprise/ are blocked; use odoo-harness search."}
    try:
        rel_posix = target_path.resolve().relative_to(root).as_posix()
    except ValueError:
        return None
    norm = f"/{rel_posix.lower()}"
    if "/tests/golden/" in norm or "/tests/ac/" in norm or norm.endswith(("/tests/golden", "/tests/ac")):
        return {"decision": "deny", "reason": f"Blackbox fixture read denied: {rel_posix!r}."}
    return None


def evaluate_legacy_pre_tool(payload: dict[str, object], root: Path) -> dict[str, str]:
    """Evaluate legacy Stage 1 guardrails when Cedar enforcement is inactive."""
    if _malformed_payload(payload):
        return {"decision": "deny", "reason": "Malformed PreToolUse payload."}
    tool_call = cast(dict[str, object], payload.get("toolCall"))
    tool_name = str(tool_call.get("name", ""))
    args = tool_call.get("args") or {}
    if tool_name == "read_file":
        raw_path = args.get("Path") or args.get("TargetFile") or args.get("file_path") or ""
        if isinstance(raw_path, str) and raw_path.strip():
            denied = _check_legacy_read(root, raw_path)
            if denied is not None:
                return denied
    if tool_name in {"write_file", "edit_file"}:
        raw_path = args.get("Path") or args.get("TargetFile") or args.get("file_path") or ""
        if isinstance(raw_path, str) and raw_path.strip():
            denied = _check_legacy_write(root, raw_path, tool_name=tool_name)
            if denied is not None:
                return denied
    if tool_name == "run_command":
        cmd = str(args.get("CommandLine") or args.get("command") or "")
        for pattern, msg in DANGEROUS_COMMAND_PATTERNS:
            if pattern.search(_normalize_cmd(cmd)):
                return {"decision": "deny", "reason": f"Blocked by deterministic guardrail: {msg}"}
    return {"decision": "allow"}
