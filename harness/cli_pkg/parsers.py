"""Top-level CLI parser builder, plugin CLI mounting, and `main()` entrypoint."""

from __future__ import annotations

import argparse
import sys

from harness.cli_pkg._compat import cli_mod
from harness.cli_pkg.ba_hitl_ops import (
    _cmd_adr,
    _cmd_approve,
    _cmd_check_ac,
    _cmd_check_ba,
    _cmd_check_memory,
    _cmd_check_spec,
    _cmd_check_state,
    _cmd_classify,
    _cmd_feature,
    _cmd_guard_freeze,
    _cmd_log,
    _cmd_render_status,
    _cmd_status,
    _cmd_task,
)
from harness.cli_pkg.common import _ensure_utf8_stdio
from harness.cli_pkg.doctor_ops import (
    _cmd_build_index,
    _cmd_context,
    _cmd_doctor,
    _cmd_scaffold,
    _cmd_search,
    _cmd_sync_skills,
)
from harness.cli_pkg.fsm_review_ops import (
    _add_decisions_parser,
    _add_fsm_parser,
    _add_harness_lifecycle_parser,
    _add_review_parser,
    _add_validate_contract_parser,
)
from harness.cli_pkg.project_ops import (
    _add_standards_and_project_parsers,
    _cmd_install,
    _cmd_premerge,
)
from harness.cli_pkg.verify_ops import (
    _cmd_check_acceptance,
    _cmd_check_loc,
    _cmd_debug,
    _cmd_impact,
    _cmd_lint,
    _cmd_test,
    _cmd_verify,
    _cmd_verify_arch,
    _cmd_verify_changed,
)


def _mount_plugin_clis(sub: argparse._SubParsersAction) -> None:
    """Mount enabled plugin cli_commands[] when workspace config and plugins dir exist."""
    root = cli_mod().get_repo_root()
    if (root / "harness" / "config.yaml").is_file() and (root / "harness" / "plugins").is_dir():
        from harness.core.plugin_loader import load_enabled_plugins, mount_cli_commands

        mount_cli_commands(sub, load_enabled_plugins(root, frozenset(sub.choices.keys())))


def build_parser() -> argparse.ArgumentParser:
    """Build top-level CLI argument parser."""
    parser = argparse.ArgumentParser(prog="odoo-harness")
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Check toolchain, skills, and Docker readiness")
    p_doc.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_doc.set_defaults(func=_cmd_doctor)

    p_scaf = sub.add_parser("scaffold", help="Scaffold a version-appropriate OCA module")
    p_scaf.add_argument("name", help="Snake_case module technical name")
    p_scaf.add_argument("--tier", choices=["apps", "custom"], default="custom")
    p_scaf.add_argument("--summary", default="")
    p_scaf.add_argument("--author", default="Apps Lab")
    p_scaf.add_argument("--license", default="LGPL-3", choices=["LGPL-3", "AGPL-3", "OEEL-1"])
    p_scaf.add_argument("--depends", default="base")
    p_scaf.add_argument("--dry-run", action="store_true", help="Check BA gate without writing files")
    p_scaf.add_argument(
        "--with-owl",
        action="store_true",
        help="Scaffold pure domain/ + thin OWL component/ + JS unit test layout",
    )
    p_scaf.add_argument(
        "--kind",
        choices=["workflow", "data_only", "small_feature", "bugfix", "tinker"],
        default=None,
        help="Override BA work kind (workflow, data_only, small_feature, bugfix, tinker)",
    )
    p_scaf.set_defaults(func=_cmd_scaffold)

    p_lint = sub.add_parser("lint", help="Run Stage 1 static Odoo / OCA gates")
    p_lint.add_argument("paths", nargs="*", help="Module or file paths to check")
    p_lint.add_argument("--fix", action="store_true", help="Auto-fix formatting/lint issues")
    p_lint.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_lint.set_defaults(func=_cmd_lint)

    p_test = sub.add_parser("test", help="Run Stage 2 Docker Odoo runtime tests")
    p_test.add_argument("module_name", help="Addon technical name")
    p_test.add_argument("--no-upgrade", action="store_true", help="Skip -u upgrade check")
    p_test.add_argument("--keep-db", action="store_true", help="Keep ephemeral test DB")
    p_test.set_defaults(func=_cmd_test)

    p_verify = sub.add_parser(
        "verify",
        help="Run Stage 1 static gates (add --with-runtime for Stage 2 on CI/deploy server)",
    )
    p_verify.add_argument("module_name", nargs="?", help="Addon technical name")
    p_verify.add_argument("--all", action="store_true", help="Verify all modules under 02_modules/")
    p_verify.add_argument(
        "--with-runtime",
        action="store_true",
        help="Also run Stage 2 Docker Odoo runtime tests (CI/deploy server)",
    )
    p_verify.add_argument("--fail-fast", action="store_true", help="Short-circuit on first failing gate")
    p_verify.add_argument("--scoped", action="store_true", help="Scope static gates using impact_graph")
    p_verify.add_argument("--ac", dest="ac_id", default=None, help="Target AC-XX identifier for Proof State")
    p_verify.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json", "goal"],
        default="text",
        help="Output format (text, json, or Lean Proof State goal)",
    )
    p_verify.set_defaults(func=_cmd_verify)

    p_idx = sub.add_parser(
        "build-index",
        help="Build Odoo core index & SQLite FTS5 search DB",
    )
    p_idx.add_argument(
        "--workspace-only",
        action="store_true",
        help="Only sync workspace modules/specs/docs into SQLite FTS5",
    )
    p_idx.add_argument(
        "--no-search",
        action="store_true",
        help="Skip SQLite FTS5 search index build",
    )
    p_idx.set_defaults(func=_cmd_build_index)

    p_search = sub.add_parser(
        "search",
        help="BM25 + symbol search via SQLite FTS5 (.harness/search_index.sqlite3)",
    )
    p_search.add_argument("query", help="Model name, XML ID, symbol, or keywords")
    p_search.add_argument(
        "--mode",
        choices=["fts", "ast_outline", "code_stripped", "fulltext", "regex"],
        default="fts",
        help="Search/sanitizer mode",
    )
    p_search.add_argument(
        "--scope",
        choices=["all", "base", "enterprise", "modules", "docs", "standards"],
        default="all",
    )
    p_search.add_argument(
        "--kind",
        choices=[
            "all",
            "model",
            "xml_id",
            "owl_component",
            "js_export",
            "class",
            "func",
            "ac",
            "adr",
            "py",
            "xml",
            "js",
            "doc",
        ],
        default="all",
    )
    p_search.add_argument("--module", default=None, help="Filter by module name")
    p_search.add_argument("--limit", type=int, default=10)
    p_search.add_argument(
        "--sync-base",
        action="store_true",
        help="Build/sync 01_base into SQLite FTS5 before querying",
    )
    p_search.add_argument(
        "--no-sync",
        action="store_true",
        help="Skip incremental workspace sync before querying",
    )
    p_search.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_search.set_defaults(func=_cmd_search)

    p_ctx = sub.add_parser(
        "context",
        help="Pack compact deterministic module context (spec, tasks, ADRs, timeline)",
    )
    p_ctx.add_argument("module_name", help="Addon technical name")
    p_ctx.add_argument("--timeline-limit", type=int, default=8)
    p_ctx.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_ctx.set_defaults(func=_cmd_context)

    p_spec = sub.add_parser("check-spec", help="Validate docs/02_specs/<unit>/<unit>.md and test AC traceability")
    p_spec.add_argument("module_name", help="Addon technical name")
    p_spec.set_defaults(func=_cmd_check_spec)

    p_ba = sub.add_parser("check-ba", help="Validate docs/02_specs/<unit>/ BA artifacts and approval_lock.json")
    p_ba.add_argument("module_name", help="Addon technical name")
    p_ba.add_argument("--tid", default=None, help="Task ID for linked worktree resolution")
    p_ba.add_argument("--no-lock", action="store_true", help="Skip approval_lock.json check")
    p_ba.add_argument(
        "--kind",
        choices=["workflow", "data_only", "small_feature", "bugfix", "tinker"],
        default=None,
        help="Override BA work kind",
    )
    p_ba.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_ba.set_defaults(func=_cmd_check_ba)

    p_ac = sub.add_parser("check-ac", help="Lint docs/02_specs/<unit>/<unit>.md Acceptance Criteria quality")
    p_ac.add_argument("module_name", help="Addon technical name")
    p_ac.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_ac.set_defaults(func=_cmd_check_ac)

    p_cls = sub.add_parser("classify", help="Classify module or diff into HITL tier (T0-T3)")
    p_cls.add_argument("module_name", nargs="?", default=None, help="Optional addon technical name")
    p_cls.add_argument(
        "--kind",
        choices=["workflow", "data_only", "small_feature", "bugfix", "tinker"],
        default=None,
        help="Override work kind",
    )
    p_cls.add_argument("--base", default=None, help="Base git ref for diff classification")
    p_cls.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_cls.set_defaults(func=_cmd_classify)

    p_mem = sub.add_parser("check-memory", help="Verify approval ledger, immutability, and dedup")
    p_mem.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_mem.set_defaults(func=_cmd_check_memory)

    p_app = sub.add_parser(
        "approve",
        help="Human-only: sign & hash-lock spec/architecture/design/adr/feature/task/harness",
    )
    p_app.add_argument(
        "artifact_type",
        choices=["spec", "architecture", "design", "adr", "feature", "task", "harness"],
    )
    p_app.add_argument("target_id", nargs="?", default=None, help="Module, ADR ID, or Task ID")
    p_app.add_argument("--by", default=None, help="GitHub username of approver")
    p_app.add_argument("--tid", default=None, help="Optional task ID for active worktree resolution")
    p_app.add_argument(
        "--kind",
        choices=["workflow", "data_only", "small_feature", "bugfix", "tinker"],
        default=None,
        help="Optional work kind for spec approval",
    )
    p_app.add_argument("--note", default=None, help="Optional approval note")
    p_app.add_argument("--force", action="store_true", help="Force recording re-approval")
    p_app.add_argument("--m2-evidence", default=None, help="Evidence bundle required to record M2 acceptance")
    p_app.add_argument("--m3-evidence", default=None, help="Evidence bundle required to record M3 acceptance")
    p_app.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_app.set_defaults(func=_cmd_approve)

    p_ss = sub.add_parser("sync-skills", help="Project Core + enabled plugin skills into .agents/skills/")
    p_ss.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_ss.set_defaults(func=_cmd_sync_skills)

    p_va = sub.add_parser("verify-arch", help="Run formal Phase 0 verifier plugins (P-TLA, P-CEDAR, P-Z3)")
    p_va.add_argument(
        "--verifier",
        choices=["all", "tla_tlc", "cedar_policy", "z3_smt"],
        default="all",
        help="Verifier plugin to run",
    )
    p_va.add_argument("--sabotage", action="store_true", help="Run sabotage regression check")
    p_va.add_argument("--evidence-dir", default=None, help="Write M2 formal results and evidence bundle to this run directory")
    p_va.add_argument("--trace-task-id", default=None, help="Task ID for a complete lifecycle trace when writing M2 evidence")
    p_va.add_argument("--milestone", choices=["M2", "M3"], default="M2", help="Milestone evidence profile")
    p_va.add_argument("--format", dest="output_format", choices=["goal", "json", "text"], default="goal")
    p_va.set_defaults(func=_cmd_verify_arch)

    p_frz = sub.add_parser("guard-freeze", help="Check frozen harness write-lock & HARNESS_LOCK.sha256")
    p_frz.add_argument("--strict-lock", action="store_true", help="Require HARNESS_LOCK.sha256 to exist")
    p_frz.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_frz.set_defaults(func=_cmd_guard_freeze)

    p_acc = sub.add_parser(
        "check-acceptance",
        help="Validate golden-sample JSON diffs, xml_id feature maps, or CDP UI smoke",
    )
    p_acc.add_argument(
        "--golden",
        nargs=2,
        metavar=("EXPECTED", "ACTUAL"),
        help="Compare two JSON files with field-level diff output",
    )
    p_acc.add_argument("--feature-map", default=None, help="Path to feature_map.json")
    p_acc.add_argument("--run-cdp", action="store_true", help="Execute CDP UI smoke check")
    p_acc.add_argument("--odoo-url", default="http://127.0.0.1:8069", help="Odoo base URL")
    p_acc.add_argument("--db", dest="db_name", default="odoo_test", help="Odoo test database name")
    p_acc.add_argument("--chrome-port", type=int, default=9222, help="Headless Chrome CDP port")
    p_acc.add_argument("--out-dir", default=None, help="Optional directory to save CDP PNG")
    p_acc.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_acc.set_defaults(func=_cmd_check_acceptance)

    p_state = sub.add_parser("check-state", help="Validate project features, tasks, timeline, and ADRs")
    p_state.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_state.set_defaults(func=_cmd_check_state)

    p_status = sub.add_parser("status", help="Show compact deterministic project state summary")
    p_status.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_status.set_defaults(func=_cmd_status)

    p_render = sub.add_parser("render-status", help="Generate docs/06_project/CURRENT_STATUS.md and ROADMAP.md")
    p_render.set_defaults(func=_cmd_render_status)

    p_vc = sub.add_parser("verify-changed", help="Verify changed/staged modules under 02_modules/")
    p_vc.add_argument("--with-runtime", action="store_true", help="Also run Stage 2 Docker tests")
    p_vc.add_argument("--dry-run", action="store_true", help="Show changed modules without executing")
    p_vc.add_argument("--fail-fast", action="store_true", help="Short-circuit on first failing gate")
    p_vc.add_argument("--scoped", action="store_true", help="Scope static gates using impact_graph")
    p_vc.add_argument(
        "--read-only",
        action="store_true",
        help="Skip writing evidence, features.json, and timeline.jsonl",
    )
    p_vc.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json", "goal"],
        default="text",
        help="Output format (text, json, or goal)",
    )
    p_vc.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_vc.set_defaults(func=_cmd_verify_changed)

    p_loc = sub.add_parser("check-loc", help="Check commit, PR, or feature LOC budgets")
    p_loc.add_argument("--mode", choices=["commit", "pr", "feature"], default="commit")
    p_loc.add_argument("--base", default=None, help="Base git ref for PR diff checks")
    p_loc.add_argument("--staged", action="store_true", help="Inspect staged diff (--cached)")
    p_loc.add_argument("--target", default=None, help="Addon name or path for feature mode")
    p_loc.add_argument(
        "--allow-exception",
        action="store_true",
        help="Allow hard-limit breach while forcing auto_merge=false",
    )
    p_loc.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_loc.set_defaults(func=_cmd_check_loc)

    p_feat = sub.add_parser("feature", help="Manage docs/06_project/features.json")
    feat_sub = p_feat.add_subparsers(dest="feature_action", required=True)
    p_f_add = feat_sub.add_parser("add", help="Register a planned module feature")
    p_f_add.add_argument("module", help="Snake_case addon technical name")
    p_f_add.add_argument("--tier", choices=["apps", "custom"], default="custom")
    p_f_add.add_argument("--summary", default="")
    p_f_add.add_argument("--spec", default=None)
    p_f_add.set_defaults(func=_cmd_feature)
    p_f_list = feat_sub.add_parser("list", help="List tracked features")
    p_f_list.set_defaults(func=_cmd_feature)

    p_task = sub.add_parser("task", help="Manage docs/06_project/tasks.json")
    task_sub = p_task.add_subparsers(dest="task_action", required=True)
    p_t_add = task_sub.add_parser("add", help="Add a vertical-slice task")
    p_t_add.add_argument("title", help="Short imperative task title")
    p_t_add.add_argument("--module", default=None)
    p_t_add.add_argument("--ac", default="", help="Comma-separated AC-XX IDs")
    p_t_add.add_argument("--blocked-by", default="", help="Comma-separated task IDs")
    p_t_add.add_argument("--issue", default=None, help="Issue reference (e.g. #12)")
    p_t_add.set_defaults(func=_cmd_task)
    p_t_list = task_sub.add_parser("list", help="List tasks")
    p_t_list.add_argument("--status", choices=["todo", "in_progress", "blocked", "done"], default=None)
    p_t_list.set_defaults(func=_cmd_task)
    p_t_next = task_sub.add_parser("next", help="Show active and unblocked ready tasks")
    p_t_next.add_argument("--json", dest="json_output", action="store_true", help="Emit deterministic JSON")
    p_t_next.set_defaults(func=_cmd_task)
    p_t_start = task_sub.add_parser("start", help="Mark task in_progress (checks blockers)")
    p_t_start.add_argument("task_id", help="Task ID (e.g. T-001)")
    p_t_start.set_defaults(func=_cmd_task)
    p_t_done = task_sub.add_parser("done", help="Mark task done (checks blockers & Stage 1 verify)")
    p_t_done.add_argument("task_id", help="Task ID (e.g. T-001)")
    p_t_done.add_argument("--no-require-verified", action="store_true")
    p_t_done.set_defaults(func=_cmd_task)
    p_t_split = task_sub.add_parser(
        "split",
        help="Deterministically split module spec into 1-writer-per-scope tasks",
    )
    p_t_split.add_argument("module", help="Addon technical name")
    p_t_split.add_argument("--with-owl", action="store_true", help="Include OWL UI slice")
    p_t_split.add_argument("--dry-run", action="store_true", help="Preview slices without writing tasks.json")
    p_t_split.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_t_split.set_defaults(func=_cmd_task)

    p_imp = sub.add_parser("impact", help="Analyze change impact chain and minimal verification scope")
    p_imp.add_argument("module_name", nargs="?", default=None, help="Optional addon technical name")
    p_imp.add_argument("--base", default=None, help="Base git ref for diff analysis")
    p_imp.add_argument("--mermaid", action="store_true", help="Emit Mermaid impact flowchart")
    p_imp.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_imp.set_defaults(func=_cmd_impact)

    p_dbg = sub.add_parser("debug", help="AC-mapped bug diagnosis gate (start->repro RED->propose->verify)")
    dbg_sub = p_dbg.add_subparsers(dest="debug_action", required=True)
    p_ds = dbg_sub.add_parser("start", help="Open a new debug session")
    p_ds.add_argument("bug_id", help="Unique bug identifier (e.g. BUG-001)")
    p_ds.add_argument("--module", required=True, help="Target addon module name")
    p_ds.add_argument("--ac", required=True, help="Comma-separated AC-XX IDs")
    p_ds.add_argument("--symptom", required=True, help="Observable bug symptom")
    p_ds.add_argument("--json", dest="json_output", action="store_true")
    p_ds.set_defaults(func=_cmd_debug)

    p_dr = dbg_sub.add_parser("repro", help="Run minimal reproduction command (must fail RED)")
    p_dr.add_argument("bug_id", nargs="?", default=None, help="Bug identifier (omit inside FSM AADR04_DEBUG_GATE)")
    p_dr.add_argument("--cmd", default=None, help="Minimal CLI/test command confirming bug fails")
    p_dr.add_argument("--json", dest="json_output", action="store_true")
    p_dr.set_defaults(func=_cmd_debug)

    p_dp = dbg_sub.add_parser("propose", help="Record root cause & AC-aligned fix plan (unlocks code edits)")
    p_dp.add_argument("bug_id", help="Bug identifier")
    p_dp.add_argument("--root-cause", required=True, help="Confirmed root cause")
    p_dp.add_argument("--fix-plan", required=True, help="AC-aligned fix plan")
    p_dp.add_argument("--json", dest="json_output", action="store_true")
    p_dp.set_defaults(func=_cmd_debug)

    p_dv = dbg_sub.add_parser("verify", help="Verify repro command passes GREEN")
    p_dv.add_argument("bug_id", help="Bug identifier")
    p_dv.add_argument("--json", dest="json_output", action="store_true")
    p_dv.set_defaults(func=_cmd_debug)

    p_dst = dbg_sub.add_parser("status", help="List tracked debug sessions")
    p_dst.add_argument("--active", action="store_true", help="Only unresolved sessions")
    p_dst.add_argument("--json", dest="json_output", action="store_true")
    p_dst.set_defaults(func=_cmd_debug)

    p_adr = sub.add_parser("adr", help="Manage docs/03_adr/ decision records")
    adr_sub = p_adr.add_subparsers(dest="adr_action", required=True)
    p_a_new = adr_sub.add_parser("new", help="Create a numbered ADR")
    p_a_new.add_argument("title", help="Decision title")
    p_a_new.add_argument("--status", choices=["Proposed", "Accepted", "Deprecated", "Superseded"], default="Accepted")
    p_a_new.set_defaults(func=_cmd_adr)
    p_a_list = adr_sub.add_parser("list", help="List ADRs")
    p_a_list.set_defaults(func=_cmd_adr)

    p_log = sub.add_parser("log", help="Append an event to docs/06_project/timeline.jsonl")
    p_log.add_argument("summary", help="One-line event summary")
    p_log.add_argument(
        "--event",
        choices=["milestone", "decision", "ratchet", "deploy"],
        default="milestone",
    )
    p_log.add_argument("--module", default=None)
    p_log.add_argument("--task", dest="task_id", default=None)
    p_log.add_argument("--next", dest="next_step", default=None)
    p_log.set_defaults(func=_cmd_log)

    p_pre = sub.add_parser("premerge", help="Run unified Stage 1 pre-merge gate")
    p_pre.add_argument("--skip-tests", action="store_true", help="Skip pytest harness suite")
    p_pre.add_argument("--skip-lint", action="store_true", help="Skip 02_modules/ static lint")
    p_pre.add_argument("--pr-base", default=None, help="Run PR diff LOC check against base ref")
    p_pre.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
    p_pre.set_defaults(func=_cmd_premerge)

    for cmd_name, help_msg, upd in (
        ("install", "Install Harness Core into a consumer Odoo repository", False),
        ("update", "Update managed Harness Core with 3-way conflict protection", True),
    ):
        p_inst = sub.add_parser(cmd_name, help=help_msg)
        p_inst.add_argument("target_dir", help="Target consumer repository directory")
        p_inst.add_argument("--mode", choices=["merge", "force"], default="merge")
        p_inst.add_argument("--version", default="auto", help="Target Odoo version or 'auto'")
        p_inst.add_argument("--plugins", default=None, help="Comma-separated plugin IDs to install/enable")
        p_inst.add_argument(
            "--sync-slp-graph",
            action="store_true",
            help="Sync plugins/slp-graph to ~/.gemini/config/plugins/slp-graph and install npm deps",
        )
        p_inst.add_argument(
            "--gemini-plugins-dir",
            default=None,
            help="Override Gemini plugins directory for slp-graph sync",
        )
        p_inst.add_argument(
            "--skip-slp-npm",
            action="store_true",
            help="Sync slp-graph files without running npm install",
        )
        p_inst.add_argument("--dry-run", action="store_true", help="Preview without modifying target")
        p_inst.add_argument("--json", dest="json_output", action="store_true", help="Emit JSON output")
        p_inst.set_defaults(func=lambda a, _u=upd: _cmd_install(a, is_update=_u))

    _add_standards_and_project_parsers(sub)
    _add_decisions_parser(sub)
    _add_validate_contract_parser(sub)
    _add_review_parser(sub)
    _add_fsm_parser(sub)
    _add_harness_lifecycle_parser(sub)
    _mount_plugin_clis(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI main function."""
    _ensure_utf8_stdio()
    parser = build_parser()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    args, extras = parser.parse_known_args(raw_argv)
    if extras and not getattr(args, "_plugin_passthrough", False):
        args = parser.parse_args(raw_argv)
    if getattr(args, "_plugin_passthrough", False):
        cmd_tok = getattr(args, "_plugin_cmd", None)
        idx = raw_argv.index(cmd_tok) if cmd_tok in raw_argv else -1
        args.plugin_args = raw_argv[idx + 1 :] if idx >= 0 else extras
    return int(args.func(args))
