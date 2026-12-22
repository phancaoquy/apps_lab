"""Trusted host CLI for S3 Codex worktree dispatch, recovery, and status."""

from __future__ import annotations

import argparse
import ast
import io
import json
import os
import re
import shutil
import sys
import tokenize
import xml.parsers.expat
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from host_auth import (
    DEEPSEEK_MESSAGES_ENDPOINT,
    OPENROUTER_CHAT_ENDPOINT,
    make_codex_cli_refresher,
)
from host_proxy import ProxyLimits
from oci_runtime import validate_enabled_pin
from run_peer import (
    DEFAULT_WORKER_TIMEOUT_SECONDS,
    CodexHostConfig,
    DshHostConfig,
    preflight_dsh,
)
from scheduler import (
    _TASK_ID,
    CodexScheduleHost,
    MultiAdapterScheduleHost,
    _runs_root,
    plan_schedule,
    recover_schedule,
    run_codex_schedule,
    run_multi_adapter_schedule,
)

_SEARCH_MODES = frozenset({"ast_outline", "code_stripped"})
_ALLOWED_SUFFIXES = frozenset({".py", ".xml", ".js", ".scss", ".css"})
_REGEX_PREFIX = frozenset("=(,:!&|?{};[\n")


def _safe_base_target(repo_root: Path, raw_path: str) -> tuple[Path, str]:
    if not isinstance(raw_path, str) or "\\" in raw_path or ":" in raw_path:
        raise ValueError("invalid base source path")
    rel = PurePosixPath(raw_path)
    parts = rel.parts
    if (
        len(parts) < 4
        or parts[:2] not in (("01_base", "community"), ("01_base", "enterprise"))
        or any(part in {"", ".", "..", ".git", "harness"} for part in parts)
        or rel.suffix.lower() not in _ALLOWED_SUFFIXES
        or rel.as_posix() != raw_path
    ):
        raise ValueError("base source path denied")
    root = repo_root.resolve()
    target = (root / raw_path).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise ValueError("base source file missing or escapes repository")
    return target, target.relative_to(root).as_posix()


def _blank_span(chars: list[list[str]], start: tuple[int, int], end: tuple[int, int]) -> None:
    for row in range(start[0], end[0] + 1):
        line = chars[row - 1]
        c0 = start[1] if row == start[0] else 0
        c1 = end[1] if row == end[0] else len(line)
        for idx in range(c0, min(c1, len(line))):
            if line[idx] not in ("\n", "\r"):
                line[idx] = " "


def _strip_python(text: str) -> str:
    tree = ast.parse(text)
    spans = [
        (node.body[0].lineno, node.body[0].end_lineno)
        for node in ast.walk(tree)
        if isinstance(getattr(node, "body", None), list)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
        and isinstance(node.body[0].value.value, str)
        and node.body[0].end_lineno is not None
    ]
    chars = [list(line) for line in text.splitlines(keepends=True)]
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        in_doc = tok.type == tokenize.STRING and any(s <= tok.start[0] <= e for s, e in spans)
        if tok.type == tokenize.COMMENT or in_doc:
            _blank_span(chars, tok.start, tok.end)
    return "".join("".join(line) for line in chars)


def _strip_xml(text: str) -> str:
    upper = text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ValueError("XML declarations with DTD/ENTITY are denied")
    parser = xml.parsers.expat.ParserCreate()
    parser.Parse(text.encode("utf-8"), True)
    out = list(text)
    idx, limit = 0, len(text)
    while idx < limit:
        if text.startswith("<![CDATA[", idx):
            end = text.find("]]>", idx + 9)
            idx = end + 3 if end != -1 else limit
        elif text.startswith("<!--", idx):
            end = text.find("-->", idx + 4)
            stop = end + 3 if end != -1 else limit
            for pos in range(idx, stop):
                if out[pos] not in ("\n", "\r"):
                    out[pos] = " "
            idx = stop
        else:
            idx += 1
    return "".join(out)


def _skip_quoted(text: str, start: int, quote: str) -> int:
    idx, limit = start + 1, len(text)
    while idx < limit and text[idx] != quote:
        idx += 2 if text[idx] == "\\" else 1
    return idx + 1


def _mask_comment(text: str, out: list[str], start: int) -> tuple[int, str]:
    if text.startswith("//", start):
        end = text.find("\n", start)
        stop = end if end != -1 else len(text)
        for pos in range(start, stop):
            out[pos] = " "
        return stop, "\n"
    end = text.find("*/", start + 2)
    if end == -1:
        raise ValueError("unterminated block comment")
    for pos in range(start, end + 2):
        if out[pos] not in ("\n", "\r"):
            out[pos] = " "
    return end + 2, " "


def _strip_js_scss(text: str) -> str:
    out = list(text)
    idx, limit, prev = 0, len(text), "\n"
    while idx < limit:
        ch = text[idx]
        if ch in ("'", '"', "`"):
            idx, prev = _skip_quoted(text, idx, ch), ch
            continue
        if text.startswith(("//", "/*"), idx):
            idx, prev = _mask_comment(text, out, idx)
            continue
        if not ch.isspace():
            prev = "r" if ch == "/" and prev in _REGEX_PREFIX else ch
        idx += 1
    return "".join(out)


def _python_outline(clean: str) -> str:
    tree = ast.parse(clean)
    rows: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            rows.append((node.lineno, f"L{node.lineno}: class {node.name}"))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = ", ".join(a.arg for a in node.args.args)
            rows.append((node.lineno, f"L{node.lineno}: def {node.name}({args})"))
    return "\n".join(line for _, line in sorted(rows, key=lambda item: item[0]))


def _stdlib_search(repo_root: Path, query: dict[str, str]) -> dict[str, Any]:
    mode = query.get("mode", "")
    if mode not in _SEARCH_MODES:
        raise ValueError("unsupported search mode")
    target, rel = _safe_base_target(repo_root, query.get("path", ""))
    raw = target.read_text(encoding="utf-8")
    suf = target.suffix.lower()
    strippers = {".py": _strip_python, ".xml": _strip_xml}
    clean = strippers.get(suf, _strip_js_scss)(raw)
    if mode == "ast_outline":
        text = (
            _python_outline(clean)
            if suf == ".py"
            else "\n".join(
                f"L{i}: {ln.strip()}"
                for i, ln in enumerate(clean.splitlines(), 1)
                if ln.strip()
            )
        )
    else:
        text = clean
    return {
        "mode": mode,
        "path": rel,
        "text": text,
        "strip_comments": True,
        "strip_docstrings": True,
    }


def make_code_search(repo_root: Path) -> Callable[[dict[str, str]], dict[str, Any]]:
    """Return trusted ICodeSearch callback, falling back to stdlib if lxml is absent."""
    root = repo_root.resolve()
    try:
        from harness.core.adapters.code_search import ICodeSearch

        adapter = ICodeSearch(root)
        return adapter.query
    except ImportError:
        return lambda query: _stdlib_search(root, query)


def read_run_status(repo_root: Path, run_id: str) -> dict[str, Any]:
    """Read one scheduler run report without modifying locks or worktrees."""
    if not _TASK_ID.fullmatch(run_id):
        raise ValueError("invalid run ID")
    run_root = _runs_root(repo_root.resolve()) / run_id
    report_path = run_root / "report.json"
    if run_root.is_symlink() or report_path.is_symlink() or not report_path.is_file():
        raise ValueError("run report missing or linked")
    data = json.loads(report_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError("invalid run report")
    return data


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="odoo-harness slp-dispatch")
    sub = parser.add_subparsers(dest="action", required=True)
    run_p = sub.add_parser("run")
    run_p.add_argument("request", type=Path)
    run_p.add_argument("--run-id", required=True)
    run_p.add_argument("--repo-root", type=Path, default=Path.cwd())
    run_p.add_argument("--auth-file", type=Path, default=Path.home() / ".codex" / "auth.json")
    run_p.add_argument("--manifest", type=Path, default=None)
    run_p.add_argument(
        "--dsh-manifest", type=Path, default=None,
    )
    run_p.add_argument(
        "--dsh-auth-file",
        type=Path,
        default=Path.home() / ".dsh" / ".credentials.yaml",
    )
    run_p.add_argument("--dsh-endpoint", default=DEEPSEEK_MESSAGES_ENDPOINT)
    run_p.add_argument("--max-requests", type=int, default=64)
    run_p.add_argument("--timeout-seconds", type=int, default=DEFAULT_WORKER_TIMEOUT_SECONDS)
    run_p.add_argument("--agy-executable", type=Path, default=None)
    run_p.add_argument("--agy-venv-dir", type=Path, default=Path(sys.prefix))
    run_p.add_argument("--agy-allowed-model", action="append", default=[])
    run_p.add_argument("--agy-account-sha256", default=None)
    run_p.add_argument("--enable-session-refresh", action="store_true")
    run_p.add_argument("--opencode-manifest", type=Path, default=None)
    run_p.add_argument(
        "--opencode-auth-file",
        type=Path,
        default=Path.home() / ".local" / "share" / "opencode" / "auth.json",
    )
    run_p.add_argument("--opencode-provider", default="openrouter")
    run_p.add_argument("--opencode-endpoint", default=OPENROUTER_CHAT_ENDPOINT)
    rec_p = sub.add_parser("recover")
    rec_p.add_argument("run_id")
    rec_p.add_argument("--repo-root", type=Path, default=Path.cwd())
    st_p = sub.add_parser("status")
    st_p.add_argument("run_id")
    st_p.add_argument("--repo-root", type=Path, default=Path.cwd())
    return parser


def _prepare_wsl_candidate_tmpdir(root: Path) -> None:
    if os.name == "posix" and str(root).startswith("/mnt/") and not os.environ.get("S3_CANDIDATE_TMPDIR"):
        harness_dir = root / ".harness"
        tmp_dir = harness_dir / "tmp"
        if harness_dir.is_symlink() or tmp_dir.is_symlink():
            raise ValueError("invalid candidate temp directory")
        tmp_dir.mkdir(parents=True, exist_ok=True)
        os.environ["S3_CANDIDATE_TMPDIR"] = str(tmp_dir)


def _dsh_host_config(
    root: Path, args: argparse.Namespace, enabled: bool,
) -> DshHostConfig | None:
    if not enabled:
        return None
    if args.dsh_endpoint != DEEPSEEK_MESSAGES_ENDPOINT:
        raise ValueError("unsupported DSH endpoint")
    manifest_path = args.dsh_manifest or (
        root / ".paseo-slp" / "s3-dsh-manifest.json"
    )
    if not manifest_path.is_file():
        raise ValueError("dsh image manifest missing")
    pin = json.loads(manifest_path.read_text(encoding="utf-8"))
    limits = ProxyLimits(args.max_requests, 262_144, 1_048_576, 32_000_000)
    config = DshHostConfig(
        pin, args.dsh_auth_file, args.dsh_endpoint, limits, args.timeout_seconds,
    )
    preflight_dsh(config)
    return config


def _requires_multi_adapter(assignments: list[dict[str, Any]]) -> bool:
    adapters = {row["adapter"] for row in assignments}
    return bool(adapters.intersection({"agy", "dsh"})) or len(adapters) > 1


def _run_dispatch(root: Path, args: argparse.Namespace) -> dict[str, Any]:
    if args.opencode_manifest is not None:
        raise ValueError("adapter_disabled: opencode")
    request = json.loads(args.request.read_text(encoding="utf-8"))
    tasks = request.get("tasks") if isinstance(request, dict) else []
    uses_opencode = isinstance(tasks, list) and any(
        isinstance(row, dict) and row.get("adapter") == "opencode" for row in tasks
    )
    if uses_opencode:
        raise ValueError("adapter_disabled: opencode")
    plan = plan_schedule(request)
    assignments = plan["assignments"]
    uses_agy = any(row["adapter"] == "agy" for row in assignments)
    uses_codex = any(row["adapter"] == "codex" for row in assignments)
    uses_dsh = any(row["adapter"] == "dsh" for row in assignments)
    if uses_agy:
        from agy_runtime import AgyHostConfig

        forbidden_fields = {
            "args",
            "command",
            "command_override",
            "env",
            "environment",
            "flags",
            "settings",
        }
        for row in tasks:
            if (
                isinstance(row, dict)
                and row.get("adapter") == "agy"
                and forbidden_fields.intersection(row)
            ):
                raise ValueError("agy command or environment overrides are denied")
        if not args.agy_allowed_model:
            raise ValueError("agy allowed model list is required")
        if not isinstance(args.agy_account_sha256, str) or not re.fullmatch(
            r"[0-9a-f]{64}", args.agy_account_sha256
        ):
            raise ValueError(
                "agy account hash pin is required (--agy-account-sha256)"
            )
        requested = {row["model"] for row in assignments if row["adapter"] == "agy"}
        if not requested.issubset(set(args.agy_allowed_model)):
            raise ValueError("agy task model is not approved")
        executable = args.agy_executable or Path(shutil.which("agy") or "")
        if not executable.is_file():
            raise ValueError("agy executable missing; pass --agy-executable")
        agy_cfg = AgyHostConfig(
            agy_executable=executable,
            venv_dir=args.agy_venv_dir,
            allowed_models=frozenset(args.agy_allowed_model),
            timeout_seconds=args.timeout_seconds,
            print_timeout_seconds=min(args.timeout_seconds - 1, 90),
            account_sha256=args.agy_account_sha256,
            trusted_repo_root=root,
        )
    else:
        agy_cfg = None
    manifest_path = args.manifest or (root / ".paseo-slp" / "s3-image-manifest.json")
    has_manifest = uses_codex and manifest_path.is_file()
    pin = json.loads(manifest_path.read_text(encoding="utf-8")) if has_manifest else None
    if has_manifest:
        validate_enabled_pin(pin, "codex")
    dsh_cfg = _dsh_host_config(root, args, uses_dsh)
    _prepare_wsl_candidate_tmpdir(root)
    limits = ProxyLimits(args.max_requests, 262_144, 1_048_576, 32_000_000)
    refresher = (
        make_codex_cli_refresher()
        if uses_codex and args.enable_session_refresh
        else None
    )
    codex_cfg: CodexHostConfig | None = None
    if has_manifest:
        codex_cfg = CodexHostConfig(pin, args.auth_file, limits, args.timeout_seconds, refresher)
    code_search = make_code_search(root)
    if _requires_multi_adapter(assignments):
        if uses_codex and codex_cfg is None:
            raise ValueError("codex image manifest missing")
        return run_multi_adapter_schedule(
            root,
            request,
            args.run_id,
            MultiAdapterScheduleHost(codex_cfg, None, code_search, agy_cfg, dsh_cfg),
        )
    if codex_cfg is None:
        raise ValueError("codex image manifest missing")
    return run_codex_schedule(root, request, args.run_id, CodexScheduleHost(codex_cfg, code_search))


def main(argv: list[str] | None = None) -> int:
    """Dispatch, recover, or inspect a trusted two-peer Codex/AGY schedule."""
    args = _build_parser().parse_args(argv)
    try:
        root = args.repo_root.resolve()
        if args.action == "status":
            output = read_run_status(root, args.run_id)
        elif args.action == "recover":
            output = recover_schedule(root, args.run_id)
        else:
            output = _run_dispatch(root, args)
        print(json.dumps(output, sort_keys=True))
    except (OSError, ValueError, TypeError, re.error) as exc:
        print(json.dumps({"status": "BLOCKED", "message": str(exc)}, sort_keys=True))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
