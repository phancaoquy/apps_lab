"""Odoo model metadata, multi-company, route decorator, waiver, and class-body checks."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

from harness.checks.check_types import Violation
from harness.checks.structural_pkg.constants import (
    ALL_MODEL_BASES,
    MODEL_DOT_NAME_RE,
    RELATIONAL_FIELDS,
    SHARED_COMODEL_PREFIXES,
    SHARED_COMODELS,
    WAIVER_COMMENT_RE,
)
from harness.core.decisions_store import read_decisions


def _extract_model_meta(class_node: ast.ClassDef) -> tuple[str | None, set[str]]:
    """Return (new_model_name_if_new, base_names_set) for an Odoo model class."""
    bases = set()
    for b in class_node.bases:
        if isinstance(b, ast.Attribute):
            bases.add(b.attr)
        elif isinstance(b, ast.Name):
            bases.add(b.id)

    if not (bases & ALL_MODEL_BASES):
        return None, bases

    name_val, inherit_vals = _extract_name_and_inherits(class_node)
    if not name_val or name_val in inherit_vals:
        return None, bases
    return name_val, bases


def _extract_name_and_inherits(class_node: ast.ClassDef) -> tuple[str | None, list[str]]:
    """Extract literal _name and _inherit strings from an Odoo model class body."""
    name_val: str | None = None
    inherit_vals: list[str] = []
    for stmt in class_node.body:
        if not isinstance(stmt, ast.Assign):
            continue
        for target in stmt.targets:
            if not isinstance(target, ast.Name):
                continue
            if (
                target.id == "_name"
                and isinstance(stmt.value, ast.Constant)
                and isinstance(stmt.value.value, str)
            ):
                name_val = stmt.value.value
            elif target.id == "_inherit":
                if isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                    inherit_vals.append(stmt.value.value)
                elif isinstance(stmt.value, (ast.List, ast.Tuple)):
                    for elt in stmt.value.elts:
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                            inherit_vals.append(elt.value)
    return name_val, inherit_vals


@dataclass(frozen=True)
class _WaiverCtx:
    repo_root: Path
    addon_name: str
    rel_path: str


def _decision_matches_waiver(
    rec: dict[str, object],
    dec_ids: list[str],
    kind: str,
    wctx: _WaiverCtx,
) -> bool:
    if (
        rec.get("decision_id") not in dec_ids
        or rec.get("waiver_kind") != kind
        or rec.get("target_unit") != wctx.addon_name
    ):
        return False
    scope_f = rec.get("scope_file")
    if not scope_f:
        return True
    rel_norm = wctx.rel_path.replace("\\", "/").lstrip("./")
    sf = str(scope_f).strip().replace("\\", "/").lstrip("./")
    return rel_norm == sf or rel_norm.endswith(f"/{sf}")


def _has_valid_waiver(
    lines: list[str],
    line_range: range,
    *,
    kind: str,
    wctx: _WaiverCtx,
) -> bool:
    """Return True if any line in line_range has an active DEC waiver matching kind & unit."""
    dec_ids = [
        match.group(2)
        for idx in line_range
        if 0 <= idx < len(lines)
        for match in WAIVER_COMMENT_RE.finditer(lines[idx])
        if match.group(1) == kind
    ]
    if not dec_ids:
        return False
    try:
        records = read_decisions(wctx.repo_root, wctx.addon_name)
    except (ValueError, OSError):
        return False
    return any(_decision_matches_waiver(rec, dec_ids, kind, wctx) for rec in records)


def _route_comment_range(lines: list[str], dec_lineno: int, func_lineno: int) -> range:
    start_idx = max(0, dec_lineno - 1)
    idx = start_idx - 1
    while idx >= 0 and lines[idx].strip().startswith("#"):
        start_idx = idx
        idx -= 1
    end_idx = min(len(lines), max(dec_lineno, func_lineno))
    return range(start_idx, end_idx)


def _extract_comodel(call_node: ast.Call) -> str | None:
    """Extract constant string comodel_name from fields.Many2one/One2many/Many2many call."""
    if call_node.args and isinstance(call_node.args[0], ast.Constant):
        if isinstance(call_node.args[0].value, str):
            return call_node.args[0].value
    for kw in call_node.keywords:
        if kw.arg == "comodel_name" and isinstance(kw.value, ast.Constant):
            if isinstance(kw.value.value, str):
                return kw.value.value
    return None


def _has_true_kwarg(call_node: ast.Call, kw_name: str) -> bool:
    for kw in call_node.keywords:
        if kw.arg == kw_name and isinstance(kw.value, ast.Constant) and kw.value.value is True:
            return True
    return False


def _check_multi_company_class(
    class_node: ast.ClassDef,
    *,
    lines: list[str],
    wctx: _WaiverCtx,
) -> tuple[list[Violation], str | None]:
    """Check _check_company_auto and check_company=True when class defines company_id."""
    rel_path = wctx.rel_path
    violations: list[Violation] = []
    if _has_valid_waiver(lines, range(class_node.lineno - 2, class_node.lineno), kind="multi-company-exempt", wctx=wctx):
        return violations, None

    name_val, inherit_vals = _extract_name_and_inherits(class_node)
    model_name = name_val or (inherit_vals[0] if len(inherit_vals) == 1 else None)

    has_company_id = False
    has_check_company_auto = False
    rel_fields: list[tuple[str, str | None, ast.Call, int]] = []

    for stmt in class_node.body:
        if not isinstance(stmt, ast.Assign):
            continue
        for target in stmt.targets:
            if not isinstance(target, ast.Name):
                continue
            if (
                target.id == "_check_company_auto"
                and isinstance(stmt.value, ast.Constant)
                and stmt.value.value is True
            ):
                has_check_company_auto = True
            if isinstance(stmt.value, ast.Call):
                field_type = _field_call_name(stmt.value)
                if field_type in RELATIONAL_FIELDS:
                    comodel = _extract_comodel(stmt.value)
                    if target.id == "company_id" and comodel == "res.company":
                        has_company_id = True
                    elif target.id != "company_id":
                        rel_fields.append((target.id, comodel, stmt.value, stmt.lineno))

    if not has_company_id:
        return violations, None

    if not has_check_company_auto:
        violations.append(
            Violation(
                rule_id="ODOO19-MC-001",
                severity="ERROR",
                path=rel_path,
                line=class_node.lineno,
                message=(
                    f"Model {model_name or class_node.name!r} defines 'company_id' so it must "
                    "set '_check_company_auto = True'."
                ),
            )
        )

    for field_name, comodel, call_node, lineno in rel_fields:
        if comodel and (
            comodel in SHARED_COMODELS or comodel.startswith(SHARED_COMODEL_PREFIXES)
        ):
            continue
        if _has_valid_waiver(lines, range(lineno - 2, lineno), kind="check-company-exempt", wctx=wctx):
            continue
        if not _has_true_kwarg(call_node, "check_company"):
            violations.append(
                Violation(
                    rule_id="ODOO19-MC-003",
                    severity="ERROR",
                    path=rel_path,
                    line=lineno,
                    message=(
                        f"Relational field {field_name!r} on multi-company model must set "
                        "'check_company=True' (or annotate '# WAIVER(check-company-exempt): DEC-YYYY-NNN')."
                    ),
                )
            )

    return violations, model_name


def _field_call_name(call_node: ast.Call) -> str | None:
    if isinstance(call_node.func, ast.Attribute):
        return call_node.func.attr
    if isinstance(call_node.func, ast.Name):
        return call_node.func.id
    return None


def _check_route_decorators(
    func_node: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    lines: list[str],
    wctx: _WaiverCtx,
    forbid_type_json: bool = True,
) -> list[Violation]:
    """Check @http.route / @route decorators for Odoo 19 JSON-RPC and auth/CSRF reviews."""
    rel_path = wctx.rel_path
    violations: list[Violation] = []
    for dec in func_node.decorator_list:
        if not isinstance(dec, ast.Call):
            continue
        dec_name = _field_call_name(dec)
        if dec_name != "route":
            continue
        for kw in dec.keywords:
            if (
                forbid_type_json
                and kw.arg == "type"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value == "json"
            ):
                violations.append(
                    Violation(
                        rule_id="ODOO19-PY-008",
                        severity="ERROR",
                        path=rel_path,
                        line=dec.lineno,
                        message="@route(type='json') is deprecated in Odoo 19+; use type='jsonrpc'.",
                    )
                )
            elif (
                kw.arg == "auth"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value in {"public", "none"}
            ):
                if not _has_valid_waiver(
                    lines, _route_comment_range(lines, dec.lineno, func_node.lineno), kind="auth-review", wctx=wctx
                ):
                    violations.append(
                        Violation(
                            rule_id="ODOO19-SEC-004",
                            severity="ERROR",
                            path=rel_path,
                            line=dec.lineno,
                            message=(
                                f"Route with auth={kw.value.value!r} requires an active "
                                "'# WAIVER(auth-review): DEC-YYYY-NNN' decision comment."
                            ),
                        )
                    )
            elif (
                kw.arg == "csrf"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value is False
            ):
                if not _has_valid_waiver(
                    lines, _route_comment_range(lines, dec.lineno, func_node.lineno), kind="csrf-review", wctx=wctx
                ):
                    violations.append(
                        Violation(
                            rule_id="ODOO19-SEC-004",
                            severity="ERROR",
                            path=rel_path,
                            line=dec.lineno,
                            message=(
                                "Route with csrf=False requires an active "
                                "'# WAIVER(csrf-review): DEC-YYYY-NNN' decision comment."
                            ),
                        )
                    )
    return violations


def _is_raw_x2many_tuple(node: ast.AST) -> bool:
    """Return True for legacy Odoo x2many 3-tuples like `(0, 0, {...})` or `(6, 0, ids)`."""
    if not isinstance(node, ast.Tuple) or len(node.elts) != 3:
        return False
    code_elt, id_elt, third_elt = node.elts
    if not isinstance(code_elt, ast.Constant) or type(code_elt.value) is not int:
        return False
    code = code_elt.value
    if code in {0, 1}:
        return isinstance(third_elt, ast.Dict)
    if code == 6:
        id_zero = isinstance(id_elt, ast.Constant) and id_elt.value == 0
        return id_zero and isinstance(
            third_elt, (ast.List, ast.Call, ast.Attribute, ast.Name, ast.Set, ast.Tuple)
        )
    if code in {2, 3, 4}:
        third_zero = isinstance(third_elt, ast.Constant) and third_elt.value in (0, False)
        nonzero_or_expr = isinstance(id_elt, (ast.Name, ast.Attribute, ast.Call)) or (
            isinstance(id_elt, ast.Constant)
            and type(id_elt.value) is int
            and id_elt.value > 0
        )
        return third_zero and nonzero_or_expr
    return False


def _has_decorator_named(func: ast.FunctionDef | ast.AsyncFunctionDef, target: str) -> bool:
    for dec in func.decorator_list:
        if isinstance(dec, ast.Name) and dec.id == target:
            return True
        if isinstance(dec, ast.Attribute) and dec.attr == target:
            return True
    return False


def _check_n_plus_one_loops(
    tree: ast.Module,
    rel_path: str,
    py_prof: dict[str, object],
) -> list[Violation]:
    """Warn on ORM search()/search_count()/browse() inside `for ... in self:` loops."""
    if not py_prof.get("warn_n_plus_one_in_self_loop", True):
        return []
    violations: list[Violation] = []
    for loop in ast.walk(tree):
        if not isinstance(loop, ast.For):
            continue
        if not (isinstance(loop.iter, ast.Name) and loop.iter.id == "self"):
            continue
        for inner in ast.walk(loop):
            if not isinstance(inner, ast.Call):
                continue
            if (
                isinstance(inner.func, ast.Attribute)
                and inner.func.attr in {"search", "search_count", "browse"}
            ):
                violations.append(
                    Violation(
                        rule_id="ODOO19-PERF-001",
                        severity="WARNING",
                        path=rel_path,
                        line=inner.lineno,
                        message=(
                            f"Potential N+1 ORM query '.{inner.func.attr}()' inside "
                            "'for ... in self:' loop; batch or prefetch outside loop."
                        ),
                    )
                )
    return violations


def _is_extension_class(class_node: ast.ClassDef) -> bool:
    name_val, inherit_vals = _extract_name_and_inherits(class_node)
    return bool(inherit_vals) and (name_val is None or name_val in inherit_vals)


def _check_new_model_oca_conventions(
    class_node: ast.ClassDef,
    model_name: str,
    rel_path: str,
) -> list[Violation]:
    """Enforce OCA _description and dot-notation _name on new Odoo models."""
    violations: list[Violation] = []
    name_lineno = class_node.lineno
    has_description = False

    for stmt in class_node.body:
        if not isinstance(stmt, ast.Assign):
            continue
        for target in stmt.targets:
            if not isinstance(target, ast.Name):
                continue
            if target.id == "_name":
                name_lineno = stmt.lineno
            elif (
                target.id == "_description"
                and isinstance(stmt.value, ast.Constant)
                and isinstance(stmt.value.value, str)
                and stmt.value.value.strip()
            ):
                has_description = True

    if not has_description:
        violations.append(
            Violation(
                rule_id="OCA-MODEL-001",
                severity="ERROR",
                path=rel_path,
                line=class_node.lineno,
                message=(
                    f"Model {model_name!r} is missing a non-empty '_description' attribute; "
                    "add `_description = \"<Human Title>\"` per OCA guidelines."
                ),
            )
        )

    if not MODEL_DOT_NAME_RE.match(model_name):
        suggested = model_name.replace("_", ".")
        violations.append(
            Violation(
                rule_id="OCA-MODEL-002",
                severity="ERROR",
                path=rel_path,
                line=name_lineno,
                message=(
                    f"Model _name {model_name!r} must use lowercase dot notation without "
                    f"underscores (rename to {suggested!r})."
                ),
            )
        )

    return violations


def _check_class_body(
    class_node: ast.ClassDef,
    rel_path: str,
    *,
    py_prof: dict[str, object] | None = None,
    is_model_class: bool = False,
) -> list[Violation]:
    """Check Odoo model class attributes and deprecated methods."""
    violations: list[Violation] = []
    prof = py_prof or {}
    for stmt in class_node.body:
        if isinstance(stmt, ast.Assign) and prof.get("forbid_sql_constraints", True):
            for target in stmt.targets:
                if isinstance(target, ast.Name) and target.id == "_sql_constraints":
                    violations.append(
                        Violation(
                            rule_id="ODOO19-PY-001",
                            severity="ERROR",
                            path=rel_path,
                            line=stmt.lineno,
                            message=(
                                "'_sql_constraints' is deprecated in Odoo 19+; "
                                "use 'models.Constraint(...)'."
                            ),
                        )
                    )
        elif isinstance(stmt, ast.FunctionDef):
            if stmt.name == "name_get" and prof.get("forbid_name_get", True):
                violations.append(
                    Violation(
                        rule_id="ODOO19-PY-003",
                        severity="ERROR",
                        path=rel_path,
                        line=stmt.lineno,
                        message=(
                            "'name_get()' was removed in Odoo 17+; "
                            "override '_compute_display_name()' instead."
                        ),
                    )
                )
            elif (
                stmt.name == "create"
                and is_model_class
                and prof.get("require_model_create_multi", True)
                and not _has_decorator_named(stmt, "model_create_multi")
            ):
                violations.append(
                    Violation(
                        rule_id="ODOO19-PY-011",
                        severity="ERROR",
                        path=rel_path,
                        line=stmt.lineno,
                        message=(
                            "Model 'create()' override must be decorated with "
                            "'@api.model_create_multi'."
                        ),
                    )
                )
    return violations
