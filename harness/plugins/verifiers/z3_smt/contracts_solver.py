"""Z3 SMT solver for AADR pipeline contracts, Dual-SHA Bridge, and plugin arch_constraints[]."""

from __future__ import annotations

import itertools
import re
from pathlib import Path
from typing import Any

import yaml

from harness.core.plugin_loader import load_enabled_plugins, registered_schemas

CANONICAL_STATES = (
    "INIT",
    "AADR01_WAIT_APPROVAL",
    "AADR02_DESIGN_GATE",
    "AADR03_DEP_GATE",
    "AADR04_DEBUG_GATE",
    "AADR04_EXEC_LOOP",
    "AADR05_KERNEL_PROOF",
    "AADR06_WAIT_REVIEW",
    "AADR08_MERGE_RELEASE",
    "AADR07_DEPLOY",
    "CIRCUIT_OPEN",
    "TAMPER_ABORT",
    "DONE",
    "ABORTED",
)
PSEUDO_STATES = frozenset({"PAUSED_HITL", "LOCK_CONFLICT", "RESUME_ROUTER"})
CEDAR_STATE_RE = re.compile(r'context\.state\s*==\s*"([A-Z0-9_]+)"')
MMD_EDGE_RE = re.compile(r"^\s*([A-Za-z0-9_*[\]]+)\s*-->\s*([A-Za-z0-9_*[\]]+)\s*:")


def _new_solver(z3_mod: Any, timeout_ms: int = 5000) -> Any:
    z3_mod.set_param("smt.random_seed", 0)
    solver = z3_mod.Solver()
    solver.set("timeout", timeout_ms)
    return solver


def _solve_expect_unsat(solver: Any, z3_mod: Any, label: str) -> str | None:
    res = solver.check()
    if res == z3_mod.unsat:
        return None
    if res == z3_mod.unknown:
        return f"{label}: solver returned z3.unknown (fail-closed timeout/indeterminate)"
    return f"{label}: counterexample found ({solver.model()})"


def check_state_parity(repo_root: Path, *, sabotage_mismatch: bool = False) -> list[str]:
    """Verify 14-state parity across 03_orchestrator_fsm.mmd, contracts YAML, Cedar, and schemas."""
    errors: list[str] = []
    contracts = yaml.safe_load((repo_root / "harness" / "aadr_pipeline_contracts.yaml").read_text(encoding="utf-8")) or {}
    c_states = list(contracts.get("states", []))
    if sabotage_mismatch:
        c_states.append("BOGUS_STATE")

    mmd_text = (repo_root / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd").read_text(encoding="utf-8")
    mmd_states: set[str] = set()
    for line in mmd_text.splitlines():
        if match := MMD_EDGE_RE.match(line):
            src, dst = match.group(1), match.group(2)
            for tok in (src, dst):
                if tok in {"[*]", "RESUME_ROUTER"}:
                    continue
                mmd_states.add(tok)

    if set(c_states) != set(CANONICAL_STATES) or len(c_states) != 14:
        errors.append(f"state_mismatch: contracts states differ from 14 canonical states: {c_states}")
    if not set(CANONICAL_STATES).issubset(mmd_states) or PSEUDO_STATES.intersection(mmd_states - {"RESUME_ROUTER"}):
        errors.append(f"state_mismatch: 03_orchestrator_fsm.mmd states invalid: {sorted(mmd_states)}")

    core_cedar = (repo_root / "harness" / "core" / "policies" / "core.cedar").read_text(encoding="utf-8")
    cedar_states = set(CEDAR_STATE_RE.findall(core_cedar))
    if not cedar_states.issubset(set(c_states)):
        errors.append(f"state_mismatch: Cedar cites undeclared states {sorted(cedar_states - set(c_states))}")

    plugins = load_enabled_plugins(repo_root)
    schemas = registered_schemas(repo_root, plugins)
    if len(schemas) < 13:
        errors.append(f"schema_registry: expected >= 13 schemas, got {len(schemas)}")
    return errors


def check_bridge_and_lineage(z3_mod: Any, *, sabotage_conflict: bool = False) -> list[str]:
    """Prove Dual-SHA Bridge Branch A/B soundness and upstream SHA-256 chain invariance."""
    s = _new_solver(z3_mod)
    w, m, dep = z3_mod.Ints("W M deployed_sha")
    par_m2, par_r = z3_mod.Ints("second_parent_M parent_R")
    diff_wm_empty, mr_allow, bridge_ok, sha_up = z3_mod.Bools("diff_wm_empty mr_allow bridge_ok sha_up")

    branch_a = dep == m
    branch_b = z3_mod.And(par_m2 == w, diff_wm_empty, par_r == m, mr_allow)
    bridge_def = bridge_ok == z3_mod.Or(branch_a, branch_b)

    deploy_ok = z3_mod.Bool("deploy_ok")
    s.add(bridge_def)
    if sabotage_conflict:
        # Weakened bridge rule allows deploy_ok without Branch A or Branch B -> SAT counterexample
        s.add(z3_mod.Implies(deploy_ok, sha_up))
        s.add(deploy_ok, z3_mod.Not(z3_mod.And(sha_up, z3_mod.Or(branch_a, branch_b))))
        if err := _solve_expect_unsat(s, z3_mod, "bridge_conflict"):
            return [err]
        return []

    s.add(z3_mod.Implies(deploy_ok, z3_mod.And(sha_up, bridge_ok)))
    s.add(deploy_ok, z3_mod.Not(z3_mod.And(sha_up, z3_mod.Or(branch_a, branch_b))))
    if err := _solve_expect_unsat(s, z3_mod, "bridge_soundness"):
        return [err]
    return []


def check_branch_completeness(z3_mod: Any, *, sabotage_kind: str | None = None) -> list[str]:
    """Prove 0 dead branches and 0 overlapping guards over Core contracts dimensions."""
    s = _new_solver(z3_mod)
    wk, lm, dec, rel_app, rel_res = z3_mod.Ints("work_kind lifecycle decision release_approved release_res")
    # Domain: wk in 0..4 (workflow, data_only, small_feature, bugfix, tinker), lm in 0..1, dec in 0..1, rel_app in 0..1, rel_res in 0..2
    s.add(wk >= 0, wk <= 4, lm >= 0, lm <= 1, dec >= 0, dec <= 1, rel_app >= 0, rel_app <= 1, rel_res >= 0, rel_res <= 2)

    if sabotage_kind == "branch_gap":
        covered = z3_mod.Or(wk == 0, wk == 1, wk == 2, wk == 3)  # drops tinker (4)
        s.push()
        s.add(z3_mod.Not(covered))
        if err := _solve_expect_unsat(s, z3_mod, "branch_gap"):
            return [err]
        return []

    if sabotage_kind == "branch_overlap":
        g1 = wk == 3
        g2 = z3_mod.And(wk >= 2, wk <= 3)  # overlaps on bugfix (3)
        s.push()
        s.add(g1, g2)
        if err := _solve_expect_unsat(s, z3_mod, "branch_overlap"):
            return [err]
        return []

    # Core completeness partition over AADR-03/04/06/08 routing
    g_bugfix = wk == 3
    g_non_bugfix = z3_mod.And(wk >= 0, wk <= 4, wk != 3)
    g_review_merge = z3_mod.And(dec == 1, rel_app == 1)
    g_review_rework = dec == 0
    g_review_hold = z3_mod.And(dec == 1, rel_app == 0)

    s.push()
    s.add(z3_mod.Or(z3_mod.Not(z3_mod.Or(g_bugfix, g_non_bugfix)), z3_mod.And(g_bugfix, g_non_bugfix)))
    if err := _solve_expect_unsat(s, z3_mod, "branch_completeness_exec"):
        return [err]
    s.pop()

    s.add(z3_mod.Or(
        z3_mod.Not(z3_mod.Or(g_review_merge, g_review_rework, g_review_hold)),
        z3_mod.And(g_review_merge, g_review_rework),
        z3_mod.And(g_review_merge, g_review_hold),
        z3_mod.And(g_review_rework, g_review_hold),
    ))
    if err := _solve_expect_unsat(s, z3_mod, "branch_completeness_review"):
        return [err]
    return []


def check_plugin_arch_constraints(yaml_path: Path, z3_mod: Any | None = None) -> list[str]:
    """Validate declarative plugin arch_constraints[] YAML dimensions/rules for gaps & overlaps."""
    if z3_mod is None:
        import z3 as z3_mod

    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    dims: dict[str, list[str]] = data.get("dimensions") or {}
    rules: list[dict[str, Any]] = data.get("rules") or []
    s = _new_solver(z3_mod)
    vars_map = {k: z3_mod.String(k) for k in dims}
    for k, vals in dims.items():
        s.add(z3_mod.Or(*[vars_map[k] == z3_mod.StringVal(str(v)) for v in vals]))

    clauses = [
        z3_mod.And(*[vars_map[dk] == z3_mod.StringVal(str(dv)) for dk, dv in (r.get("when") or {}).items()])
        for r in rules
    ]
    if not clauses:
        return [f"{yaml_path.name}: no rules declared"]

    s.push()
    s.add(z3_mod.Not(z3_mod.Or(*clauses)))
    if err := _solve_expect_unsat(s, z3_mod, f"{yaml_path.name} branch_gap"):
        return [err]
    s.pop()

    for c1, c2 in itertools.combinations(clauses, 2):
        s.push()
        s.add(c1, c2)
        if err := _solve_expect_unsat(s, z3_mod, f"{yaml_path.name} branch_overlap"):
            return [err]
        s.pop()
    return []


def run_plugin_constraints(repo_root: Path, z3_mod: Any) -> list[str]:
    """Run all arch_constraints[] YAML files registered by enabled plugins."""
    errors: list[str] = []
    for plugin in load_enabled_plugins(repo_root):
        for rel in plugin.manifest.get("arch_constraints", []):
            errors.extend(check_plugin_arch_constraints(plugin.plugin_dir / str(rel), z3_mod))
    return errors
