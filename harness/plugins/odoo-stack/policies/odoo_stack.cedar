forbid(
  principal == Agent::"worker",
  action == Action::"RawRead",
  resource
) when {
  resource.is_odoo_core_read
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

forbid(
  principal == Agent::"worker",
  action in [Action::"Edit", Action::"Write", Action::"Delete"],
  resource
) when {
  context.ui_tier == "owl_scss" && !context.has_design_contract && resource.is_ui_asset
};
