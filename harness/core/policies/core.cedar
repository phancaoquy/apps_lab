// Core Stack-Agnostic Cedar Policies (AADR-00 S2a)

// --- Positive Permissions ---

permit(
  principal == Agent::"worker",
  action == Action::"RawRead",
  resource
) when {
  (!context.fsm_active
    && ["target_unit_code", "target_unit_spec", "target_unit_req", "requirements_ro", "repo_standards", "raw_inputs_ro"].contains(resource.path_zone))
  || (context.fsm_active
    && ((["target_unit_code", "target_unit_spec", "target_unit_req"].contains(resource.path_zone)
          && resource.unit == context.locked_target_unit)
        || (resource.path_zone == "run_feedback_ro"
          && resource.task_id == context.task_id)
        || ["requirements_ro", "repo_standards"].contains(resource.path_zone)
        || (resource.path_zone == "raw_inputs_ro" && context.state == "AADR01_WAIT_APPROVAL")))
};

permit(
  principal == Agent::"worker",
  action == Action::"LoadSkill",
  resource
) when {
  (!context.fsm_active && resource.path_zone == "projected_stage_skills")
  || (context.fsm_active
    && resource.path_zone == "projected_stage_skills"
    && resource.task_id == context.task_id
    && context.active_stage.allowed_skills.contains(resource.skill_id))
};

permit(
  principal == Agent::"worker",
  action in [Action::"Edit", Action::"Write", Action::"Delete"],
  resource
) when {
  (!context.fsm_active
    && ((resource.path_zone == "target_unit_code"
          && resource.in_write_scope
          && !resource.is_locked_repro_test)
        || (!context.hitl1_locked
            && (resource.path_zone == "target_unit_req"
                || (resource.path_zone == "target_unit_spec" && resource.is_editable_spec_artifact)))))
  || (context.fsm_active
    && ((context.state == "AADR01_WAIT_APPROVAL" && !context.hitl1_locked
          && resource.unit == context.locked_target_unit
          && (resource.path_zone == "target_unit_req"
              || (resource.path_zone == "target_unit_spec" && resource.is_editable_spec_artifact)))
        || (context.hitl1_locked
          && resource.unit == context.locked_target_unit
          && resource.path_zone == "target_unit_code"
          && resource.in_write_scope
          && !resource.is_locked_repro_test
          && (context.state == "AADR04_EXEC_LOOP"
              || (context.state == "AADR04_DEBUG_GATE" && context.debug_gate_state == "OPEN" && resource.is_bug_repro_test)))))
};

permit(
  principal == Agent::"worker",
  action == Action::"RunCommand",
  resource
) when {
  resource.is_allowed_cli_cmd
  && resource.flags_all_allowlisted
  && !resource.has_shell_wrapper
  && !resource.uses_rev_or_excluded_path
  && (!resource.requires_paths || resource.paths_all_allowlisted)
  && ((!context.fsm_active
        && !resource.requires_debug_open
        && (!resource.is_scoped_mutating_cmd || resource.in_effective_write_scope))
    || (context.fsm_active
      && resource.stage_allowed
      && (!resource.requires_debug_open || context.debug_gate_state == "OPEN")
      && (!resource.has_unit_arg || resource.unit == context.locked_target_unit)
      && (!resource.is_scoped_mutating_cmd
          || (context.state == "AADR04_EXEC_LOOP"
              && resource.unit == context.locked_target_unit
              && resource.in_effective_write_scope))))
};

permit(
  principal == Agent::"human",
  action == Action::"ApproveHitl",
  resource
);

// --- Locked Forbid-Wins Trust Anchors & Containment Guards ---

forbid(
  principal == Agent::"worker",
  action in [Action::"Edit", Action::"Write", Action::"Delete"],
  resource
) when {
  resource.is_trust_anchor
  || resource.is_locked_repro_test
  || resource.path_zone == "golden_fixtures_ro"
  || resource.path_zone == "projected_stage_skills"
};

forbid(
  principal == Agent::"worker",
  action in [Action::"Edit", Action::"Write", Action::"Delete"],
  resource
) when {
  resource.is_spec_or_req
} unless {
  !context.hitl1_locked
  && (resource.path_zone == "target_unit_req" || resource.is_editable_spec_artifact)
  && (!context.fsm_active
      || (context.state == "AADR01_WAIT_APPROVAL" && resource.unit == context.locked_target_unit))
};

forbid(
  principal == Agent::"worker",
  action == Action::"RawRead",
  resource
) when {
  ["golden_fixtures_ro", "forbidden_internal"].contains(resource.path_zone)
};

forbid(
  principal == Agent::"worker",
  action == Action::"LoadSkill",
  resource
) unless {
  resource.path_zone == "projected_stage_skills"
  && (!context.fsm_active
      || (resource.task_id == context.task_id
          && context.active_stage.allowed_skills.contains(resource.skill_id)))
};

forbid(
  principal == Agent::"worker",
  action == Action::"RunCommand",
  resource
) unless {
  resource.is_allowed_cli_cmd
  && resource.flags_all_allowlisted
  && !resource.has_shell_wrapper
  && !resource.uses_rev_or_excluded_path
  && (!resource.requires_paths || resource.paths_all_allowlisted)
  && ((!context.fsm_active
        && !resource.requires_debug_open
        && (!resource.is_scoped_mutating_cmd || resource.in_effective_write_scope))
      || (context.fsm_active
          && resource.stage_allowed
          && (!resource.requires_debug_open || context.debug_gate_state == "OPEN")
          && (!resource.has_unit_arg || resource.unit == context.locked_target_unit)
          && (!resource.is_scoped_mutating_cmd
              || (context.state == "AADR04_EXEC_LOOP"
                  && resource.unit == context.locked_target_unit
                  && resource.in_effective_write_scope))))
};

forbid(
  principal == Agent::"worker",
  action == Action::"ApproveHitl",
  resource
);
