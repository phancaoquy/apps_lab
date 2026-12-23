"""Z3 SMT solver for config.yaml write scopes, allowlisted RunCommand safety, and stage skills."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from harness.core.plugin_loader import load_enabled_plugins


def _check_command_rules(rules: list[dict[str, Any]], z3_mod: Any, solver: Any) -> list[str]:
    errors: list[str] = []
    for idx, rule in enumerate(rules):
        cmd = str(rule.get("cmd") or f"rule_{idx}")
        a_flags = {str(f) for f in rule.get("allow_flags", [])}
        v_flags = {str(f) for f in rule.get("allow_value_flags", [])}
        overlap = a_flags.intersection(v_flags)
        bad_non_dash = [f for f in a_flags if not f.startswith("-")]
        unit_in_flags = "--unit" in a_flags or "--unit" in v_flags
        bad_mutating = bool(rule.get("scoped_mutating")) and not (
            (rule.get("require_paths") and rule.get("allow_paths")) or rule.get("mutating_paths")
        )
        brace_globs = [
            g
            for g in [
                *rule.get("allow_paths", []),
                *rule.get("mutating_paths", []),
                *rule.get("exclude_paths", []),
            ]
            if "{" in str(g) or "}" in str(g)
        ]

        unsafe_flag = z3_mod.Bool(f"unsafe_cmd_{idx}")
        solver.push()
        solver.add(
            unsafe_flag
            == z3_mod.BoolVal(bool(overlap or bad_non_dash or unit_in_flags or bad_mutating or brace_globs))
        )
        solver.add(unsafe_flag)
        if solver.check() == z3_mod.sat:
            errors.append(
                f"policy_unsat({cmd}): overlap={sorted(overlap)} bad_flags={bad_non_dash} "
                f"unit_in_flags={unit_in_flags} bad_mutating={bad_mutating} braces={brace_globs}"
            )
        solver.pop()
    return errors


def _check_hooks_and_write_scope(
    hooks: dict[str, Any],
    rules: list[dict[str, Any]],
    forbidden_writes: list[str],
    ctx: tuple[Any, Any],
) -> list[str]:
    z3_mod, solver = ctx
    errors: list[str] = []
    pre_entries = ((hooks.get("odoo-guardrails") or {}).get("PreToolUse")) or []
    matcher = str(pre_entries[0].get("matcher", "")) if pre_entries else ""
    for req_tool in ("write_file", "edit_file", "read_file", "run_command"):
        if req_tool not in matcher.split("|"):
            errors.append(f"hooks_matcher_gap: {req_tool} missing from PreToolUse matcher {matcher!r}")

    forbidden_set = set(forbidden_writes)
    mut_paths = [
        str(ap)
        for r in rules
        if r.get("scoped_mutating")
        for ap in [*r.get("allow_paths", []), *r.get("mutating_paths", [])]
    ]
    for ap in mut_paths:
        overlap_var = z3_mod.Bool("write_scope_overlap")
        solver.push()
        solver.add(overlap_var == z3_mod.BoolVal(ap in forbidden_set))
        solver.add(overlap_var)
        if solver.check() == z3_mod.sat:
            errors.append(f"write_scope_overlap: {ap!r} in agent_forbidden_writes")
        solver.pop()
    return errors


def _check_stage_skills(contracts: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for stage_name, skills in (contracts.get("active_stage_skills") or {}).items():
        if "agentic-state-output" not in skills:
            errors.append(f"stage_skill_missing: {stage_name} omits 'agentic-state-output'")
        for sk in skills:
            if "/" in sk or "staging" in sk:
                errors.append(f"stage_skill_staging_leak: {stage_name} lists {sk!r}")
    return errors


def check_policy_unsat(
    repo_root: Path,
    z3_mod: Any,
    *,
    sabotage_conflict: bool = False,
) -> list[str]:
    """Prove UNSAT for write-scope/forbidden overlap, command safety, and Worker stage skills."""
    z3_mod.set_param("smt.random_seed", 0)
    solver = z3_mod.Solver()
    solver.set("timeout", 5000)

    cfg = yaml.safe_load((repo_root / "harness" / "config.yaml").read_text(encoding="utf-8")) or {}
    contracts = yaml.safe_load((repo_root / "harness" / "aadr_pipeline_contracts.yaml").read_text(encoding="utf-8")) or {}
    hooks = json.loads((repo_root / ".agents" / "hooks.json").read_text(encoding="utf-8"))

    hitl = cfg.get("hitl") or {}
    forbidden_writes = [str(x) for x in hitl.get("agent_forbidden_writes", [])]
    rules = list(hitl.get("agent_allowed_commands", []))
    for plugin in load_enabled_plugins(repo_root):
        rules.extend(list(plugin.manifest.get("allowed_commands", [])))
        forbidden_writes.extend([str(x) for x in plugin.manifest.get("forbidden_writes", [])])

    if sabotage_conflict:
        rules.append({"cmd": "sabotage-cmd", "allow_flags": ["--unit", "literal_arg"], "scoped_mutating": True})

    errors = _check_command_rules(rules, z3_mod, solver)
    errors.extend(_check_hooks_and_write_scope(hooks, rules, forbidden_writes, (z3_mod, solver)))
    errors.extend(_check_stage_skills(contracts))
    return errors
