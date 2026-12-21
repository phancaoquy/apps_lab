"""Foundation configuration loader for apps_lab Odoo harness."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

DEFAULT_HARNESS_CONFIG: dict[str, Any] = {
    "version": "2.0-pipeline",
    "odoo": {
        "version": "auto",
        "edition": "community",
        "base_dir": "01_base/community",
        "enterprise_dir": "01_base/enterprise",
        "third_party_addons": [],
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
        "specs_dir": "docs/02_specs",
        "adr_dir": "docs/03_adr",
        "plans_dir": "docs/04_plans",
        "workflows_dir": "docs/05_workflows",
        "project_state_dir": "docs/06_project",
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
    "english_ste100": {
        "enabled": False,
        "mode": "ste80-guide",
        "enforce_state_output": False,
        "guide_skill": "ste80-humanizer",
    },
    "inner_loop": {
        "max_iterations": 8,
        "circuit_breaker_max_retries": 3,
        "fail_fast": True,
        "goal_format_max_chars": 1000,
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
    "pipeline": {
        "stages": [
            "ba",
            "spec_freeze",
            "arch_design",
            "dev",
            "static",
            "runtime",
            "evidence",
            "acceptance",
            "staging",
            "release",
        ],
    },
    "hitl": {
        "identity_source": "github",
        "nodes": [
            "HITL-1:spec",
            "HITL-2:arch_design",
            "HITL-3:code_core",
            "HITL-4:acceptance",
            "HITL-5:release",
        ],
        "agent_forbidden_writes": [
            "**/APPROVED.lock",
            "HARNESS_LOCK.sha256",
            "docs/06_project/approvals.jsonl",
            "project/approvals.jsonl",
            ".github/CODEOWNERS",
        ],
        "agent_forbidden_commands": ["approve"],
    },
    "ba_gate": {
        "default_kind": "workflow",
        "required_diagrams_by_kind": {
            "bugfix": [],
            "tinker": [],
            "small_feature": [],
            "data_only": ["erd.mmd"],
            "workflow": ["flow.mmd", "state.mmd", "erd.mmd"],
        },
        "optional_design_docs": ["architecture.md", "design.md"],
        "hash_spec_md": True,
        "hash_requirements_md": True,
    },
    "ac_quality": {
        "require_structured_format": True,
        "require_actor": True,
        "banned_terms": [
            "TBD",
            "TODO",
            "etc",
            "etc.",
            "v.v.",
            "appropriate",
            "properly",
            "fast",
            "user-friendly",
            "nhanh",
            "dễ dùng",
            "phù hợp",
            "tối ưu",
            "hợp lý",
        ],
        "require_state_transition_coverage": True,
        "require_negative_security_ac": True,
    },
    "risk": {
        "core_codebase_index": True,
        "high_paths": [
            "security/",
            "migrations/",
            "controllers/",
            "hooks.py",
            "harness/",
            "docker/",
            ".github/workflows/",
        ],
        "high_patterns": [
            ".sudo(",
            'auth="public"',
            "auth='public'",
            'auth="none"',
            "auth='none'",
            "csrf=False",
            "cr.execute(",
            "SQL(",
            "pre_init_hook",
            "post_init_hook",
            'noupdate="1"',
        ],
        "reverse_dep_threshold": 2,
    },
    "memory_integrity": {
        "approvals_ledger": "docs/06_project/approvals.jsonl",
        "enforce_timeline_hash_chain": True,
        "enforce_done_task_immutability": True,
        "enforce_accepted_adr_immutability": True,
        "enforce_content_dedup": True,
        "locked_artifact_types": [
            "spec",
            "architecture",
            "design",
            "adr",
            "feature",
            "task",
            "harness",
        ],
    },
    "stage2": {
        "enabled": False,
        "trigger": "after_stage1",
        "runner": "hybrid",
        "ci_runner_labels": ["self-hosted", "odoo-stage2"],
        "test_matrix": ["no_demo", "with_demo", "all_addons", "upgrade_from_last_tag"],
        "coverage_min": {"module": 80, "domain": 90},
    },
    "evidence": {
        "strategy": "hybrid",
        "technical_tests": "odoo_httpcase_tour",
        "acceptance_runner": "pytest-playwright",
        "video_required_if": {"flow_nodes_gte": 3, "state_transitions_gte": 2},
        "screenshot_otherwise": True,
    },
    "staging": {
        "strategy": "hybrid",
        "e2e_data": "synthetic_seed",
        "preprod_data": "anonymized_prod_neutralize",
        "require_neutralize_sql_for_pii": True,
    },
    "deploy": {
        "environments": ["staging", "production"],
        "promote_image_digest": True,
        "module_detection": "click-odoo-update",
        "auto_rollback": {"db": True, "filestore": True, "image": True},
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
    plugin_ed = str(((loaded.get("plugins") or {}).get("odoo_stack") or {}).get("edition") or "").strip().lower()
    legacy_ed = str(loaded.get("odoo", {}).get("edition", "community")).strip().lower()
    edition = plugin_ed or legacy_ed
    if edition == "auto":
        ent_dir = get_enterprise_dir(repo_root, loaded)
        has_ent = any(ent_dir.glob("*/__manifest__.py")) or any(
            (ent_dir / "addons").glob("*/__manifest__.py")
        )
        return "enterprise" if has_ent else "community"
    return edition if edition in {"community", "enterprise"} else "community"


def get_base_dir(
    repo_root: Path | None = None,
    cfg: dict[str, Any] | None = None,
) -> Path:
    """Resolve upstream Odoo Community directory (default: 01_base/community)."""
    root = (repo_root or Path.cwd()).resolve()
    loaded = cfg if cfg is not None else load_harness_config(root)
    rel_base = str(loaded.get("odoo", {}).get("base_dir", "01_base/community")).strip()
    primary = root / (rel_base or "01_base/community")
    if primary.is_dir():
        return primary
    legacy = root / "01_base"
    if (legacy / "odoo" / "release.py").is_file() or (legacy / "addons").is_dir():
        return legacy
    return primary


def get_enterprise_dir(
    repo_root: Path | None = None,
    cfg: dict[str, Any] | None = None,
) -> Path:
    """Resolve optional Odoo Enterprise directory (default: 01_base/enterprise)."""
    root = (repo_root or Path.cwd()).resolve()
    loaded = cfg if cfg is not None else load_harness_config(root)
    rel_ent = str(
        loaded.get("odoo", {}).get("enterprise_dir", "01_base/enterprise")
    ).strip()
    primary = root / (rel_ent or "01_base/enterprise")
    if primary.is_dir():
        return primary
    legacy = root / "01_enterprise"
    if legacy.is_dir():
        return legacy
    return primary


def _resolve_path_dir(
    repo_root: Path | None,
    cfg: dict[str, Any] | None,
    path_spec: tuple[str, str, str | None],
) -> Path:
    """Resolve configured docs/workflow path with optional legacy directory fallback."""
    key, default_rel, legacy_rel = path_spec
    root = (repo_root or Path.cwd()).resolve()
    loaded = cfg if cfg is not None else load_harness_config(root)
    rel = str(loaded.get("paths", {}).get(key, default_rel)).strip() or default_rel
    primary = root / rel
    if primary.exists():
        return primary
    if legacy_rel and rel == default_rel and (root / legacy_rel).exists():
        return root / legacy_rel
    return primary


def get_raw_inputs_dir(
    repo_root: Path | None = None,
    cfg: dict[str, Any] | None = None,
) -> Path:
    """Resolve Stage 0 raw inputs directory (`docs/00_raw_inputs`)."""
    return _resolve_path_dir(
        repo_root, cfg, ("raw_inputs_dir", "docs/00_raw_inputs", None)
    )


def get_requirements_dir(
    repo_root: Path | None = None,
    cfg: dict[str, Any] | None = None,
) -> Path:
    """Resolve Stage 1 requirements directory (`docs/01_requirements`)."""
    return _resolve_path_dir(
        repo_root, cfg, ("requirements_dir", "docs/01_requirements", None)
    )


def get_specs_dir(
    repo_root: Path | None = None,
    cfg: dict[str, Any] | None = None,
) -> Path:
    """Resolve Stage 2 module specs directory (`docs/02_specs`, fallback `specs`)."""
    return _resolve_path_dir(repo_root, cfg, ("specs_dir", "docs/02_specs", "specs"))


def get_adr_dir(
    repo_root: Path | None = None,
    cfg: dict[str, Any] | None = None,
) -> Path:
    """Resolve Stage 3 ADR directory (`docs/03_adr`, fallback `docs/adr`)."""
    return _resolve_path_dir(repo_root, cfg, ("adr_dir", "docs/03_adr", "docs/adr"))


def get_plans_dir(
    repo_root: Path | None = None,
    cfg: dict[str, Any] | None = None,
) -> Path:
    """Resolve Stage 4 plans directory (`docs/04_plans`, fallback `docs/plans`)."""
    return _resolve_path_dir(
        repo_root, cfg, ("plans_dir", "docs/04_plans", "docs/plans")
    )


def get_workflows_dir(
    repo_root: Path | None = None,
    cfg: dict[str, Any] | None = None,
) -> Path:
    """Resolve Stage 5 workflows directory (`docs/05_workflows`)."""
    return _resolve_path_dir(
        repo_root, cfg, ("workflows_dir", "docs/05_workflows", "docs/04_workflows")
    )


def get_project_state_dir(
    repo_root: Path | None = None,
    cfg: dict[str, Any] | None = None,
) -> Path:
    """Resolve Stage 6 project state directory (`docs/06_project`)."""
    return _resolve_path_dir(
        repo_root, cfg, ("project_state_dir", "docs/06_project", "project")
    )
