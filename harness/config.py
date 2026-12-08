"""Foundation configuration loader for apps_lab Odoo 19.0 harness."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

DEFAULT_HARNESS_CONFIG: dict[str, Any] = {
    "version": "1.0-foundation",
    "odoo": {
        "version": "19.0",
        "edition": "community",
        "base_dir": "01_base",
        "enterprise_dir": "01_enterprise",
        "allowed_licenses": {
            "community": ["LGPL-3", "AGPL-3"],
            "enterprise": ["LGPL-3", "AGPL-3", "OEEL-1"],
        },
        "enterprise_only_modules": [
            "account_accountant",
            "account_reports",
            "account_consolidation",
            "approvals",
            "appointment",
            "documents",
            "helpdesk",
            "hr_appraisal",
            "hr_referral",
            "industry_fsm",
            "iot",
            "knowledge",
            "marketing_automation",
            "mrp_plm",
            "mrp_workorder",
            "planning",
            "quality_control",
            "sale_subscription",
            "sign",
            "social",
            "stock_barcode",
            "studio",
            "timesheet_grid",
            "voip",
            "web_enterprise",
            "web_studio",
        ],
    },
    "paths": {
        "raw_inputs_dir": "docs/00_raw_inputs",
        "requirements_dir": "docs/01_requirements",
        "specs_dir": "specs",
        "adr_dir": "docs/adr",
        "workflows_dir": "docs/04_workflows",
        "project_state_dir": "project",
    },
    "architecture": {
        "enforce_tier_isolation": True,
        "allow_custom_to_apps": True,
        "allow_apps_to_custom": False,
        "primitive_modules": [],
    },
    "anti_slop": {
        "block_unsolicited_markdown": True,
        "ban_slop_comments": True,
    },
    "inner_loop": {
        "max_iterations": 8,
        "token_budget_ratio": {"generation": 0.30, "verification": 0.70},
    },
    "outer_loop": {
        "enabled": False,
        "isolation_mode": "git-worktree",
        "max_parallel_agents": 10,
    },
    "pre_commit": {
        "run_stage2_env": "PRECOMMIT_WITH_RUNTIME",
    },
    "loc_limits": {
        "file_soft_sloc": 500,
        "file_hard_sloc": 1000,
        "commit_soft_loc": 250,
        "commit_hard_loc": 500,
        "pr_soft_loc": 400,
        "pr_hard_loc": 1000,
        "feature_soft_sloc": 2500,
        "feature_hard_sloc": 4000,
        "min_test_to_source_ratio": 0.8,
        "min_source_sloc_for_ratio": 50,
        "source_extensions": [".py", ".js"],
    },
    "code_organization": {
        "max_function_sloc": 60,
        "max_ui_function_sloc": 120,
        "max_class_sloc": 300,
        "max_class_bases": 1,
        "max_cyclomatic_complexity": 10,
        "max_nesting_depth": 3,
        "max_params": 3,
        "enforce_pure_domain": True,
        "enforce_owl_boundaries": True,
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], val)
        else:
            merged[key] = val
    return merged


def load_harness_config(repo_root: Path | None = None) -> dict[str, Any]:
    """Load harness/config.yaml merged with deterministic defaults."""
    root = (repo_root or Path.cwd()).resolve()
    cfg_path = root / "harness" / "config.yaml"
    if not cfg_path.is_file():
        return copy.deepcopy(DEFAULT_HARNESS_CONFIG)
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return copy.deepcopy(DEFAULT_HARNESS_CONFIG)
    return _deep_merge(DEFAULT_HARNESS_CONFIG, raw)


def get_effective_edition(
    repo_root: Path | None = None,
    cfg: dict[str, Any] | None = None,
) -> str:
    """Return 'community' or 'enterprise' (ODOO_EDITION env overrides config.yaml)."""
    env_val = os.environ.get("ODOO_EDITION", "").strip().lower()
    if env_val in {"community", "enterprise"}:
        return env_val
    loaded = cfg if cfg is not None else load_harness_config(repo_root)
    edition = str(loaded.get("odoo", {}).get("edition", "community")).strip().lower()
    return edition if edition in {"community", "enterprise"} else "community"
