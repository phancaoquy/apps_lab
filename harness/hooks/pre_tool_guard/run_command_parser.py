"""Strict shell=False argv tokenizer and flag-allowlisted RunCommand Cedar evaluator."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from harness.core.plugin_loader import Plugin
from harness.hooks.pre_tool_guard.path_scope import (
    GuardEnv,
    _assigned_writable_paths,
    collect_forbidden_writes,
    discover_unit_targets,
    load_ac_write_scope,
    match_any_glob,
    normalize_canonical_path,
)

META_CHARS = set("$;&|><(){}[]*?@#\n\r`")
LITERAL_EXCLUDES = frozenset({":!**/tests/golden/**", ":!**/tests/ac/**"})


def _scan_unquoted(cmd: str, start: int) -> tuple[str | None, int, str | None]:
    buf: list[str] = []
    idx = start
    while idx < len(cmd) and cmd[idx] != " ":
        ch = cmd[idx]
        if ord(ch) < 32 or ord(ch) == 127:
            return None, idx, "ASCII control character in command is denied."
        if ch == "\\" and idx + 1 < len(cmd) and cmd[idx + 1] in {"'", '"'}:
            return None, idx, "Unquoted backslash quote escape is denied."
        if ch in {"'", '"'}:
            inner, idx, err = _scan_quoted(cmd, idx + 1, ch)
            if err or inner is None:
                return None, idx, err
            buf.append(inner)
            continue
        buf.append(ch)
        idx += 1
    tok = "".join(buf)
    if tok not in LITERAL_EXCLUDES and any(c in META_CHARS for c in tok):
        return None, idx, f"Disallowed shell/glob metacharacter in token {tok!r}."
    return tok, idx, None


def _scan_quoted(cmd: str, start: int, quote: str) -> tuple[str | None, int, str | None]:
    buf: list[str] = []
    idx = start
    while idx < len(cmd):
        ch = cmd[idx]
        if ord(ch) < 32 or ord(ch) == 127:
            return None, idx, "ASCII control character inside quoted token is denied."
        if quote == '"' and ch == "\\" and idx + 1 < len(cmd) and cmd[idx + 1] == '"':
            return None, idx, 'Escaped quote inside double-quoted argument is denied.'
        if ch == quote:
            return "".join(buf), idx + 1, None
        if ch in META_CHARS:
            return None, idx, f"Disallowed shell/glob metacharacter {ch!r} inside quotes."
        buf.append(ch)
        idx += 1
    return None, idx, "Unclosed quote in command string."


def tokenize_command(cmd: str) -> tuple[list[str] | None, str | None]:
    """Tokenize command strictly without shell=True, rejecting metacharacters and empty tokens."""
    if not isinstance(cmd, str) or not cmd.strip():
        return None, "Empty command string."
    if any(ord(c) < 32 or ord(c) == 127 for c in cmd):
        return None, "Control bytes in command string are denied."
    tokens: list[str] = []
    idx = 0
    n = len(cmd)
    while idx < n:
        while idx < n and cmd[idx] == " ":
            idx += 1
        if idx >= n:
            break
        if cmd[idx] in {"'", '"'} and idx + 1 < n and cmd[idx + 1] == cmd[idx]:
            return None, "Empty quoted argument is denied."
        tok, idx, err = _scan_unquoted(cmd, idx)
        if err or tok is None:
            return None, err or "Tokenizer error."
        if not tok:
            return None, "Empty command argument is denied."
        tokens.append(tok)
    return tokens, None


def _expand_rule_globs(
    patterns: list[str],
    unit_path: str,
    plugins: list[Plugin],
    fsm_ctx: dict[str, Any],
) -> list[str]:
    repro = [
        f"{unit_path}/{g}" if unit_path else str(g)
        for p in plugins
        for g in p.manifest.get("repro_test_globs", [])
    ] or ([f"{unit_path}/tests/test_bug_*.py"] if unit_path else ["**/tests/test_bug_*.py"])
    locked = [str(x) for x in fsm_ctx.get("locked_repro_tests", [])]
    expanded: list[str] = []
    for pat in patterns:
        if pat == "<repro_test_globs>":
            expanded.extend(repro)
        elif pat == "<locked_repro_tests>":
            expanded.extend(locked)
        elif unit_path:
            expanded.append(pat.replace("<target_unit_path>", unit_path))
        elif "<target_unit_path>" not in pat:
            expanded.append(pat)
    return expanded


def _consume_flags_and_positionals(
    rest: list[str],
    rule: dict[str, Any],
) -> tuple[list[str] | None, bool, bool]:
    """Return (positionals, rev_or_bad_flag, seen_double_dash)."""
    allow_flags = set(rule.get("allow_flags", []))
    allow_val = set(rule.get("allow_value_flags", []))
    req_flags = set(rule.get("require_flags", []))
    seen_flags: set[str] = set()
    positionals: list[str] = []
    seen_dd = False
    has_pre_dd_pos = False
    idx = 0
    while idx < len(rest):
        tok = rest[idx]
        if tok == "--" and not seen_dd:
            if not rule.get("require_paths"):
                return None, True, False
            seen_dd = True
            idx += 1
            continue
        if not seen_dd and tok.startswith("-"):
            if tok in allow_flags:
                seen_flags.add(tok)
                idx += 1
                continue
            if tok in allow_val and idx + 1 < len(rest) and not rest[idx + 1].startswith("-"):
                seen_flags.add(tok)
                idx += 2
                continue
            return None, True, seen_dd
        if not seen_dd:
            has_pre_dd_pos = True
        positionals.append(tok)
        idx += 1
    if not req_flags.issubset(seen_flags):
        return None, True, seen_dd
    if rule.get("forbid_rev_args") and seen_dd and has_pre_dd_pos:
        return None, True, seen_dd
    return positionals, False, seen_dd


def _match_subcommand(rest: list[str], rule: dict[str, Any]) -> list[str] | None:
    subs = [str(s) for s in rule.get("allow_subcommand", [])]
    if not subs:
        return rest
    for sub in sorted(subs, key=lambda s: -len(s.split())):
        parts = sub.split()
        if rest[: len(parts)] == parts:
            return rest[len(parts) :]
    return None


def _validate_rule_paths(
    pos: list[str],
    rule: dict[str, Any],
    unit: str,
    context: dict[str, Any],
) -> tuple[bool, bool, bool]:
    """Return (paths_ok, eff_ok, uses_bad_path)."""
    repo_root: Path = context["repo_root"]
    plugins: list[Plugin] = context["plugins"]
    fsm_ctx: dict[str, Any] = context["fsm_ctx"]
    unit_targets: dict[str, str] = context["unit_targets"]
    forbidden: list[str] = context["forbidden"]
    unit_path = unit_targets.get(unit, "")
    excl_specs = [t for t in pos if t.startswith(":!")]
    pos_paths = [t for t in pos if not t.startswith(":!")]
    req_excl = list(rule.get("require_exclude_pathspecs", []))
    uses_bad_path = bool(excl_specs and not req_excl) or bool(req_excl and sorted(excl_specs) != sorted(req_excl))
    assigned_paths, assigned_err = _assigned_writable_paths()
    if assigned_err is not None:
        return False, False, uses_bad_path
    mutating_globs = (
        _expand_rule_globs(list(rule.get("mutating_paths", [])), unit_path, plugins, fsm_ctx)
        if rule.get("mutating_paths") else []
    )

    allow_globs = _expand_rule_globs(list(rule.get("allow_paths", [])), unit_path, plugins, fsm_ctx)
    excl_globs = _expand_rule_globs(list(rule.get("exclude_paths", [])), unit_path, plugins, fsm_ctx) + forbidden
    if not pos_paths:
        return False, False, uses_bad_path

    allowed_ws, exclude_ws = load_ac_write_scope(repo_root, unit, unit_path)
    for path_arg in pos_paths:
        rel, err = normalize_canonical_path(path_arg, repo_root)
        if err or rel is None or match_any_glob(rel, excl_globs, case_insensitive=True) or not match_any_glob(rel, allow_globs):
            return False, False, uses_bad_path
        if rule.get("scoped_mutating"):
            in_ws = (not allowed_ws or match_any_glob(rel, allowed_ws)) and not match_any_glob(
                rel, exclude_ws + forbidden, case_insensitive=True
            )
            in_ws = in_ws and (not mutating_globs or match_any_glob(rel, mutating_globs))
            in_ws = in_ws and (
                assigned_paths is None
                or any(
                    (rel.casefold() + "/").startswith(p.casefold().rstrip("/") + "/")
                    for p in assigned_paths
                )
            )
            if not in_ws:
                return True, False, uses_bad_path
    return True, True, uses_bad_path


def _eval_positionals(
    pos: list[str],
    rule: dict[str, Any],
    unit: str,
    context: dict[str, Any],
) -> tuple[bool, bool, bool] | None:
    if rule.get("allow_query_arg"):
        return (True, True, False) if (len(pos) == 1 and not pos[0].startswith(":!")) else None
    if rule.get("allow_literal_args"):
        return (True, True, False) if (len(pos) == 1 and pos[0] in set(rule.get("allow_literal_args", []))) else None
    if rule.get("require_paths"):
        return _validate_rule_paths(pos, rule, unit, context)
    return (True, True, False) if not pos else None


def _mutations_within_assigned_paths(
    rule: dict[str, Any], unit: str, context: dict[str, Any]
) -> bool:
    assigned_paths, assigned_err = _assigned_writable_paths()
    if assigned_err is not None:
        return False
    if assigned_paths is None:
        return True
    mutating_globs = _expand_rule_globs(
        list(rule.get("mutating_paths", [])),
        context["unit_targets"].get(unit, ""),
        context["plugins"],
        context["fsm_ctx"],
    ) if rule.get("mutating_paths") else []
    return bool(mutating_globs) and all(
        any(
            (glob.casefold() + "/").startswith(path.casefold().rstrip("/") + "/")
            for path in assigned_paths
        )
        for glob in mutating_globs
    )


def _match_rule(
    cmd_name: str,
    rest: list[str],
    rule: dict[str, Any],
    context: dict[str, Any],
) -> dict[str, Any] | None:
    if rule.get("cmd") != cmd_name:
        return None
    after_sub = _match_subcommand(rest, rule)
    if after_sub is None:
        return None
    pos, bad_flag, _ = _consume_flags_and_positionals(after_sub, rule)
    if bad_flag or pos is None:
        return None

    fsm_ctx: dict[str, Any] = context["fsm_ctx"]
    unit_targets: dict[str, str] = context["unit_targets"]
    unit = str(fsm_ctx.get("locked_target_unit") or "")
    has_unit_arg = bool(rule.get("allow_unit_arg"))
    if has_unit_arg:
        if rule.get("require_paths"):
            if len(pos) < 2 or pos[0] not in unit_targets:
                return None
            unit, pos = pos[0], pos[1:]
        else:
            if len(pos) != 1 or pos[0] not in unit_targets:
                return None
            unit, pos = pos[0], []

    pos_res = _eval_positionals(pos, rule, unit, context)
    if pos_res is None:
        return None
    paths_ok, eff_ok, uses_bad_path = pos_res
    eff_ok = eff_ok and (
        not rule.get("scoped_mutating")
        or rule.get("require_paths")
        or _mutations_within_assigned_paths(rule, unit, context)
    )
    allow_stages = list(rule.get("allow_stages", []))
    return {
        **_deny_cmd_attrs(False),
        "unit": unit,
        "is_allowed_cli_cmd": True,
        "flags_all_allowlisted": True,
        "uses_rev_or_excluded_path": uses_bad_path,
        "requires_paths": bool(rule.get("require_paths")),
        "paths_all_allowlisted": paths_ok,
        "requires_debug_open": bool(rule.get("requires_debug_open")),
        "is_scoped_mutating_cmd": bool(rule.get("scoped_mutating")),
        "in_effective_write_scope": eff_ok if rule.get("scoped_mutating") else False,
        "stage_allowed": not allow_stages or str(fsm_ctx.get("state") or "") in allow_stages,
        "has_unit_arg": has_unit_arg,
    }


def _deny_cmd_attrs(shell_wrapper: bool) -> dict[str, Any]:
    return {
        "path_zone": "other",
        "unit": "",
        "task_id": "",
        "skill_id": "",
        "is_trust_anchor": False,
        "is_spec_or_req": False,
        "is_editable_spec_artifact": False,
        "in_write_scope": False,
        "is_locked_repro_test": False,
        "is_bug_repro_test": False,
        "is_allowed_cli_cmd": False,
        "flags_all_allowlisted": False,
        "has_shell_wrapper": shell_wrapper,
        "uses_rev_or_excluded_path": False,
        "requires_paths": False,
        "paths_all_allowlisted": False,
        "requires_debug_open": False,
        "is_scoped_mutating_cmd": False,
        "in_effective_write_scope": False,
        "stage_allowed": False,
        "has_unit_arg": False,
    }


def build_command_resource_attrs(cmd: str, env: GuardEnv) -> tuple[dict[str, Any], str | None]:
    """Parse RunCommand strictly into Cedar attributes (fail closed on unallowlisted syntax)."""
    tokens, tok_err = tokenize_command(cmd)
    if tok_err or not tokens:
        return _deny_cmd_attrs(True), tok_err or "Invalid command."

    hitl = env.cfg.get("hitl") or {}
    if hitl.get("allow_uv_run_prefix", True) and len(tokens) >= 3 and tokens[0] == "uv" and tokens[1] == "run":
        if tokens[2].startswith("-"):
            return _deny_cmd_attrs(True), "Flags passed to `uv run` are denied."
        tokens = tokens[2:]

    cmd_name, rest = tokens[0], tokens[1:]
    rules = list(hitl.get("agent_allowed_commands", []))
    for p in env.plugins:
        rules.extend(list(p.manifest.get("allowed_commands", [])))

    ctx_bundle = {
        "repo_root": env.repo_root,
        "plugins": env.plugins,
        "fsm_ctx": env.fsm_ctx,
        "unit_targets": discover_unit_targets(env.repo_root, env.plugins),
        "forbidden": collect_forbidden_writes(env.cfg, env.plugins),
    }
    for rule in rules:
        attrs = _match_rule(cmd_name, rest, rule, ctx_bundle)
        if attrs is not None:
            return attrs, None
    return _deny_cmd_attrs(False), f"Command {cmd_name!r} is not allowlisted with these flags/arguments."
