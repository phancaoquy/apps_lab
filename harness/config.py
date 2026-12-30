"""Foundation configuration loader for apps_lab Odoo harness."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

DEFAULT_HARNESS_CONFIG: dict[str, Any] = {'version': '2.0-pipeline',
 'git': {'default_branch': 'main'},
 'paths': {'raw_inputs_dir': 'docs/00_raw_inputs',
           'requirements_dir': 'docs/01_requirements',
           'specs_dir': 'docs/02_specs',
           'adr_dir': 'docs/03_adr',
           'plans_dir': 'docs/04_plans',
           'workflows_dir': 'docs/05_workflows',
           'project_state_dir': 'docs/06_project'},
 'fsm': {'max_stage_retries': 3,
         'max_epoch_failed_attempts': 12,
         'consecutive_identical_fail': 3,
         'max_unlock_count': 3,
         'lock_wait_timeout_sec': 30,
         'default_target_env': 'staging',
         'worktree_root': '../.worktrees/apps_lab'},
 'loc_limits': {'file_soft_sloc': 500,
                'file_hard_sloc': 1000,
                'commit_soft_loc': 250,
                'commit_hard_loc': 500,
                'pr_soft_loc': 400,
                'pr_hard_loc': 1000,
                'feature_soft_sloc': 2500,
                'feature_hard_sloc': 4000,
                'min_test_to_source_ratio': 0.8,
                'min_source_sloc_for_ratio': 50,
                'source_extensions': ['.py', '.js']},
 'pipeline': {'contracts_file': 'harness/aadr_pipeline_contracts.yaml'},
 'hitl': {'hash_requirements_md': True,
          'agent_forbidden_writes': ['.git/**',
                                     'AGENTS.md',
                                     'CODING_STANDARDS.md',
                                     'docs/WORKFLOW.md',
                                     'docs/README.md',
                                     'docs/GLOSSARY.md',
                                     'docs/patterns/**',
                                     'docs/04_plans/**',
                                     '.pre-commit-config.yaml',
                                     'uv.lock',
                                     'harness/**',
                                     '.agents/hooks.json',
                                     '.agents/skills/**',
                                     '.harness/**',
                                     '.github/CODEOWNERS',
                                     '.github/allowed_signers',
                                     '.github/workflows/**',
                                     'docs/00_raw_inputs/**',
                                     'docs/01_requirements/agentic-harness-requirements.md',
                                     'docs/01_requirements/aadr-*.md',
                                     'docs/03_adr/**',
                                     'docs/05_workflows/agentic_arch/**',
                                     'docs/06_project/approvals.jsonl',
                                     '**/decisions.jsonl',
                                     'docs/06_project/module_releases.jsonl',
                                     'docs/06_project/tasks.json',
                                     'docs/06_project/features.json',
                                     'docs/06_project/timeline.jsonl',
                                     'pyproject.toml',
                                     '.ruff.toml',
                                     'eslint.config.cjs',
                                     'scripts/**',
                                     'docker/**',
                                     '**/approval_lock.json',
                                     '**/approval_lock.json.sig',
                                     '**/tests/ac/**',
                                     '**/tests/golden/**',
                                     'HARNESS_LOCK.sha256'],
          'allow_uv_run_prefix': True,
          'agent_allowed_commands': [{'cmd': 'pytest',
                                      'allow_stages': ['AADR04_DEBUG_GATE',
                                                       'AADR04_EXEC_LOOP'],
                                      'require_paths': True,
                                      'allow_paths': ['<target_unit_path>/tests/test_*.py',
                                                      '<repro_test_globs>'],
                                      'exclude_paths': ['**/tests/golden/**',
                                                        '**/tests/ac/**'],
                                      'allow_flags': ['-q',
                                                      '-v',
                                                      '-x',
                                                      '--tb=short',
                                                      '--tb=line',
                                                      '--no-header'],
                                      'allow_value_flags': ['-k', '--maxfail']},
                                     {'cmd': 'odoo-harness',
                                      'allow_subcommand': ['search'],
                                      'allow_query_arg': True,
                                      'allow_flags': ['--json'],
                                      'allow_value_flags': ['--mode', '--scope', '--limit']},
                                     {'cmd': 'odoo-harness',
                                      'allow_subcommand': ['context'],
                                      'allow_unit_arg': True,
                                      'allow_flags': ['--json']},
                                     {'cmd': 'odoo-harness',
                                      'allow_subcommand': ['impact'],
                                      'allow_unit_arg': True,
                                      'allow_flags': ['--json'],
                                      'allow_value_flags': ['--base']},
                                     {'cmd': 'odoo-harness',
                                      'allow_subcommand': ['verify'],
                                      'allow_stages': ['AADR04_EXEC_LOOP'],
                                      'allow_unit_arg': True,
                                      'require_flags': ['--scoped'],
                                      'allow_flags': ['--scoped', '--fail-fast', '--json'],
                                      'allow_value_flags': ['--format', '--ac']},
                                     {'cmd': 'odoo-harness',
                                      'allow_subcommand': ['doctor',
                                                           'status',
                                                           'task next',
                                                           'debug status'],
                                      'allow_flags': ['--json']},
                                     {'cmd': 'odoo-harness',
                                      'allow_subcommand': ['check-loc'],
                                      'allow_flags': ['--json'],
                                      'allow_value_flags': ['--mode']},
                                     {'cmd': 'odoo-harness',
                                      'allow_subcommand': ['lint'],
                                      'require_paths': True,
                                      'allow_paths': ['<target_unit_path>',
                                                      '<target_unit_path>/**'],
                                      'exclude_paths': ['**/tests/golden/**',
                                                        '**/tests/ac/**'],
                                      'allow_flags': ['--json']},
                                     {'cmd': 'odoo-harness',
                                      'allow_subcommand': ['debug repro'],
                                      'allow_stages': ['AADR04_DEBUG_GATE'],
                                      'requires_debug_open': True,
                                      'allow_flags': ['--json']},
                                     {'cmd': 'odoo-harness',
                                      'allow_subcommand': ['lint'],
                                      'require_flags': ['--fix'],
                                      'allow_stages': ['AADR04_EXEC_LOOP'],
                                      'require_paths': True,
                                      'allow_paths': ['<target_unit_path>',
                                                      '<target_unit_path>/**'],
                                      'exclude_paths': ['**/tests/golden/**',
                                                        '**/tests/ac/**',
                                                        '<locked_repro_tests>'],
                                      'allow_flags': ['--fix', '--json'],
                                      'scoped_mutating': True},
                                     {'cmd': 'odoo-harness',
                                      'allow_subcommand': ['decisions read'],
                                      'allow_unit_arg': True,
                                      'allow_flags': ['--json'],
                                      'allow_value_flags': ['--file']},
                                     {'cmd': 'git',
                                      'allow_subcommand': ['status'],
                                      'allow_flags': ['--porcelain', '--short']},
                                     {'cmd': 'git',
                                      'allow_subcommand': ['rev-parse'],
                                      'allow_flags': ['--abbrev-ref'],
                                      'allow_literal_args': ['HEAD']},
                                     {'cmd': 'git',
                                      'allow_subcommand': ['diff', 'log'],
                                      'allow_flags': ['--stat',
                                                      '--name-only',
                                                      '--name-status',
                                                      '--oneline'],
                                      'allow_value_flags': ['-n', '--max-count'],
                                      'require_paths': True,
                                      'forbid_rev_args': True,
                                      'allow_paths': ['<target_unit_path>',
                                                      '<target_unit_path>/**'],
                                      'exclude_paths': ['**/tests/golden/**',
                                                        '**/tests/ac/**'],
                                      'require_exclude_pathspecs': [':!**/tests/golden/**',
                                                                    ':!**/tests/ac/**']}]},
 'memory_integrity': {'approvals_ledger': 'docs/06_project/approvals.jsonl',
                      'enforce_timeline_hash_chain': True,
                      'enforce_done_task_immutability': True,
                      'enforce_accepted_adr_immutability': True,
                      'enforce_content_dedup': True},
 'stage2': {'enabled': False},
 'outer_loop': {'enabled': False, 'isolation_mode': 'git-worktree', 'max_parallel_agents': 2},
 'enabled_plugins': ['verifiers',
                     'dev-pipeline',
                     'ba-pipeline',
                     'odoo-stack',
                     'deploy-harden',
                     'doc-pipeline',
                     'desk-ui',
                     'final-review'],
 'plugins': {'ba_pipeline': {'required_diagrams_by_kind': {'bugfix': [],
                                                           'tinker': [],
                                                           'small_feature': [],
                                                           'data_only': ['erd.mmd'],
                                                           'workflow': ['flow.mmd',
                                                                        'state.mmd',
                                                                        'erd.mmd']}},
             'odoo_stack': {'version': 'auto',
                            'edition': 'community',
                            'core_base_dir': '01_base',
                            'third_party_addons': ['base_account_budget',
                                                   'base_accounting_kit'],
                            'docs': {'org_name': 'apps_lab', 'repo_name': 'apps_lab'}}}}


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


def get_odoo_stack_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """Return active Odoo plugin settings without legacy config fallbacks."""
    return ((cfg.get("plugins") or {}).get("odoo_stack") or {})


def get_ba_pipeline_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """Return active BA plugin settings."""
    return ((cfg.get("plugins") or {}).get("ba_pipeline") or {})


def get_effective_edition(
    repo_root: Path | None = None,
    cfg: dict[str, Any] | None = None,
) -> str:
    """Return 'community' or 'enterprise' (ODOO_EDITION env overrides config.yaml)."""
    env_val = os.environ.get("ODOO_EDITION", "").strip().lower()
    if env_val in {"community", "enterprise"}:
        return env_val
    loaded = cfg if cfg is not None else load_harness_config(repo_root)
    edition = str(get_odoo_stack_config(loaded).get("edition") or "community").strip().lower()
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
    core_base = str(get_odoo_stack_config(loaded).get("core_base_dir") or "01_base").strip()
    primary = root / core_base / "community"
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
    core_base = str(get_odoo_stack_config(loaded).get("core_base_dir") or "01_base").strip()
    primary = root / core_base / "enterprise"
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
