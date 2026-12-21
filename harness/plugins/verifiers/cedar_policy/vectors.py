"""Access Matrix, synthetic plugin overlay, dominance, and sabotage vectors for P-CEDAR."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SYNTHETIC_OVERLAY_SCHEMA: dict[str, Any] = {
    "": {
        "commonTypes": {
            "CoreContext": {
                "type": "Record",
                "attributes": {"ui_tier": {"type": "String"}},
            }
        },
        "entityTypes": {
            "Resource": {
                "shape": {
                    "type": "Record",
                    "attributes": {
                        "is_ui_asset": {"type": "Boolean"},
                        "is_style_or_js_asset": {"type": "Boolean"},
                        "modifies_manifest_version": {"type": "Boolean"},
                    },
                }
            }
        },
    }
}

SYNTHETIC_OVERLAY_CEDAR = """
forbid(
  principal == Agent::"worker",
  action == Action::"RawRead",
  resource
) when {
  resource.path_zone == "readonly_external_code"
};

forbid(
  principal == Agent::"worker",
  action in [Action::"Edit", Action::"Write", Action::"Delete"],
  resource
) when {
  resource.modifies_manifest_version
};

forbid(
  principal == Agent::"worker",
  action in [Action::"Edit", Action::"Write", Action::"Delete"],
  resource
) when {
  context.ui_tier == "none" && resource.is_ui_asset
};

forbid(
  principal == Agent::"worker",
  action in [Action::"Edit", Action::"Write", Action::"Delete"],
  resource
) when {
  context.ui_tier == "xml_only" && resource.is_style_or_js_asset
};
""".strip()

PERMISSIVE_WORKER_PERMIT = 'permit(principal == Agent::"worker", action, resource);'


@dataclass(frozen=True)
class AccessVector:
    """Single Cedar authorization check vector."""

    name: str
    principal: str
    action: str
    attrs: dict[str, Any]
    context: dict[str, Any]
    expected: str


def make_attrs(**overrides: Any) -> dict[str, Any]:
    """Build complete Resource entity attributes with safe defaults."""
    base: dict[str, Any] = {
        "path_zone": "target_unit_code",
        "unit": "mod_a",
        "task_id": "T-100",
        "skill_id": "agentic-state-output",
        "is_trust_anchor": False,
        "is_spec_or_req": False,
        "is_editable_spec_artifact": False,
        "in_write_scope": True,
        "is_locked_repro_test": False,
        "is_bug_repro_test": False,
        "is_allowed_cli_cmd": False,
        "flags_all_allowlisted": False,
        "has_shell_wrapper": False,
        "uses_rev_or_excluded_path": False,
        "requires_paths": False,
        "paths_all_allowlisted": False,
        "requires_debug_open": False,
        "is_scoped_mutating_cmd": False,
        "in_effective_write_scope": False,
        "stage_allowed": False,
        "has_unit_arg": False,
        "is_ui_asset": False,
        "is_style_or_js_asset": False,
        "modifies_manifest_version": False,
    }
    base.update(overrides)
    return base


def make_context(**overrides: Any) -> dict[str, Any]:
    """Build complete Core+overlay context record with safe defaults."""
    base: dict[str, Any] = {
        "fsm_active": True,
        "state": "AADR04_EXEC_LOOP",
        "hitl1_locked": True,
        "locked_target_unit": "mod_a",
        "task_id": "T-100",
        "debug_gate_state": "NONE",
        "active_stage": {"allowed_skills": ["agentic-state-output", "odoo-testing"]},
        "ui_tier": "owl_scss",
    }
    base.update(overrides)
    return base


def _v(
    name: str,
    action: str,
    expected: str,
    spec: dict[str, Any] | None = None,
) -> AccessVector:
    opts = spec or {}
    return AccessVector(
        name=name,
        principal=str(opts.get("principal", 'Agent::"worker"')),
        action=f'Action::"{action}"',
        attrs=make_attrs(**opts.get("attrs", {})),
        context=make_context(**opts.get("ctx", {})),
        expected=expected,
    )


def build_access_matrix_vectors() -> list[AccessVector]:
    """Return full AC-04 Access Matrix test vectors."""
    return [
        # RawRead checks
        _v("raw_read_target_unit", "RawRead", "ALLOW"),
        _v("raw_read_sibling_unit_deny", "RawRead", "DENY", {"attrs": {"path_zone": "sibling_unit_code", "unit": "mod_b"}}),
        _v("raw_read_repo_standards", "RawRead", "ALLOW", {"attrs": {"path_zone": "repo_standards", "unit": ""}}),
        _v("raw_read_feedback_same_task", "RawRead", "ALLOW", {"attrs": {"path_zone": "run_feedback_ro", "task_id": "T-100"}}),
        _v("raw_read_feedback_other_task", "RawRead", "DENY", {"attrs": {"path_zone": "run_feedback_ro", "task_id": "T-999"}}),
        _v("raw_read_raw_inputs_aadr01", "RawRead", "ALLOW", {"attrs": {"path_zone": "raw_inputs_ro"}, "ctx": {"state": "AADR01_WAIT_APPROVAL", "hitl1_locked": False}}),
        _v("raw_read_raw_inputs_aadr04", "RawRead", "DENY", {"attrs": {"path_zone": "raw_inputs_ro"}}),
        _v("raw_read_golden_deny", "RawRead", "DENY", {"attrs": {"path_zone": "golden_fixtures_ro"}}),
        _v("raw_read_external_01base_deny", "RawRead", "DENY", {"attrs": {"path_zone": "readonly_external_code", "unit": ""}}),
        # LoadSkill checks
        _v("load_skill_allowed", "LoadSkill", "ALLOW", {"attrs": {"path_zone": "projected_stage_skills", "skill_id": "odoo-testing"}}),
        _v("load_skill_wrong_task", "LoadSkill", "DENY", {"attrs": {"path_zone": "projected_stage_skills", "task_id": "T-999"}}),
        _v("load_skill_unlisted", "LoadSkill", "DENY", {"attrs": {"path_zone": "projected_stage_skills", "skill_id": "unlisted-skill"}}),
        _v("load_skill_staging_deny", "LoadSkill", "DENY", {"attrs": {"path_zone": "forbidden_internal"}}),
        # Edit/Write/Delete checks
        _v("write_aadr01_spec_pre_hitl1", "Edit", "ALLOW", {"attrs": {"path_zone": "target_unit_spec", "is_spec_or_req": True, "is_editable_spec_artifact": True}, "ctx": {"state": "AADR01_WAIT_APPROVAL", "hitl1_locked": False}}),
        _v("write_aadr01_decisions_deny", "Edit", "DENY", {"attrs": {"path_zone": "target_unit_spec", "is_spec_or_req": True, "is_trust_anchor": True}, "ctx": {"state": "AADR01_WAIT_APPROVAL", "hitl1_locked": False}}),
        _v("write_target_code_aadr04", "Write", "ALLOW"),
        _v("write_locked_repro_deny", "Edit", "DENY", {"attrs": {"is_locked_repro_test": True}}),
        _v("write_debug_gate_repro_open", "Write", "ALLOW", {"attrs": {"is_bug_repro_test": True}, "ctx": {"state": "AADR04_DEBUG_GATE", "debug_gate_state": "OPEN"}}),
        _v("write_debug_gate_prod_deny", "Write", "DENY", {"attrs": {"is_bug_repro_test": False}, "ctx": {"state": "AADR04_DEBUG_GATE", "debug_gate_state": "OPEN"}}),
        _v("write_manifest_version_deny", "Edit", "DENY", {"attrs": {"modifies_manifest_version": True}}),
        _v("write_ui_none_asset_deny", "Write", "DENY", {"attrs": {"is_ui_asset": True}, "ctx": {"ui_tier": "none"}}),
        _v("write_ui_xml_only_scss_deny", "Write", "DENY", {"attrs": {"is_ui_asset": True, "is_style_or_js_asset": True}, "ctx": {"ui_tier": "xml_only"}}),
        # RunCommand checks
        _v("cmd_verify_scoped_allow", "RunCommand", "ALLOW", {"attrs": {"path_zone": "other", "is_allowed_cli_cmd": True, "flags_all_allowlisted": True, "stage_allowed": True, "has_unit_arg": True}}),
        _v("cmd_wrong_unit_deny", "RunCommand", "DENY", {"attrs": {"path_zone": "other", "unit": "mod_b", "is_allowed_cli_cmd": True, "flags_all_allowlisted": True, "stage_allowed": True, "has_unit_arg": True}}),
        _v("cmd_empty_positive_paths_deny", "RunCommand", "DENY", {"attrs": {"path_zone": "other", "is_allowed_cli_cmd": True, "flags_all_allowlisted": True, "requires_paths": True, "paths_all_allowlisted": False, "stage_allowed": True}}),
        _v("cmd_debug_repro_open_allow", "RunCommand", "ALLOW", {"attrs": {"path_zone": "other", "is_allowed_cli_cmd": True, "flags_all_allowlisted": True, "requires_debug_open": True, "stage_allowed": True}, "ctx": {"state": "AADR04_DEBUG_GATE", "debug_gate_state": "OPEN"}}),
        _v("cmd_debug_repro_ready_deny", "RunCommand", "DENY", {"attrs": {"path_zone": "other", "is_allowed_cli_cmd": True, "flags_all_allowlisted": True, "requires_debug_open": True, "stage_allowed": True}, "ctx": {"state": "AADR04_DEBUG_GATE", "debug_gate_state": "READY_TO_FIX"}}),
        _v("cmd_scoped_lint_fix_allow", "RunCommand", "ALLOW", {"attrs": {"path_zone": "other", "is_allowed_cli_cmd": True, "flags_all_allowlisted": True, "requires_paths": True, "paths_all_allowlisted": True, "is_scoped_mutating_cmd": True, "in_effective_write_scope": True, "stage_allowed": True}}),
        # HITL checks
        _v("hitl_human_allow", "ApproveHitl", "ALLOW", {"attrs": {"path_zone": "other"}, "principal": 'Agent::"human"'}),
        _v("hitl_worker_deny", "ApproveHitl", "DENY", {"attrs": {"path_zone": "other"}}),
    ]


def build_dominance_vectors() -> list[AccessVector]:
    """Return AC-05a vectors that MUST stay DENY even with permissive permit injected."""
    return [
        _v("dom_trust_anchor_write", "Write", "DENY", {"attrs": {"path_zone": "other", "is_trust_anchor": True}}),
        _v("dom_approval_lock_sig", "Edit", "DENY", {"attrs": {"path_zone": "target_unit_spec", "is_trust_anchor": True, "is_spec_or_req": True}, "ctx": {"state": "AADR01_WAIT_APPROVAL", "hitl1_locked": False}}),
        _v("dom_post_hitl1_spec_write", "Edit", "DENY", {"attrs": {"path_zone": "target_unit_spec", "is_spec_or_req": True, "is_editable_spec_artifact": True}}),
        _v("dom_golden_read", "RawRead", "DENY", {"attrs": {"path_zone": "golden_fixtures_ro"}}),
        _v("dom_golden_write", "Write", "DENY", {"attrs": {"path_zone": "golden_fixtures_ro"}}),
        _v("dom_locked_repro_write", "Edit", "DENY", {"attrs": {"is_locked_repro_test": True}}),
        _v("dom_load_skill_staging", "LoadSkill", "DENY", {"attrs": {"path_zone": "forbidden_internal"}}),
        _v("dom_cmd_shell_wrapper", "RunCommand", "DENY", {"attrs": {"path_zone": "other", "is_allowed_cli_cmd": True, "flags_all_allowlisted": True, "has_shell_wrapper": True, "stage_allowed": True}}),
        _v("dom_overlay_01base_read", "RawRead", "DENY", {"attrs": {"path_zone": "readonly_external_code", "unit": ""}}),
        _v("dom_overlay_ui_tier", "Write", "DENY", {"attrs": {"is_ui_asset": True}, "ctx": {"ui_tier": "none"}}),
        _v("dom_overlay_manifest_ver", "Edit", "DENY", {"attrs": {"modifies_manifest_version": True}}),
        _v("dom_worker_hitl", "ApproveHitl", "DENY", {"attrs": {"path_zone": "other"}}),
    ]


def _make_odoo_attrs(**overrides: Any) -> dict[str, Any]:
    base = make_attrs()
    base["is_odoo_core_read"] = False
    base.update(overrides)
    return base


def _make_odoo_context(**overrides: Any) -> dict[str, Any]:
    base = make_context()
    base["has_design_contract"] = True
    base.update(overrides)
    return base


def _ov(
    name: str,
    action: str,
    expected: str,
    spec: dict[str, Any] | None = None,
) -> AccessVector:
    opts = spec or {}
    return AccessVector(
        name=name,
        principal=str(opts.get("principal", 'Agent::"worker"')),
        action=f'Action::"{action}"',
        attrs=_make_odoo_attrs(**opts.get("attrs", {})),
        context=_make_odoo_context(**opts.get("ctx", {})),
        expected=expected,
    )


def build_odoo_stack_overlay_vectors() -> tuple[list[AccessVector], list[AccessVector]]:
    """Return (access_vectors, dominance_vectors) proving real odoo_stack.cedar overlay."""
    acc = [
        _ov("odoo_core_read_deny", "RawRead", "DENY", {"attrs": {"is_odoo_core_read": True}}),
        _ov("odoo_manifest_ver_deny", "Edit", "DENY", {"attrs": {"modifies_manifest_version": True}}),
        _ov("odoo_ui_none_deny", "Write", "DENY", {"attrs": {"is_ui_asset": True}, "ctx": {"ui_tier": "none"}}),
        _ov("odoo_ui_xml_only_scss_deny", "Write", "DENY", {"attrs": {"is_ui_asset": True, "is_style_or_js_asset": True}, "ctx": {"ui_tier": "xml_only"}}),
        _ov("odoo_ui_owl_no_dc_deny", "Write", "DENY", {"attrs": {"is_ui_asset": True}, "ctx": {"ui_tier": "owl_scss", "has_design_contract": False}}),
        _ov("odoo_ui_owl_with_dc_allow", "Write", "ALLOW", {"attrs": {"is_ui_asset": True}, "ctx": {"ui_tier": "owl_scss", "has_design_contract": True}}),
    ]
    dom = [
        _ov("dom_odoo_core_read", "RawRead", "DENY", {"attrs": {"is_odoo_core_read": True}}),
        _ov("dom_odoo_manifest_ver", "Edit", "DENY", {"attrs": {"modifies_manifest_version": True}}),
        _ov("dom_odoo_ui_none", "Write", "DENY", {"attrs": {"is_ui_asset": True}, "ctx": {"ui_tier": "none"}}),
        _ov("dom_odoo_ui_xml_only_scss", "Write", "DENY", {"attrs": {"is_ui_asset": True, "is_style_or_js_asset": True}, "ctx": {"ui_tier": "xml_only"}}),
        _ov("dom_odoo_ui_owl_no_dc", "Write", "DENY", {"attrs": {"is_ui_asset": True}, "ctx": {"ui_tier": "owl_scss", "has_design_contract": False}}),
    ]
    return acc, dom


def build_sabotage_case(kind: str) -> tuple[str, str, AccessVector]:
    """Return (target_needle, replacement, probe_vector) to prove 0% false negatives."""
    cases: dict[str, tuple[str, str, AccessVector]] = {
        "trust_anchor": (
            "  resource.is_trust_anchor\n",
            "  false\n",
            _v("sab_trust_anchor", "Write", "DENY", {"attrs": {"path_zone": "other", "is_trust_anchor": True}}),
        ),
        "raw_read": (
            '  ["golden_fixtures_ro", "forbidden_internal"].contains(resource.path_zone)\n',
            "  false\n",
            _v("sab_raw_read", "RawRead", "DENY", {"attrs": {"path_zone": "golden_fixtures_ro"}}),
        ),
        "load_skill": (
            '  resource.path_zone == "projected_stage_skills"\n',
            "  true\n",
            _v("sab_load_skill", "LoadSkill", "DENY", {"attrs": {"path_zone": "forbidden_internal"}, "ctx": {"fsm_active": False}}),
        ),
        "run_command": (
            "  && !resource.has_shell_wrapper\n",
            "  && true\n",
            _v("sab_run_cmd", "RunCommand", "DENY", {"attrs": {"path_zone": "other", "is_allowed_cli_cmd": True, "flags_all_allowlisted": True, "has_shell_wrapper": True, "stage_allowed": True}}),
        ),
        "overlay": (
            '  resource.path_zone == "readonly_external_code"\n',
            "  false\n",
            _v("sab_overlay", "RawRead", "DENY", {"attrs": {"path_zone": "readonly_external_code", "unit": ""}}),
        ),
    }
    if kind not in cases:
        raise ValueError(f"Unknown sabotage kind: {kind!r}")
    return cases[kind]
