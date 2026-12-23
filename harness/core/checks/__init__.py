"""Stack-agnostic Core deterministic checks (AADR-04 / T-022a)."""

from __future__ import annotations

from harness.core.checks.anti_gaming import check_lean_sorry, check_unit_anti_gaming
from harness.core.checks.loc_budget import (
    DiffCheckOptions,
    LocBudgetResult,
    check_diff_loc,
    check_feature_loc,
    check_worktree_loc_budget,
    parse_unified_diff_loc,
)

__all__ = [
    "DiffCheckOptions",
    "LocBudgetResult",
    "check_diff_loc",
    "check_feature_loc",
    "check_lean_sorry",
    "check_unit_anti_gaming",
    "check_worktree_loc_budget",
    "parse_unified_diff_loc",
]
