"""Python AST anti-pattern walker, SQL checks, and cross-module XML ID validator."""

from __future__ import annotations

import ast
import io
import tokenize
from pathlib import Path

from harness.checks.check_types import Violation, _rel_posix
from harness.checks.structural_pkg.constants import (
    ACL_MODEL_BASES,
    ALL_MODEL_BASES,
    QUALIFIED_XML_ID_RE,
    SLOP_COMMENT_RE,
)
from harness.checks.structural_pkg.python_model import (
    _check_class_body,
    _check_multi_company_class,
    _check_n_plus_one_loops,
    _check_new_model_oca_conventions,
    _check_route_decorators,
    _extract_model_meta,
    _extract_name_and_inherits,
    _has_valid_waiver,
    _is_extension_class,
    _is_raw_x2many_tuple,
    _WaiverCtx,
)


def _check_python_ast(
    py_file: Path,
    addon_dir: Path,
    base: Path,
    *,
    rel_in_addon: str,
    lines: list[str],
    tree: ast.Module,
    is_primitive_module: bool = False,
    enforce_tier_isolation: bool = True,
    custom_modules: set[str] | None = None,
    ban_slop_comments: bool = True,
    profile: dict[str, object] | None = None,
) -> tuple[
    list[Violation],
    list[tuple[str, str, int]],
    list[tuple[str, str, int]],
    list[tuple[str, str, int]],
]:
    """Run AST checks for Odoo anti-patterns and collect ACL/inherit/MC metadata."""
    violations: list[Violation] = []
    acl_models: list[tuple[str, str, int]] = []
    inherit_refs: list[tuple[str, str, int]] = []
    mc_models: list[tuple[str, str, int]] = []
    py_prof = dict((profile or {}).get("python") or {})

    rel_path = _rel_posix(py_file, base)
    wctx = _WaiverCtx(repo_root=base, addon_name=addon_dir.name, rel_path=rel_path)
    is_test_file = rel_in_addon.startswith("tests/")
    is_runtime_code = rel_in_addon.startswith(
        ("models/", "wizard/", "wizards/", "controllers/", "primitives/")
    )
    is_apps_tier = addon_dir.parent.name == "apps"
    blocked_custom_imports = custom_modules if (enforce_tier_isolation and is_apps_tier and custom_modules) else set()

    if ban_slop_comments and is_runtime_code and not is_test_file:
        try:
            tokens = tokenize.generate_tokens(io.StringIO("\n".join(lines)).readline)
            for tok_type, tok_str, start, _, _ in tokens:
                if tok_type == tokenize.COMMENT and SLOP_COMMENT_RE.search(tok_str):
                    violations.append(
                        Violation(
                            rule_id="ODOO19-SLOP-002",
                            severity="ERROR",
                            path=rel_path,
                            line=start[0],
                            message=(
                                "Unresolved slop/workaround comment found; implement root-cause fix "
                                "or track as a task in docs/06_project/tasks.json."
                            ),
                        )
                    )
        except tokenize.TokenError:
            pass

    if is_runtime_code and not is_test_file:
        violations.extend(_check_n_plus_one_loops(tree, rel_path, py_prof))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if py_prof.get("forbid_odoo_osv", True) and (
                    alias.name == "odoo.osv" or alias.name.startswith("odoo.osv.")
                ):
                    violations.append(
                        Violation(
                            rule_id="ODOO19-PY-006",
                            severity="ERROR",
                            path=rel_path,
                            line=node.lineno,
                            message="'odoo.osv' is deprecated in this Odoo version; use 'odoo.fields.Domain'.",
                        )
                    )
                if blocked_custom_imports and alias.name.startswith("odoo.addons."):
                    imported_mod = alias.name.split(".")[2] if len(alias.name.split(".")) >= 3 else ""
                    if imported_mod in blocked_custom_imports:
                        violations.append(
                            Violation(
                                rule_id="ODOO19-ARCH-001",
                                severity="ERROR",
                                path=rel_path,
                                line=node.lineno,
                                message=(
                                    f"Reusable module in 02_modules/apps/ must not import from "
                                    f"02_modules/custom/{imported_mod}."
                                ),
                            )
                        )

        elif isinstance(node, ast.ImportFrom):
            if (
                py_prof.get("forbid_odoo_osv", True)
                and node.module
                and (node.module == "odoo.osv" or node.module.startswith("odoo.osv."))
            ):
                violations.append(
                    Violation(
                        rule_id="ODOO19-PY-006",
                        severity="ERROR",
                        path=rel_path,
                        line=node.lineno,
                        message="'odoo.osv' is deprecated in this Odoo version; use 'odoo.fields.Domain'.",
                    )
                )
            if blocked_custom_imports and node.module and node.module.startswith("odoo.addons."):
                imported_mod = node.module.split(".")[2] if len(node.module.split(".")) >= 3 else ""
                if imported_mod in blocked_custom_imports:
                    violations.append(
                        Violation(
                            rule_id="ODOO19-ARCH-001",
                            severity="ERROR",
                            path=rel_path,
                            line=node.lineno,
                            message=(
                                f"Reusable module in 02_modules/apps/ must not import from "
                                f"02_modules/custom/{imported_mod}."
                            ),
                        )
                    )

        elif isinstance(node, ast.ClassDef):
            new_model, bases = _extract_model_meta(node)
            if new_model and (bases & ACL_MODEL_BASES):
                acl_models.append((new_model, rel_path, node.lineno))
            if new_model and (bases & ACL_MODEL_BASES) and is_runtime_code and not is_test_file:
                violations.extend(_check_new_model_oca_conventions(node, new_model, rel_path))
            if bases & ALL_MODEL_BASES:
                name_val, inherit_vals = _extract_name_and_inherits(node)
                for inh in inherit_vals:
                    if name_val and inh == name_val and not _is_extension_class(node):
                        continue
                    inherit_refs.append((inh, rel_path, node.lineno))
                if is_runtime_code and ("Model" in bases):
                    mc_viols, mc_model = _check_multi_company_class(
                        node, lines=lines, wctx=wctx
                    )
                    violations.extend(mc_viols)
                    if mc_model:
                        mc_models.append((mc_model, rel_path, node.lineno))
            violations.extend(
                _check_class_body(
                    node,
                    rel_path,
                    py_prof=py_prof,
                    is_model_class=bool(bases & ACL_MODEL_BASES),
                )
            )

        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if is_runtime_code and not is_test_file:
                violations.extend(
                    _check_route_decorators(
                        node,
                        lines=lines,
                        wctx=wctx,
                        forbid_type_json=bool(py_prof.get("forbid_route_type_json", True)),
                    )
                )

        elif isinstance(node, ast.Attribute):
            if node.attr == "_cr" and py_prof.get("forbid_self_cr", True):
                violations.append(
                    Violation(
                        rule_id="ODOO19-PY-004",
                        severity="ERROR",
                        path=rel_path,
                        line=node.lineno,
                        message="Direct '_cr' access is deprecated in this Odoo version; use 'self.env.cr'.",
                    )
                )
            elif node.attr == "groups_id" and py_prof.get("forbid_groups_id", True):
                violations.append(
                    Violation(
                        rule_id="ODOO19-PY-002",
                        severity="ERROR",
                        path=rel_path,
                        line=node.lineno,
                        message="'groups_id' was renamed to 'group_ids' in Odoo 19+.",
                    )
                )

        elif (
            isinstance(node, ast.Constant)
            and node.value == "groups_id"
            and py_prof.get("forbid_groups_id", True)
        ):
            violations.append(
                Violation(
                    rule_id="ODOO19-PY-002",
                    severity="ERROR",
                    path=rel_path,
                    line=node.lineno,
                    message="'groups_id' was renamed to 'group_ids' in Odoo 19+.",
                )
            )

        elif (
            isinstance(node, ast.List)
            and py_prof.get("forbid_raw_x2many_tuples", True)
            and is_runtime_code
            and not is_test_file
        ):
            for elt in node.elts:
                if _is_raw_x2many_tuple(elt):
                    violations.append(
                        Violation(
                            rule_id="ODOO19-PY-010",
                            severity="ERROR",
                            path=rel_path,
                            line=elt.lineno,
                            message=(
                                "Raw x2many command tuple is deprecated; "
                                "use `odoo.fields.Command` helpers (create/update/unlink/link/set)."
                            ),
                        )
                    )

        elif isinstance(node, ast.Call):
            violations.extend(
                _check_call_node(
                    node,
                    lines=lines,
                    wctx=wctx,
                    is_test_file=is_test_file,
                    is_runtime_code=is_runtime_code,
                    is_primitive_module=is_primitive_module,
                    py_prof=py_prof,
                )
            )

    return violations, acl_models, inherit_refs, mc_models


def _check_call_node(
    node: ast.Call,
    *,
    lines: list[str],
    wctx: _WaiverCtx,
    is_test_file: bool,
    is_runtime_code: bool,
    is_primitive_module: bool = False,
    py_prof: dict[str, object] | None = None,
) -> list[Violation]:
    """Check dangerous or deprecated calls (sudo, execute SQL, commit, read_group, access API)."""
    rel_path = wctx.rel_path
    violations: list[Violation] = []
    if not isinstance(node.func, ast.Attribute):
        return violations
    prof = py_prof or {}

    attr = node.func.attr
    if attr == "sudo" and is_runtime_code and not is_test_file:
        if not _has_valid_waiver(lines, range(node.lineno - 2, node.lineno), kind="sudo", wctx=wctx):
            violations.append(
                Violation(
                    rule_id="ODOO19-SEC-002",
                    severity="ERROR",
                    path=rel_path,
                    line=node.lineno,
                    message=(
                        "'.sudo()' requires an active '# WAIVER(sudo): DEC-YYYY-NNN' decision "
                        "comment on the same or preceding line. [AGENT-FIX] Wrap narrow privileged "
                        "operations in `primitives/` or record a human-approved waiver."
                    ),
                )
            )

    elif attr == "commit" and not is_test_file:
        if _looks_like_cursor(node.func.value):
            violations.append(
                Violation(
                    rule_id="ODOO19-PY-005",
                    severity="ERROR",
                    path=rel_path,
                    line=node.lineno,
                    message="Manual 'cr.commit()' is forbidden outside tests.",
                )
            )

    elif (
        attr == "read_group"
        and prof.get("forbid_read_group", True)
        and is_runtime_code
        and not is_test_file
    ):
        violations.append(
            Violation(
                rule_id="ODOO19-PY-007",
                severity="ERROR",
                path=rel_path,
                line=node.lineno,
                message=(
                    "'read_group()' is deprecated in Odoo 19+; "
                    "use '_read_group()' or 'formatted_read_group()'."
                ),
            )
        )

    elif (
        attr in {"check_access_rights", "check_access_rule", "_filter_access_rules"}
        and prof.get("forbid_check_access_rights", True)
    ):
        violations.append(
            Violation(
                rule_id="ODOO19-PY-009",
                severity="ERROR",
                path=rel_path,
                line=node.lineno,
                message=(
                    f"'{attr}()' is deprecated in Odoo 18+; "
                    "use 'check_access()', 'has_access()', or '_filtered_access()'."
                ),
            )
        )

    elif attr in {"execute", "execute_query"} and node.args:
        if _looks_like_cursor(node.func.value) or attr == "execute_query":
            first_arg = node.args[0]
            if _is_dynamic_sql_expr(first_arg):
                violations.append(
                    Violation(
                        rule_id="ODOO19-SEC-003",
                        severity="ERROR",
                        path=rel_path,
                        line=node.lineno,
                        message=(
                            "Dynamic string SQL interpolation/concatenation is forbidden; "
                            "use odoo.tools.SQL(...) or parameterized query tuples."
                        ),
                    )
                )
            elif (
                is_runtime_code
                and not is_test_file
                and not is_primitive_module
                and not _has_valid_waiver(lines, range(node.lineno - 2, node.lineno), kind="sql-review", wctx=wctx)
            ):
                violations.append(
                    Violation(
                        rule_id="ODOO19-ARCH-002",
                        severity="ERROR",
                        path=rel_path,
                        line=node.lineno,
                        message=(
                            "Direct SQL execution outside primitive_modules/primitives/ requires "
                            "'# WAIVER(sql-review): DEC-YYYY-NNN' on the same or preceding line (prefer ORM methods). "
                            "[AGENT-FIX] Wrap parameterized SQL helpers in `primitives/`."
                        ),
                    )
                )

    return violations


def _looks_like_cursor(expr: ast.AST) -> bool:
    """Heuristic check whether expr refers to cr / env.cr."""
    if isinstance(expr, ast.Name) and expr.id in {"cr", "_cr"}:
        return True
    if isinstance(expr, ast.Attribute) and expr.attr in {"cr", "_cr"}:
        return True
    return False


def _is_dynamic_sql_expr(expr: ast.AST) -> bool:
    """Detect f-strings, %, +, or .format(...) in SQL query argument."""
    if isinstance(expr, ast.JoinedStr):
        return True
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Mod, ast.Add)):
        return True
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and expr.func.attr == "format"
    ):
        return True
    return False


def _validate_cross_module_ref(
    qualified_id: str,
    *,
    addon_name: str,
    rel_path: str,
    lineno: int,
    combined_index: dict[str, dict[str, list[str]]] | None,
    trans_deps: set[str] | None,
    edition: str = "community",
    enterprise_only: set[str] | None = None,
) -> list[Violation]:
    """Validate mod.xml_id against transitive depends and target module XML IDs."""
    match = QUALIFIED_XML_ID_RE.match(qualified_id)
    if not match:
        return []
    target_mod, xml_id = match.group(1), match.group(2)
    if target_mod == addon_name:
        return []

    violations: list[Violation] = []
    if edition == "community" and enterprise_only and target_mod in enterprise_only:
        violations.append(
            Violation(
                rule_id="ODOO19-ED-001",
                severity="ERROR",
                path=rel_path,
                line=lineno,
                message=(
                    f"XML ID {qualified_id!r} targets Enterprise-only module {target_mod!r} "
                    "in Community edition."
                ),
            )
        )
    if combined_index is None or trans_deps is None:
        return violations
    if target_mod not in trans_deps:
        violations.append(
            Violation(
                rule_id="ODOO19-XML-006",
                severity="ERROR",
                path=rel_path,
                line=lineno,
                message=(
                    f"Cross-module XML ID {qualified_id!r} references {target_mod!r}, "
                    "which is not in transitive manifest 'depends'."
                ),
            )
        )
    if target_mod in combined_index:
        known_ids = combined_index[target_mod].get("xml_ids", [])
        is_dynamic_module_id = (
            target_mod == "base"
            and xml_id.startswith("module_")
            and xml_id[len("module_") :] in combined_index
        )
        if xml_id not in known_ids and not is_dynamic_module_id:
            violations.append(
                Violation(
                    rule_id="ODOO19-XML-007",
                    severity="ERROR",
                    path=rel_path,
                    line=lineno,
                    message=f"XML ID {qualified_id!r} was not found in module {target_mod!r}.",
                )
            )
    return violations
