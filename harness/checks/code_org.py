"""Deterministic LOC and low-level Python/Odoo + JS/OWL code organization checks."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from harness.checks.check_types import Violation, _rel_posix
from harness.checks.code_org_js import (
    _check_js_owl_file,
    _check_js_test_file,
    count_js_sloc,
)
from harness.checks.code_org_sloc import count_python_node_sloc, count_python_sloc
from harness.standards import get_effective_odoo_version, load_standards_profile

DEFAULT_CODE_ORG_CONFIG: dict[str, Any] = {
    "max_function_sloc": 60,
    "max_class_sloc": 300,
    "max_class_bases": 1,
    "max_cyclomatic_complexity": 10,
    "max_nesting_depth": 3,
    "max_params": 3,
    "enforce_pure_domain": True,
    "enforce_owl_boundaries": True,
}

NESTING_NODE_TYPES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.Match,
)
EXEMPT_OVERRIDE_PARAMS = {
    "name_search",
    "search_read",
    "_read_group",
    "formatted_read_group",
    "web_search_read",
    "fields_get",
    "default_get",
    "onchange",
    "_compute_display_name",
}
FORBIDDEN_DOMAIN_IMPORTS = {
    "odoo",
    "os",
    "pathlib",
    "requests",
    "urllib",
    "httpx",
    "socket",
    "subprocess",
    "psycopg2",
    "sqlite3",
    "shutil",
    "tempfile",
}
FORBIDDEN_DOMAIN_TIME_ATTRS = {
    ("datetime", "now"),
    ("datetime", "utcnow"),
    ("date", "today"),
    ("time", "time"),
    ("time", "sleep"),
}
FORBIDDEN_DOMAIN_ATTRS = {"env", "cr", "sudo"}
def _is_ignored_file(rel: str) -> bool:
    return (
        rel.startswith(("migrations/", "static/lib/", "static/src/lib/"))
        or rel.endswith(".min.js")
        or rel == "__manifest__.py"
        or Path(rel).name == "__init__.py"
    )


def _is_test_file(rel: str) -> bool:
    return rel.startswith(("tests/", "static/tests/")) or rel.endswith(
        (".test.js", ".spec.js")
    )



def _nesting_depth_for_body(stmts: list[ast.stmt], current_depth: int) -> int:
    peak = current_depth
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(stmt, NESTING_NODE_TYPES):
            peak = max(peak, _nesting_depth_for_stmt(stmt, current_depth))
    return peak


def _nesting_depth_for_stmt(stmt: ast.stmt, current_depth: int) -> int:
    inner = current_depth + 1
    peak = inner
    if isinstance(stmt, ast.If):
        peak = max(peak, _nesting_depth_for_body(stmt.body, inner))
        if len(stmt.orelse) == 1 and isinstance(stmt.orelse[0], ast.If):
            return max(peak, _nesting_depth_for_stmt(stmt.orelse[0], current_depth))
        return max(peak, _nesting_depth_for_body(stmt.orelse, inner))

    for branch in (
        getattr(stmt, "body", []),
        getattr(stmt, "orelse", []),
        getattr(stmt, "finalbody", []),
    ):
        peak = max(peak, _nesting_depth_for_body(branch, inner))
    for handler in getattr(stmt, "handlers", []):
        peak = max(peak, _nesting_depth_for_body(handler.body, inner))
    for case in getattr(stmt, "cases", []):
        peak = max(peak, _nesting_depth_for_body(case.body, inner))
    return peak


def _count_business_params(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    in_class: bool,
) -> int:
    positional = list(func.args.posonlyargs) + list(func.args.args)
    kwonly = list(func.args.kwonlyargs)
    is_static = any(
        isinstance(dec, ast.Name) and dec.id == "staticmethod"
        for dec in func.decorator_list
    )
    has_receiver = in_class and not is_static and bool(positional)
    if has_receiver and positional[0].arg in {"self", "cls"}:
        positional = positional[1:]
    return len(positional) + len(kwonly)


def _check_python_function(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    lines: list[str],
    rel_path: str,
    cfg: dict[str, Any],
) -> list[Violation]:
    in_class = bool(cfg.get("_in_class", False))
    violations: list[Violation] = []
    max_fn_sloc = int(cfg.get("max_function_sloc", 60))
    max_depth = int(cfg.get("max_nesting_depth", 3))
    max_params = int(cfg.get("max_params", 3))

    sloc = count_python_node_sloc(node, lines)
    if sloc > max_fn_sloc:
        violations.append(
            Violation(
                rule_id="CODE-ORG-PY-001",
                severity="ERROR",
                path=rel_path,
                line=node.lineno,
                message=(
                    f"Function {node.name!r} has {sloc} SLOC (max {max_fn_sloc}). "
                    "[AGENT-FIX] Do not split into sequential stub helpers; extract "
                    "pure business calculations into `domain/` and keep only ORM "
                    "orchestration here."
                ),
            )
        )

    depth = _nesting_depth_for_body(node.body, 0)
    if depth > max_depth:
        violations.append(
            Violation(
                rule_id="CODE-ORG-PY-004",
                severity="ERROR",
                path=rel_path,
                line=node.lineno,
                message=(
                    f"Function {node.name!r} nesting depth is {depth} "
                    f"(max {max_depth}). [AGENT-FIX] Use guard clauses / early returns "
                    "or extract sub-steps to `domain/`."
                ),
            )
        )

    if node.name not in EXEMPT_OVERRIDE_PARAMS:
        param_count = _count_business_params(node, in_class=in_class)
        if param_count > max_params:
            violations.append(
                Violation(
                    rule_id="CODE-ORG-PY-005",
                    severity="ERROR",
                    path=rel_path,
                    line=node.lineno,
                    message=(
                        f"Function {node.name!r} takes {param_count} parameters "
                        f"(max {max_params}). [AGENT-FIX] Group inputs into a "
                        "TypedDict or dataclass in `domain/types.py`."
                    ),
                )
            )
    return violations


def _check_python_class(
    node: ast.ClassDef,
    lines: list[str],
    rel_path: str,
    cfg: dict[str, Any],
) -> list[Violation]:
    violations: list[Violation] = []
    max_cls_sloc = int(cfg.get("max_class_sloc", 300))
    max_bases = int(cfg.get("max_class_bases", 1))

    sloc = count_python_node_sloc(node, lines)
    if sloc > max_cls_sloc:
        violations.append(
            Violation(
                rule_id="CODE-ORG-PY-002",
                severity="ERROR",
                path=rel_path,
                line=node.lineno,
                message=(
                    f"Class {node.name!r} has {sloc} SLOC (max {max_cls_sloc}). "
                    "[AGENT-FIX] Extract pure domain rules and calculations into "
                    "modules under `domain/`."
                ),
            )
        )

    if len(node.bases) > max_bases:
        violations.append(
            Violation(
                rule_id="CODE-ORG-PY-003",
                severity="ERROR",
                path=rel_path,
                line=node.lineno,
                message=(
                    f"Class {node.name!r} has {len(node.bases)} Python bases "
                    f"(max {max_bases}). [AGENT-FIX] Inherit at most 1 Python base "
                    "class; compose Odoo mixins via `_inherit`."
                ),
            )
        )
    return violations


def _bad_domain_call_name(fn: ast.expr) -> str:
    if isinstance(fn, ast.Name) and fn.id == "open":
        return "open()"
    if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
        pair = (fn.value.id, fn.attr)
        if pair in FORBIDDEN_DOMAIN_TIME_ATTRS or fn.value.id == "random":
            return f"{fn.value.id}.{fn.attr}()"
    return ""


def _check_pure_domain_node(node: ast.AST, rel_path: str) -> list[Violation]:
    if isinstance(node, ast.Import):
        return [
            Violation(
                rule_id="CODE-ORG-PY-006",
                severity="ERROR",
                path=rel_path,
                line=node.lineno,
                message=(
                    f"Pure `domain/` forbids importing {alias.name!r}. "
                    "[AGENT-FIX] Pass pure Python data structures from `models/`."
                ),
            )
            for alias in node.names
            if alias.name.split(".", 1)[0] in FORBIDDEN_DOMAIN_IMPORTS
        ]
    if (
        isinstance(node, ast.ImportFrom)
        and node.module
        and node.module.split(".", 1)[0] in FORBIDDEN_DOMAIN_IMPORTS
    ):
        return [
            Violation(
                rule_id="CODE-ORG-PY-006",
                severity="ERROR",
                path=rel_path,
                line=node.lineno,
                message=(
                    f"Pure `domain/` forbids importing from {node.module!r}. "
                    "[AGENT-FIX] Keep `domain/` 100% pure Python."
                ),
            )
        ]
    if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_DOMAIN_ATTRS:
        return [
            Violation(
                rule_id="CODE-ORG-PY-006",
                severity="ERROR",
                path=rel_path,
                line=node.lineno,
                message=(
                    f"Pure `domain/` forbids ORM/DB attribute `.{node.attr}`. "
                    "[AGENT-FIX] Extract values in `models/` and pass pure types."
                ),
            )
        ]
    if isinstance(node, ast.Call):
        bad_call = _bad_domain_call_name(node.func)
        if bad_call:
            return [
                Violation(
                    rule_id="CODE-ORG-PY-006",
                    severity="ERROR",
                    path=rel_path,
                    line=node.lineno,
                    message=(
                        f"Pure `domain/` forbids non-deterministic/IO call {bad_call}. "
                        "[AGENT-FIX] Inject timestamps or data as parameters."
                    ),
                )
            ]
    return []


def _check_pure_python_domain(tree: ast.Module, rel_path: str) -> list[Violation]:
    violations: list[Violation] = []
    for node in ast.walk(tree):
        violations.extend(_check_pure_domain_node(node, rel_path))
    return violations


def _walk_python_org(
    tree: ast.Module,
    lines: list[str],
    rel_path: str,
    cfg: dict[str, Any],
) -> list[Violation]:
    violations: list[Violation] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            violations.extend(_check_python_class(node, lines, rel_path, cfg))
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    class_cfg = {**cfg, "_in_class": True}
                    violations.extend(
                        _check_python_function(item, lines, rel_path, class_cfg)
                    )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            violations.extend(_check_python_function(node, lines, rel_path, cfg))
    return violations



def _check_file_sloc_limits(
    sloc: int,
    rel_path: str,
    loc_cfg: dict[str, Any],
) -> list[Violation]:
    soft = int(loc_cfg.get("file_soft_sloc", 500))
    hard = int(loc_cfg.get("file_hard_sloc", 1000))
    if sloc > hard:
        return [
            Violation(
                rule_id="CODE-LOC-002",
                severity="ERROR",
                path=rel_path,
                line=1,
                message=(
                    f"Source file has {sloc} SLOC (hard limit {hard}). "
                    "[AGENT-FIX] Split cohesive responsibilities into smaller "
                    "modules under `domain/` or `static/src/domain/`."
                ),
            )
        ]
    if sloc > soft:
        return [
            Violation(
                rule_id="CODE-LOC-001",
                severity="WARNING",
                path=rel_path,
                line=1,
                message=(
                    f"Source file has {sloc} SLOC (soft limit {soft}). "
                    "Consider splitting to reduce multi-agent merge conflicts."
                ),
            )
        ]
    return []


def _check_addon_totals(
    addon_rel: str,
    source_sloc: int,
    test_sloc: int,
    loc_cfg: dict[str, Any],
) -> list[Violation]:
    violations: list[Violation] = []
    feat_soft = int(loc_cfg.get("feature_soft_sloc", 2500))
    feat_hard = int(loc_cfg.get("feature_hard_sloc", 4000))
    if source_sloc > feat_hard:
        violations.append(
            Violation(
                rule_id="CODE-LOC-004",
                severity="ERROR",
                path=addon_rel,
                line=1,
                message=(
                    f"Feature addon total source SLOC is {source_sloc} "
                    f"(hard limit {feat_hard}). [AGENT-FIX] Extract shared logic "
                    "to `02_modules/apps/` or split sub-features."
                ),
            )
        )
    elif source_sloc > feat_soft:
        violations.append(
            Violation(
                rule_id="CODE-LOC-003",
                severity="WARNING",
                path=addon_rel,
                line=1,
                message=(
                    f"Feature addon total source SLOC is {source_sloc} "
                    f"(soft limit {feat_soft})."
                ),
            )
        )

    min_src = int(loc_cfg.get("min_source_sloc_for_ratio", 50))
    min_ratio = float(loc_cfg.get("min_test_to_source_ratio", 0.8))
    if source_sloc >= min_src and (test_sloc / source_sloc) < min_ratio:
        ratio = round(test_sloc / source_sloc, 2)
        violations.append(
            Violation(
                rule_id="CODE-LOC-005",
                severity="ERROR",
                path=addon_rel,
                line=1,
                message=(
                    f"Test-to-source SLOC ratio is {ratio} ({test_sloc}/"
                    f"{source_sloc}), below required {min_ratio}. "
                    "[AGENT-FIX] Add unit/integration tests instead of trimming code."
                ),
            )
        )
    return violations


def _analyze_python_source(
    text: str,
    rel_path: str,
    rel_in_addon: str,
    org_cfg: dict[str, Any],
) -> list[Violation]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError:
        return []
    viols = _walk_python_org(tree, text.splitlines(), rel_path, org_cfg)
    if org_cfg.get("enforce_pure_domain", True) and rel_in_addon.startswith("domain/"):
        viols.extend(_check_pure_python_domain(tree, rel_path))
    return viols


def check_addon_code_organization(
    addon_dir: Path,
    base: Path,
    cfg: dict[str, Any],
) -> list[Violation]:
    """Run deterministic LOC limits and low-level Python/JS-OWL checks on an addon."""
    loc_cfg = cfg.get("loc_limits", {})
    org_cfg = DEFAULT_CODE_ORG_CONFIG
    odoo_ver = get_effective_odoo_version(base, cfg)
    fe_prof = dict(load_standards_profile(odoo_ver, base).get("frontend") or {})
    violations: list[Violation] = []
    source_sloc = 0
    test_sloc = 0
    addon_rel = _rel_posix(addon_dir, base)

    for path in sorted(addon_dir.rglob("*")):
        suffix = path.suffix.lower()
        if not path.is_file() or suffix not in {".py", ".js"}:
            continue
        rel_in_addon = path.relative_to(addon_dir).as_posix()
        if _is_ignored_file(rel_in_addon):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        sloc = count_python_sloc(text) if suffix == ".py" else count_js_sloc(text)
        if _is_test_file(rel_in_addon):
            test_sloc += sloc
            if suffix == ".js":
                violations.extend(
                    _check_js_test_file(text, _rel_posix(path, base), fe_prof)
                )
            continue

        source_sloc += sloc
        rel_path = _rel_posix(path, base)
        violations.extend(_check_file_sloc_limits(sloc, rel_path, loc_cfg))
        if suffix == ".py":
            violations.extend(
                _analyze_python_source(text, rel_path, rel_in_addon, org_cfg)
            )
        else:
            violations.extend(
                _check_js_owl_file(
                    text, (rel_path, rel_in_addon), org_cfg, fe_prof
                )
            )

    violations.extend(_check_addon_totals(addon_rel, source_sloc, test_sloc, loc_cfg))
    return violations
