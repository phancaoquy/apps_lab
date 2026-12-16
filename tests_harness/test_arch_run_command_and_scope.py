"""Executable reference validators for RunCommand, Cedar FFI, NTFS paths, and ac_contract scope."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]


def _read(rel_path: str) -> str:
    """Read a workspace UTF-8 file relative to REPO_ROOT."""
    return (REPO_ROOT / rel_path).read_text(encoding="utf-8")


@dataclass(frozen=True)
class CedarEval:
    """Compact input bundle for fail-closed Cedar evaluation."""

    tool_name: str
    matched_tools: set[str]
    diagnostics_errors: list[str]
    attrs: dict[str, object]
    required_attrs: set[str]
    provider_ok: bool
    elapsed_ms: float
    timeout_ms: float = 50.0


EXEMPT_EXCLUDE_LITERALS = frozenset({":!**/tests/golden/**", ":!**/tests/ac/**"})
META_CHARS = "`$&|><();{}@#\n\r*?[]"


@dataclass(frozen=True)
class CmdCtx:
    """Scoped context passed into single-pass RunCommand parsing."""

    unit_path: str = "02_modules/apps/x_mod"
    locked_repro_tests: tuple[str, ...] = ()


def _has_banned_meta(tok: str, *, allow_exempt: bool = True) -> bool:
    """Reject empty, control, shell, and glob metacharacter tokens outside exact exempt exclude specs."""
    if not tok or any(ord(ch) < 32 or ord(ch) == 127 for ch in tok):
        return True
    if allow_exempt and tok in EXEMPT_EXCLUDE_LITERALS:
        return False
    return any(ch in META_CHARS for ch in tok)


def _normalize_posix_relpath(raw_path: str, *, fold_case: bool = False) -> str | None:
    """Normalize relative path; reject traversal, ADS, magic pathspecs, globs, and Win32 trailing dots."""
    if not raw_path or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_path):
        return None
    if raw_path.startswith((":(", "\\\\?\\", "\\\\.\\")) or any(ch in raw_path for ch in "*?[]"):
        return None
    posix = raw_path.replace("\\", "/")
    if re.match(r"^[A-Za-z]:", posix) or posix.startswith("/") or ":" in posix:
        return None
    while posix.startswith("./"):
        posix = posix[2:]
    parts = [p for p in posix.split("/") if p not in ("", ".")]
    if not parts or ".." in parts or any(p.endswith(".") or p != p.rstrip() for p in parts):
        return None
    joined = "/".join(parts)
    return joined.lower() if fold_case else joined


def _consume_quoted_char(ch: str, quote: str, buf: list[str]) -> str:
    """Process one char inside single or double quotes, banning all shell/glob metacharacters."""
    if ch in META_CHARS:
        return "ERR"
    if ch == quote:
        return ""
    buf.append(ch)
    return quote


def _tokenize_command_checked(command: str) -> list[str] | None:
    """Tokenize CLI string; reject pwsh meta/#, unquoted \\' or \\\" escapes, and empty drops."""
    if not command or any(ord(ch) < 32 or ord(ch) == 127 for ch in command):
        return None
    tokens, buf, quote, in_token = [], [], "", False
    for idx, ch in enumerate(command):
        if quote:
            if quote == '"' and ch == '"' and idx > 0 and command[idx - 1] == "\\":
                return None
            quote = _consume_quoted_char(ch, quote, buf)
            if quote == "ERR":
                return None
            continue
        if ch in "`$&|><();{}@#" or (ch == "\\" and idx + 1 < len(command) and command[idx + 1] in ("'", '"')):
            return None
        if ch in ("'", '"'):
            quote, in_token = ch, True
            continue
        if ch.isspace():
            if in_token:
                tokens.append("".join(buf))
                buf.clear()
                in_token = False
            continue
        buf.append(ch)
        in_token = True
    return None if quote else tokens + (["".join(buf)] if in_token else [])


def _strip_cmd_and_subcmd(tokens: list[str], entry: dict[str, object]) -> list[str] | None:
    """Verify command binary and optional multi-token subcommand prefix."""
    stripped = tokens[2:] if tokens[:2] == ["uv", "run"] else list(tokens)
    if not stripped or stripped[0] != entry["cmd"]:
        return None
    rest = stripped[1:]
    subcmds = list(entry.get("allow_subcommand") or [])
    if not subcmds:
        return rest
    for sub in subcmds:
        parts = str(sub).split()
        if rest[: len(parts)] == parts:
            return rest[len(parts) :]
    return None


def _scan_run_cmd(rest: list[str], entry: dict[str, object]) -> tuple[set[str], list[str], bool] | None:
    """Single-pass scan validating flags, value args, forbid_rev_args, and `--` separator."""
    allow_flags = set(entry.get("allow_flags") or [])
    value_flags = set(entry.get("allow_value_flags") or [])
    seen_flags, pos_args, idx = set(), [], 0
    while idx < len(rest):
        tok = rest[idx]
        if tok == "--":
            if not entry.get("require_paths") or "--" in rest[idx + 1 :]:
                return None
            return seen_flags, pos_args + rest[idx + 1 :], True
        if tok in allow_flags:
            seen_flags.add(tok)
            idx += 1
            continue
        if tok in value_flags:
            if idx + 1 >= len(rest) or _has_banned_meta(rest[idx + 1], allow_exempt=False) or rest[idx + 1].startswith("-"):
                return None
            seen_flags.add(tok)
            idx += 2
            continue
        if tok.startswith("-") or entry.get("forbid_rev_args"):
            return None
        pos_args.append(tok)
        idx += 1
    return seen_flags, pos_args, False


def _path_matches_glob(norm_path: str, glob_pat: str) -> bool:
    """Match a lowercase normalized path against a flat RunCommand glob."""
    if glob_pat.startswith("**/") and glob_pat.endswith("/**"):
        seg = glob_pat[3:-3]
        return norm_path == seg or norm_path.startswith(seg + "/") or norm_path.endswith("/" + seg) or f"/{seg}/" in norm_path
    if glob_pat.endswith("/**"):
        prefix = glob_pat[:-3]
        return norm_path == prefix or norm_path.startswith(prefix + "/")
    return fnmatch.fnmatchcase(norm_path, glob_pat)


def _expand_locked_repros(ctx: CmdCtx) -> list[str]:
    """Expand unit-relative locked repro test paths strictly under normalized target_unit_path."""
    unit_path = _normalize_posix_relpath(ctx.unit_path, fold_case=True)
    if not unit_path:
        raise ValueError(f"Invalid target_unit_path: {ctx.unit_path!r}")
    out: list[str] = []
    for raw in ctx.locked_repro_tests:
        norm = _normalize_posix_relpath(raw, fold_case=True)
        if not norm or not norm.startswith(("tests/", "static/tests/")):
            raise ValueError(f"Locked repro path must be unit-relative: {raw!r}")
        if _path_matches_glob(norm, "**/tests/ac/**") or _path_matches_glob(norm, "**/tests/golden/**"):
            raise ValueError(f"Locked repro path cannot target protected dir: {raw!r}")
        out.append(f"{unit_path}/{norm}")
    return out


def _expand_cmd_globs(patterns: list[object], ctx: CmdCtx) -> list[str]:
    """Expand RunCommand path placeholders into lowercase POSIX globs."""
    unit_path = _normalize_posix_relpath(ctx.unit_path, fold_case=True)
    if not unit_path:
        raise ValueError(f"Invalid target_unit_path: {ctx.unit_path!r}")
    expanded: list[str] = []
    for raw in patterns:
        pat = str(raw).replace("\\", "/").lower()
        if pat == "<repro_test_globs>":
            expanded.append(f"{unit_path}/tests/test_bug_*.py")
        elif pat == "<locked_repro_tests>":
            expanded.extend(_expand_locked_repros(ctx))
        else:
            expanded.append(pat.replace("<target_unit_path>", unit_path))
    return expanded


def _validate_cmd_paths(pos_args: list[str], entry: dict[str, object], ctx: CmdCtx) -> bool:
    """Validate path arguments against allow_paths, exclude_paths, and configured `:!` specs."""
    req_excl = set(entry.get("require_exclude_pathspecs") or [])
    pos_paths, exclude_specs = [], set()
    for tok in pos_args:
        if tok.startswith(":!"):
            if not req_excl:
                return False
            exclude_specs.add(tok)
        elif (norm := _normalize_posix_relpath(tok, fold_case=True)) is None:
            return False
        else:
            pos_paths.append(norm)
    if not pos_paths or not req_excl.issubset(exclude_specs):
        return False
    allow_globs = _expand_cmd_globs(list(entry.get("allow_paths") or []), ctx)
    excl_globs = _expand_cmd_globs(list(entry.get("exclude_paths") or []), ctx)
    return all((not allow_globs or any(_path_matches_glob(p, g) for g in allow_globs)) and not any(_path_matches_glob(p, g) for g in excl_globs) for p in pos_paths)


def _positional_count_ok(pos_args: list[str], entry: dict[str, object]) -> bool:
    """Verify non-empty positional count rules for non-path commands."""
    if any(not p for p in pos_args):
        return False
    if entry.get("allow_unit_arg") or entry.get("allow_query_arg"):
        return len(pos_args) == 1
    if literal_args := list(entry.get("allow_literal_args") or []):
        return len(pos_args) == 1 and pos_args[0] in set(literal_args)
    return len(pos_args) == 0


def _parse_run_command(command: str | list[str], entry: dict[str, object], ctx: CmdCtx | None = None) -> bool:
    """Single-pass RunCommand reference validator across tokenizer, flags, and scoped paths."""
    tokens = _tokenize_command_checked(command) if isinstance(command, str) else list(command)
    req_excl = bool(entry.get("require_exclude_pathspecs"))
    if not tokens or any(_has_banned_meta(t, allow_exempt=req_excl) for t in tokens):
        return False
    rest = _strip_cmd_and_subcmd(tokens, entry)
    scanned = _scan_run_cmd(rest, entry) if rest is not None else None
    if scanned is None:
        return False
    seen_flags, pos_args, seen_sep = scanned
    if (entry.get("forbid_rev_args") and not seen_sep) or not set(entry.get("require_flags") or []).issubset(seen_flags):
        return False
    return _validate_cmd_paths(pos_args, entry, ctx or CmdCtx()) if entry.get("require_paths") else _positional_count_ok(pos_args, entry)


def _evaluate_cedar_fail_closed(ev: CedarEval) -> str:
    """Evaluate PreToolUse Cedar invariants fail-closed."""
    bad = ev.tool_name not in ev.matched_tools or not ev.provider_ok or bool(ev.diagnostics_errors) or not ev.required_attrs.issubset(ev.attrs) or ev.elapsed_ms > ev.timeout_ms
    return "DENY" if bad else "ALLOW"


def _canonicalize_test_node(raw_node: str, target_unit_path: str, *, strict_unit_relative: bool = False) -> str | None:
    """Normalize test node into canonical unit-relative POSIX form while rejecting protected/sibling paths."""
    if "::" not in raw_node:
        return None
    raw_file, suffix = raw_node.split("::", 1)
    norm_file = _normalize_posix_relpath(raw_file, fold_case=False)
    norm_unit = _normalize_posix_relpath(target_unit_path, fold_case=False)
    if not norm_file or not norm_unit or not suffix:
        return None
    if norm_file.lower().startswith(f"{norm_unit.lower()}/"):
        if strict_unit_relative:
            return None
        rel = norm_file[len(norm_unit) + 1 :]
    elif norm_file.lower().startswith(("tests/", "static/tests/")):
        rel = norm_file
    else:
        return None
    rel_low = rel.lower()
    if _path_matches_glob(rel_low, "**/tests/ac/**") or _path_matches_glob(rel_low, "**/tests/golden/**"):
        return None
    return f"{rel}::{suffix}"


def _check_golden_ac(ac: dict[str, object], unit_path: str | None, errors: list[str]) -> None:
    """Validate golden_fixture paths, callable/stack XOR, `:func` syntax, and null test_node."""
    ac_id = str(ac.get("ac_id", ""))
    if ac.get("test_node") is not None:
        errors.append(f"BA-SCOPE-001:golden_has_test_node:{ac_id}")
    norm_fix = _normalize_posix_relpath(str(ac.get("fixture_path") or ""), fold_case=True)
    if not norm_fix or not unit_path or not norm_fix.startswith(f"{unit_path}/tests/golden/"):
        errors.append(f"BA-SCOPE-001:fixture_outside_golden:{ac_id}")
    call_ep, stack_ep = ac.get("callable_entrypoint"), ac.get("stack_entrypoint")
    if (call_ep is not None) == (stack_ep is not None):
        errors.append(f"BA-SCOPE-001:entrypoint_xor_violation:{ac_id}")
        return
    if call_ep is not None:
        ep = str(call_ep)
        m = re.match(r"^([^:]+):([A-Za-z_][A-Za-z0-9_]*)$", ep)
        norm_ep = _normalize_posix_relpath(m.group(1), fold_case=True) if m else None
        if not m or not m.group(1).lower().endswith(".py") or not norm_ep or not unit_path or not norm_ep.startswith(f"{unit_path}/"):
            errors.append(f"BA-SCOPE-001:entrypoint_outside_unit:{ac_id}")
        if ".tests." in ep or ep.startswith("tests.") or (norm_ep and (norm_ep.startswith("tests/") or "/tests/" in norm_ep)):
            errors.append(f"BA-SCOPE-001:entrypoint_in_tests:{ac_id}")
    elif not re.match(r"^[a-z][a-z0-9_.]*:[A-Za-z_][A-Za-z0-9_]*$", str(stack_ep)):
        errors.append(f"BA-SCOPE-001:invalid_stack_entrypoint:{ac_id}")


def _validate_ac_contract_scope(contract: dict[str, object]) -> list[str]:
    """Reference ac_contract scope, DAG uniqueness, strict relative test_node, and entrypoint check."""
    errors: list[str] = []
    unit = str(contract.get("target_unit", ""))
    unit_path = _normalize_posix_relpath(str(contract.get("target_unit_path", "")), fold_case=True)
    if not unit or not unit_path or not (unit_path == unit or unit_path.endswith("/" + unit)):
        errors.append("BA-SCOPE-001:invalid_target_unit_path")
    seen_ids: set[str] = set()
    for ac in list(contract.get("acceptance_criteria") or []):
        ac_id = str(ac.get("ac_id", ""))
        if ac_id in seen_ids:
            errors.append(f"BA-AC-DAG-001:duplicate:{ac_id}")
        seen_ids.add(ac_id)
        deps = list(ac.get("depends_on") or [])
        if ac_id in deps or len(deps) != len(set(deps)):
            errors.append(f"BA-AC-DAG-001:bad_deps:{ac_id}")
        if ac.get("type") in ("unit", "property_invariant", "stack_unit"):
            if ac.get("callable_entrypoint") is not None or ac.get("stack_entrypoint") is not None:
                errors.append(f"BA-SCOPE-001:unexpected_entrypoint:{ac_id}")
            if not unit_path or _canonicalize_test_node(str(ac.get("test_node") or ""), unit_path, strict_unit_relative=True) is None:
                errors.append(f"BA-SCOPE-001:invalid_test_node:{ac_id}")
        elif ac.get("type") == "golden_fixture":
            _check_golden_ac(ac, unit_path, errors)
    return errors


def test_arch03_agents_verify_cmd_matches_config_allowlist() -> None:
    """ARCH-03: AGENTS.md verify command matches config.yaml allow_value_flags."""
    cmds = yaml.safe_load(_read("harness/config.yaml"))["hitl"]["agent_allowed_commands"]
    verify_entry = next(c for c in cmds if c.get("cmd") == "odoo-harness" and c.get("allow_subcommand") == ["verify"])
    agents_text = _read("AGENTS.md")
    m = re.search(r"treat `(uv run odoo-harness verify [^`]+)` as sole ground truth", agents_text)
    assert m is not None
    assert _parse_run_command(m.group(1).replace("<unit>", "x_mod").split(), verify_entry)
    assert not _parse_run_command(["uv", "run", "odoo-harness", "verify", "--scoped", "--fail-fast", "--format=goal"], verify_entry)
    for rel in ("harness/config.yaml", "docs/04_plans/active/aadr-00-phase0-formal-verifier-plugins.md", "docs/04_plans/active/aadr-09-micro-kernel-plugins.md"):
        assert "--flag=value" in _read(rel)


def test_qa05_qa10_qa11_run_command_cedar_and_scope() -> None:
    """QA-05, QA-10, QA-11: RunCommand parser, Cedar fail-closed eval, and ac_contract scope."""
    cmds = yaml.safe_load(_read("harness/config.yaml"))["hitl"]["agent_allowed_commands"]
    diff_entry = next(c for c in cmds if c.get("allow_subcommand") == ["diff", "log"])
    lint_entry = {"cmd": "odoo-harness", "allow_subcommand": ["lint"], "allow_flags": ["--fix"], "require_paths": True}
    ctx = CmdCtx(unit_path="02_modules/custom/x_mod")
    assert _parse_run_command("git diff -- 02_modules/custom/x_mod/models/x.py :!**/tests/golden/** :!**/tests/ac/**", diff_entry, ctx)
    for bad in (
        "git diff -- :!**/tests/golden/** :!**/tests/ac/**",
        "git diff -- 02_modules\\custom\\x_mod\\TESTS\\AC\\test_ac01.py :!**/tests/golden/** :!**/tests/ac/**",
        "git diff -- :(icase)02_modules/custom/x_mod/tests/ac/test_ac01.py :!**/tests/golden/** :!**/tests/ac/**",
        "git diff -- 02_modules/custom/x_mod/models/../tests/ac/test_ac01.py :!**/tests/golden/** :!**/tests/ac/**",
        'odoo-harness lint "02_modules/$env:USERPROFILE"',
        "odoo-harness lint \\\\?\\C:\\repo\\02_modules\\apps\\x_mod",
        "odoo-harness lint --fix=true 02_modules/apps/x_mod",
    ):
        entry = diff_entry if bad.startswith("git") else lint_entry
        assert not _parse_run_command(bad, entry, ctx)

    assert _evaluate_cedar_fail_closed(CedarEval("mcp", {"read_file"}, [], {"unit": "x"}, {"unit"}, True, 1.0)) == "DENY"
    assert _evaluate_cedar_fail_closed(CedarEval("read_file", {"read_file"}, [], {"unit": "x"}, {"unit"}, True, 55.0)) == "DENY"
    assert _evaluate_cedar_fail_closed(CedarEval("read_file", {"read_file"}, [], {"unit": "x"}, {"unit"}, True, 4.2)) == "ALLOW"

    bad = {"target_unit": "x_mod", "target_unit_path": "02_modules/apps/other_mod", "acceptance_criteria": [{"ac_id": "AC-01", "type": "golden_fixture", "fixture_path": "02_modules/apps/other_mod/tests/golden/a.json", "callable_entrypoint": "02_modules/apps/other_mod/tests/helper.py:run"}]}
    assert {"BA-SCOPE-001:invalid_target_unit_path", "BA-SCOPE-001:entrypoint_in_tests:AC-01"} <= set(_validate_ac_contract_scope(bad))


def test_qa12_qa13_qa14_command_desync_globs_and_strict_test_nodes() -> None:
    """Phase 12-14: Bare exclude dirs, \\' desync, empty args, globs, trailing dots, and strict test_node."""
    cmds = yaml.safe_load(_read("harness/config.yaml"))["hitl"]["agent_allowed_commands"]
    by_sub = {tuple(c.get("allow_subcommand") or []): c for c in cmds}
    pytest_entry = next(c for c in cmds if c["cmd"] == "pytest")
    lint_ro = next(c for c in cmds if c.get("allow_subcommand") == ["lint"] and not c.get("require_flags"))
    search_entry = by_sub[("search",)]

    assert _parse_run_command("pytest -k foo:bar 02_modules/apps/x_mod/tests/test_x.py", pytest_entry)
    assert _parse_run_command("git rev-parse --abbrev-ref HEAD", by_sub[("rev-parse",)])
    for bad_cmd, entry in (
        ("odoo-harness lint 02_modules/apps/x_mod/tests/ac", lint_ro),
        ("odoo-harness lint 02_modules/apps/x_mod/tests/ac/", lint_ro),
        ("odoo-harness lint 02_modules/apps/x_mod/tests/golden", lint_ro),
        ("odoo-harness lint 02_modules/apps/x_mod/tests/[a]c/test_ac01.py", lint_ro),
        ("odoo-harness lint 02_modules/apps/x_mod/tests/ac./new.py", lint_ro),
        ("odoo-harness lint :!foo", lint_ro),
        ("odoo-harness lint .", lint_ro),
        ("git diff 02_modules/apps/x_mod -- 02_modules/apps/x_mod :!**/tests/golden/** :!**/tests/ac/**", by_sub[("diff", "log")]),
        ("git diff 02_modules/apps/x_mod :!**/tests/golden/** :!**/tests/ac/**", by_sub[("diff", "log")]),
        (r"odoo-harness search \';id;echo'pwn'", search_entry),
        ("odoo-harness search -- --bad", search_entry),
        ('odoo-harness search ""', search_entry),
        ('pytest -k "" 02_modules/apps/x_mod/tests/test_x.py', pytest_entry),
        ("pytest -k (whoami) 02_modules/apps/x_mod/tests/test_x.py", pytest_entry),
    ):
        assert not _parse_run_command(bad_cmd, entry), f"Expected DENY for {bad_cmd!r}"

    orm_ok = {"target_unit": "x_mod", "target_unit_path": "02_modules/custom/x_mod", "acceptance_criteria": [{"ac_id": "AC-01", "type": "golden_fixture", "test_node": None, "fixture_path": "02_modules/custom/x_mod/tests/golden/a.json", "callable_entrypoint": None, "stack_entrypoint": "sale.order:action_confirm"}, {"ac_id": "AC-02", "type": "unit", "test_node": "static/tests/myWidget.test.js::S::T", "depends_on": []}]}
    assert _validate_ac_contract_scope(orm_ok) == []
    bad_scope = _validate_ac_contract_scope({"target_unit": "x_mod", "target_unit_path": "02_modules/custom/x_mod", "acceptance_criteria": [{"ac_id": "AC-01", "type": "golden_fixture", "test_node": None, "fixture_path": "02_modules/custom/x_mod/tests/golden/a.json", "callable_entrypoint": "02_modules/custom/x_mod/models/x.py", "stack_entrypoint": None}, {"ac_id": "AC-02", "type": "unit", "test_node": "02_modules/custom/x_mod/tests/test_x.py::t", "depends_on": []}]})
    assert {"BA-SCOPE-001:entrypoint_outside_unit:AC-01", "BA-SCOPE-001:invalid_test_node:AC-02"} <= set(bad_scope)
    assert _canonicalize_test_node("02_modules/custom/x_mod/static/tests/myWidget.test.js::Suite::T", "02_modules/custom/x_mod") == "static/tests/myWidget.test.js::Suite::T"
    assert _canonicalize_test_node("02_modules/custom/other_mod/tests/ac/test_ac01.py::test_x", "02_modules/custom/x_mod") is None

    verify_entry = by_sub[("verify",)]
    lint_fix = next(c for c in cmds if c.get("allow_subcommand") == ["lint"] and "--fix" in (c.get("require_flags") or []))
    for bad_glob in (
        "pytest -k test_* 02_modules/apps/x_mod/tests/test_x.py",
        "pytest -k foo[bar] 02_modules/apps/x_mod/tests/test_x.py",
        "pytest -k :!**/tests/ac/** 02_modules/apps/x_mod/tests/test_x.py",
        "odoo-harness search *",
        "odoo-harness verify --scoped x_mod --ac *",
        ["odoo-harness", "search", "foo?bar"],
    ):
        ent = pytest_entry if str(bad_glob[0] if isinstance(bad_glob, list) else bad_glob).startswith("pytest") else (verify_entry if "verify" in str(bad_glob) else search_entry)
        assert not _parse_run_command(bad_glob, ent), f"Expected global glob DENY for {bad_glob!r}"

    repro_ctx = CmdCtx(unit_path="02_modules/custom/x_mod", locked_repro_tests=("tests/test_bug_1.py",))
    assert _parse_run_command("odoo-harness lint --fix 02_modules/custom/x_mod/tests/test_x.py", lint_fix, repro_ctx)
    assert not _parse_run_command("odoo-harness lint --fix 02_modules/custom/x_mod/tests/test_bug_1.py", lint_fix, repro_ctx)
    mixed_ctx = CmdCtx(unit_path="packages/MyUnit", locked_repro_tests=("tests/test_bug_1.py",))
    assert _parse_run_command("odoo-harness lint --fix packages/MyUnit/src.py", lint_fix, mixed_ctx)
    assert not _parse_run_command("odoo-harness lint --fix packages/MyUnit/tests/test_bug_1.py", lint_fix, mixed_ctx)
    with pytest.raises(ValueError):
        _expand_locked_repros(CmdCtx(unit_path="02_modules/custom/x_mod", locked_repro_tests=("02_modules/apps/other/tests/test_x.py",)))
