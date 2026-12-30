"""Sealed interactive coordinator guard keeping workers, anchors, and HITL strict."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from harness.checks.freeze_lock import (
    FROZEN_FILES,
    FROZEN_PREFIXES,
    is_frozen_harness_path,
)
from harness.checks.text_policy import check_unsolicited_text_file_write
from harness.hooks.pre_tool_guard.legacy_guard import (
    AGENT_FORBIDDEN_WRITE_FILENAMES,
    AGENT_FORBIDDEN_WRITE_RELS,
    DANGEROUS_COMMAND_PATTERNS,
    _check_legacy_write,
    _normalize_cmd,
)
from harness.hooks.pre_tool_guard.path_scope import match_any_glob

INTERACTIVE_COORDINATOR_TOOLS = frozenset(
    {
        "call_mcp_tool",
        "list_resources",
        "read_resource",
        "search_web",
        "ask_question",
        "update_steps",
        "exit_plan_mode",
        "enter_plan_mode",
        "invoke_subagent",
        "define_subagent",
        "manage_subagents",
        "send_message",
        "manage_task",
        "schedule",
        "run_workflow",
        "swarm",
    }
)
INTERACTIVE_FILE_TOOLS = frozenset(
    {"read_file", "write_file", "edit_file", "run_command"}
)

STATE_LEDGER_WRITE_RELS = frozenset(
    {
        "docs/06_project/tasks.json",
        "docs/06_project/features.json",
        "docs/06_project/timeline.jsonl",
    }
)
_FROZEN_FILES_CF = frozenset(name.casefold() for name in FROZEN_FILES)
_FROZEN_PREFIXES_CF = tuple(prefix.casefold() for prefix in FROZEN_PREFIXES)
_FORBIDDEN_NAMES_CF = frozenset(
    name.casefold() for name in AGENT_FORBIDDEN_WRITE_FILENAMES
)
_FORBIDDEN_RELS_CF = frozenset(
    rel.casefold() for rel in (AGENT_FORBIDDEN_WRITE_RELS | STATE_LEDGER_WRITE_RELS)
)
_READ_DENY_PREFIXES = ("01_base", "01_enterprise")
_WRITE_DENY_PREFIXES = (
    "01_base",
    "01_enterprise",
    "docs/00_raw_inputs",
    ".git",
    ".agents/skills",
    ".harness",
)
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_DRIVE_RE = re.compile(r"^[A-Za-z]:/")
_FROZEN_SHELL_TARGET = (
    r"(?:\.ruff\.toml|\.pylintrc(?:-mandatory)?|pyproject\.toml|package\.json"
    r"|eslint\.config\.cjs|prettier\.config\.cjs|\.pre-commit-config\.yaml"
    r"|\.github[/\\]workflows|scripts[/\\]|docker[/\\])"
)
SEALED_INTERACTIVE_COMMAND_PATTERNS = (
    (
        re.compile(
            rf"(?:\b(?:rm|del|ri|Remove-Item|mv|mi|Move-Item|cp|cpi|Copy-Item|"
            rf"Set-Content|sc|Add-Content|ac|Out-File|New-Item|ni|tee|Tee-Object|"
            rf"touch|truncate|chmod|chown)\b[^\n]*{_FROZEN_SHELL_TARGET}"
            rf"|\bsed\s+-i[^\n]*{_FROZEN_SHELL_TARGET}"
            rf"|>>?\s*[\"']?[^\"'\s]*{_FROZEN_SHELL_TARGET})",
            re.IGNORECASE,
        ),
        "frozen harness configuration/scripts cannot be mutated via shell.",
    ),
    (
        re.compile(
            r"\b(?:Get-Content|gc|cat|type|head|tail|more|less|Select-String|sls)\b[^\n]*"
            r"(?:01_base|01_enterprise|tests[/\\](?:golden|ac)|\.dsh[/\\]\.credentials|\.codex[/\\]auth\.json)",
            re.IGNORECASE,
        ),
        (
            "direct shell read of protected Odoo base, blackbox tests, "
            "or credential files is blocked."
        ),
    ),
)


def _external_read_roots() -> tuple[Path, ...]:
    home = Path.home()
    return (
        home / ".gemini" / "antigravity-cli" / "builtin" / "skills",
        home / ".gemini" / "antigravity-cli" / "mcp",
        home / ".gemini" / "antigravity-cli" / "brain",
        home / ".gemini" / "config" / "skills",
        home / ".gemini" / "config" / "plugins",
        home / ".agents" / "skills",
    )


def _external_write_roots() -> tuple[Path, ...]:
    return (Path.home() / ".gemini" / "antigravity-cli" / "brain",)


def _deny(reason: str) -> dict[str, str]:
    return {"decision": "deny", "reason": reason}


def _extract_path_arg(args: dict[str, Any]) -> str:
    val = args.get("Path") or args.get("TargetFile") or args.get("file_path") or ""
    return val if isinstance(val, str) else ""


def _validate_raw_path_syntax(raw: str) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return "Empty path is denied."
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        return "Control bytes in path are denied."
    if raw.startswith(("\\\\", "//")):
        return "UNC and Windows device paths are denied."
    if raw.startswith((":(", ":!(")):
        return "Git magic pathspecs are denied."
    slash = raw.replace("\\", "/")
    check_ads = slash[2:] if _DRIVE_RE.match(slash) else slash
    if ":" in check_ads:
        return (
            "NTFS Alternate Data Streams or drive colons inside "
            "relative paths are denied."
        )
    for seg in slash.split("/"):
        if seg not in {"", ".", ".."} and seg[-1] in {".", " "}:
            return f"Trailing dot or space in path segment {seg!r} is denied."
    return None


def _try_repo_relative(raw: str, root: Path) -> str | None:
    slash = raw.replace("\\", "/")
    root_res = root.resolve()
    cand = Path(slash) if Path(slash).is_absolute() else (root_res / slash)
    resolved = cand.resolve(strict=False)
    try:
        return resolved.relative_to(root_res).as_posix()
    except ValueError:
        return None


def _is_allowed_external_path(raw: str, *, allow_write: bool) -> bool:
    slash = raw.replace("\\", "/")
    cand = Path(slash)
    if not cand.is_absolute():
        return False
    resolved = cand.resolve(strict=False)
    roots = _external_write_roots() if allow_write else _external_read_roots()
    return any(resolved.is_relative_to(base.resolve(strict=False)) for base in roots)


def _has_prefix(rel_cf: str, prefixes: tuple[str, ...]) -> bool:
    return any(rel_cf == p or rel_cf.startswith(p + "/") for p in prefixes)


def _is_secret_filename(rel_posix: str) -> bool:
    name_cf = rel_posix.rsplit("/", 1)[-1].casefold()
    if name_cf == ".env" or name_cf == ".credentials.yaml":
        return True
    if name_cf.startswith(".env.") and name_cf != ".env.example":
        return True
    return name_cf.endswith((".pem", ".key"))


def _check_interactive_read(root: Path, raw_path: str) -> dict[str, str]:
    err = _validate_raw_path_syntax(raw_path)
    if err is not None:
        return _deny(err)
    rel_posix = _try_repo_relative(raw_path, root)
    if rel_posix is None:
        if _is_allowed_external_path(raw_path, allow_write=False):
            return {"decision": "allow"}
        return _deny(
            f"Read path {raw_path!r} resolves outside allowed repository roots."
        )
    rel_cf = rel_posix.casefold()
    if _has_prefix(rel_cf, _READ_DENY_PREFIXES):
        return _deny(
            "Direct raw reads on 01_base/ and 01_enterprise/ are blocked; "
            "use odoo-harness search."
        )
    if match_any_glob(
        rel_posix,
        ["**/tests/golden/**", "**/tests/ac/**", "**/tests/golden", "**/tests/ac"],
        case_insensitive=True,
    ):
        return _deny(f"Blackbox fixture read denied: {rel_posix!r}.")
    if rel_cf == ".harness" or (
        rel_cf.startswith(".harness/")
        and not rel_cf.startswith((".harness/evidence/", ".harness/runs/"))
    ):
        return _deny(f"Internal harness read denied: {rel_posix!r}.")
    if _is_secret_filename(rel_posix):
        return _deny(f"Secret/credential file read denied: {rel_posix!r}.")
    return {"decision": "allow"}


def _is_frozen_casefold(rel_posix: str) -> bool:
    rel_cf = rel_posix.casefold()
    if is_frozen_harness_path(rel_posix) or rel_cf in _FROZEN_FILES_CF:
        return True
    return any(rel_cf.startswith(prefix) for prefix in _FROZEN_PREFIXES_CF)


def _is_locked_spec_write(root: Path, rel_posix: str) -> bool:
    parts = rel_posix.split("/")
    rel_cf = rel_posix.casefold()
    if len(parts) >= 4 and rel_cf.startswith("docs/02_specs/"):
        unit = parts[2]
        spec_dir = root / "docs" / "02_specs" / unit
        if (spec_dir / "approval_lock.json").is_file() or (
            spec_dir / "APPROVED.lock"
        ).is_file():
            return True
    if (
        len(parts) == 3
        and rel_cf.startswith("docs/01_requirements/")
        and parts[2].lower().endswith(".md")
    ):
        unit = parts[2][:-3]
        spec_dir = root / "docs" / "02_specs" / unit
        return (spec_dir / "approval_lock.json").is_file() or (
            spec_dir / "APPROVED.lock"
        ).is_file()
    if (
        len(parts) == 3
        and rel_cf.startswith("docs/02_specs/")
        and parts[2].lower().endswith(".md")
    ):
        unit = parts[2][:-3]
        spec_dir = root / "docs" / "02_specs" / unit
        return (spec_dir / "approval_lock.json").is_file() or (
            spec_dir / "APPROVED.lock"
        ).is_file()
    return False


def _check_interactive_write(
    root: Path,
    raw_path: str,
    *,
    tool_name: str = "write_file",
) -> dict[str, str]:
    err = _validate_raw_path_syntax(raw_path)
    if err is not None:
        return _deny(err)
    rel_posix = _try_repo_relative(raw_path, root)
    if rel_posix is None:
        if _is_allowed_external_path(raw_path, allow_write=True):
            return {"decision": "allow"}
        return _deny(f"Write path {raw_path!r} resolves outside repository root.")
    rel_cf = rel_posix.casefold()
    name_cf = rel_posix.rsplit("/", 1)[-1].casefold()
    if _has_prefix(rel_cf, _WRITE_DENY_PREFIXES):
        return _deny(f"Write to protected path {rel_posix!r} is denied.")
    if _is_frozen_casefold(rel_posix):
        return _deny(f"HARNESS_LOCK.sha256 is active: {rel_posix!r} is frozen.")
    if name_cf in _FORBIDDEN_NAMES_CF or rel_cf in _FORBIDDEN_RELS_CF:
        return _deny(
            f"Write to human-only lock or CLI-managed ledger {rel_posix!r} is denied."
        )
    if _is_locked_spec_write(root, rel_posix):
        return _deny(f"Spec {rel_posix!r} is locked by approval_lock.json.")
    text_deny = check_unsolicited_text_file_write(rel_posix, root, tool_name)
    if text_deny is not None:
        return text_deny
    legacy_deny = _check_legacy_write(root, raw_path, tool_name=tool_name)
    return legacy_deny if legacy_deny is not None else {"decision": "allow"}


def _check_interactive_command(cmd: str) -> dict[str, str]:
    if not isinstance(cmd, str) or not cmd.strip():
        return _deny("Empty command string is denied.")
    if _CONTROL_RE.search(cmd):
        return _deny("Control bytes in command string are denied.")
    cmd = _normalize_cmd(cmd)
    for pattern, msg in (
        *DANGEROUS_COMMAND_PATTERNS,
        *SEALED_INTERACTIVE_COMMAND_PATTERNS,
    ):
        if pattern.search(cmd):
            return _deny(f"Blocked by deterministic guardrail: {msg}")
    return {"decision": "allow"}


def evaluate_interactive_sealed_pre_tool(
    payload: dict[str, Any],
    root: Path,
) -> dict[str, str]:
    """Evaluate PreToolUse for sealed interactive sessions and spawned subagents."""
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return _deny("Malformed PreToolUse payload.")
    tool_name = str(tool_call.get("name") or "")
    args = tool_call.get("args")
    if not tool_name or not isinstance(args, dict):
        return _deny(f"Unlisted or malformed tool call {tool_name!r}.")
    if tool_name in INTERACTIVE_COORDINATOR_TOOLS:
        return {"decision": "allow"}
    if tool_name == "read_file":
        return _check_interactive_read(root, _extract_path_arg(args))
    if tool_name in {"write_file", "edit_file"}:
        return _check_interactive_write(root, _extract_path_arg(args), tool_name=tool_name)
    if tool_name == "run_command":
        raw_cmd = args.get("CommandLine") or args.get("command") or ""
        return _check_interactive_command(raw_cmd if isinstance(raw_cmd, str) else "")
    return _deny(f"Unlisted or malformed tool call {tool_name!r}.")


__all__ = [
    "INTERACTIVE_COORDINATOR_TOOLS",
    "INTERACTIVE_FILE_TOOLS",
    "evaluate_interactive_sealed_pre_tool",
]
