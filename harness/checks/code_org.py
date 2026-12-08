"""Deterministic LOC and low-level Python/Odoo + JS/OWL code organization checks."""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

from harness.checks.odoo19_structural import Violation, _rel_posix
from harness.standards import get_effective_odoo_version, load_standards_profile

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
JS_SLOP_RE = re.compile(r"//\s*(?:TODO|FIXME|HACK|XXX|WORKAROUND)\b", re.IGNORECASE)
JS_BLOCK_SLOP_RE = re.compile(
    r"/\*[\s\S]*?\b(?:TODO|FIXME|HACK|XXX|WORKAROUND)\b[\s\S]*?\*/",
    re.IGNORECASE,
)
JS_CLASS_RE = re.compile(
    r"\bclass\s+([A-Za-z_$][A-Za-z0-9_$]*)"
    r"(?:\s+extends\s+([A-Za-z_$][A-Za-z0-9_$.]*))?\s*\{",
)
JS_PROPS_MUTATION_RE = re.compile(r"\bthis\.props\.[A-Za-z_$][A-Za-z0-9_$]*\s*=[^=]")
JS_TEMPLATE_RE = re.compile(r"\bstatic\s+template\s*=")
JS_DOMAIN_IMPORT_RE = re.compile(
    r"""(?:import|from)\s+['"]"""
    r"""(?:@odoo/owl|@web/|@mail/|\.\./(?:services|components|views))""",
)
JS_DOMAIN_FORBIDDEN_RE = re.compile(
    r"""\b(?:fetch\s*\(|XMLHttpRequest\b|window\.|document\.|localStorage\b|"""
    r"""sessionStorage\b|Date\.now\s*\(|new\s+Date\s*\(\s*\)|Math\.random\s*\()"""
)
JS_COMPONENT_IO_RE = re.compile(
    r"""\bfetch\s*\(|\bXMLHttpRequest\b|\blocalStorage\b|\bsessionStorage\b|"""
    r"""\.(?:innerHTML|outerHTML)\s*=|document\.write\s*\("""
)
JS_USE_SERVICE_RPC_RE = re.compile(r"""\buseService\s*\(\s*['"]rpc['"]\s*\)""")
JS_ODOO_DEFINE_RE = re.compile(r"""\bodoo\.define\s*\(""")
JS_QUNIT_RE = re.compile(r"""\bQUnit\.(?:module|test)\s*\(""")


def _docstring_lines(node: ast.AST) -> set[int]:
    body = getattr(node, "body", None)
    if not isinstance(body, list) or not body:
        return set()
    first = body[0]
    if (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    ):
        end = getattr(first, "end_lineno", first.lineno) or first.lineno
        return set(range(first.lineno, end + 1))
    return set()


def count_python_node_sloc(node: ast.AST, lines: list[str]) -> int:
    """Count non-blank, non-comment, non-docstring lines in an AST node."""
    start = getattr(node, "lineno", 1)
    end = getattr(node, "end_lineno", start) or start
    doc_lines = _docstring_lines(node)
    total = 0
    for lineno in range(start, min(end, len(lines)) + 1):
        if lineno in doc_lines:
            continue
        stripped = lines[lineno - 1].strip()
        if stripped and not stripped.startswith("#"):
            total += 1
    return total


def count_python_sloc(source: str) -> int:
    """Count physical Python SLOC excluding blanks, comments, and node docstrings."""
    lines = source.splitlines()
    doc_lines: set[int] = set()
    try:
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(
                node,
                (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef),
            ):
                doc_lines.update(_docstring_lines(node))
    except SyntaxError:
        pass
    return sum(
        1
        for idx, raw in enumerate(lines, start=1)
        if idx not in doc_lines and raw.strip() and not raw.strip().startswith("#")
    )


def _consume_js_line_comment(source: str, idx: int, out: list[str]) -> int:
    while idx < len(source) and source[idx] != "\n":
        out.append(" ")
        idx += 1
    return idx


def _consume_js_block_comment(source: str, idx: int, out: list[str]) -> int:
    out.extend([" ", " "])
    idx += 2
    while idx < len(source):
        if source[idx] == "*" and source[idx + 1 : idx + 2] == "/":
            out.extend([" ", " "])
            return idx + 2
        out.append("\n" if source[idx] == "\n" else " ")
        idx += 1
    return idx


def _consume_js_string(
    source: str,
    idx: int,
    out: list[str],
    *,
    mask_strings: bool,
) -> int:
    quote = source[idx]
    out.append(" " if mask_strings else quote)
    idx += 1
    while idx < len(source):
        ch = source[idx]
        if ch == "\\" and idx + 1 < len(source):
            nxt = source[idx + 1]
            out.append(" " if mask_strings else ch)
            out.append("\n" if nxt == "\n" else (" " if mask_strings else nxt))
            idx += 2
            continue
        out.append("\n" if ch == "\n" else (" " if mask_strings else ch))
        idx += 1
        if ch == quote:
            break
    return idx


def _mask_js_comments_and_strings(
    source: str,
    *,
    mask_strings: bool = False,
) -> str:
    """Blank out JS comments (and optionally strings) while preserving newlines."""
    out: list[str] = []
    idx = 0
    total = len(source)
    while idx < total:
        ch = source[idx]
        nxt = source[idx + 1] if idx + 1 < total else ""
        if ch == "/" and nxt == "/":
            idx = _consume_js_line_comment(source, idx + 2, out)
            out.extend([" ", " "])
        elif ch == "/" and nxt == "*":
            idx = _consume_js_block_comment(source, idx, out)
        elif ch in ("'", '"', "`"):
            idx = _consume_js_string(source, idx, out, mask_strings=mask_strings)
        else:
            out.append(ch)
            idx += 1
    return "".join(out)


def count_js_sloc(source: str) -> int:
    """Count non-blank, non-comment JS lines while preserving string contents."""
    no_comments = _mask_js_comments_and_strings(source, mask_strings=False)
    return sum(1 for line in no_comments.splitlines() if line.strip())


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


def _line_of_offset(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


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
    in_class = bool(getattr(node, "_in_class", False))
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
                    item._in_class = True  # type: ignore[attr-defined]
                    violations.extend(
                        _check_python_function(item, lines, rel_path, cfg)
                    )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            violations.extend(_check_python_function(node, lines, rel_path, cfg))
    return violations


def _extract_js_class_span(masked_code: str, open_brace_idx: int) -> int:
    depth = 0
    for idx in range(open_brace_idx, len(masked_code)):
        ch = masked_code[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return idx
    return len(masked_code) - 1


def _check_js_slop(source: str, rel_path: str) -> list[Violation]:
    violations: list[Violation] = []
    for slop_match in JS_SLOP_RE.finditer(source):
        violations.append(
            Violation(
                rule_id="CODE-ORG-JS-004",
                severity="ERROR",
                path=rel_path,
                line=_line_of_offset(source, slop_match.start()),
                message=(
                    "Unresolved slop comment in runtime JS/OWL code. "
                    "[AGENT-FIX] Implement a root-cause fix or track in tasks.json."
                ),
            )
        )
    for block_match in JS_BLOCK_SLOP_RE.finditer(source):
        violations.append(
            Violation(
                rule_id="CODE-ORG-JS-004",
                severity="ERROR",
                path=rel_path,
                line=_line_of_offset(source, block_match.start()),
                message=(
                    "Unresolved slop block comment in runtime JS/OWL code. "
                    "[AGENT-FIX] Remove TODO/FIXME/HACK/WORKAROUND comments."
                ),
            )
        )
    return violations


def _check_js_classes(
    source: str,
    no_comments: str,
    rel_path: str,
    max_cls_sloc: int,
) -> list[Violation]:
    violations: list[Violation] = []
    masked = _mask_js_comments_and_strings(source, mask_strings=True)
    owl_component_count = 0
    src_lines = no_comments.splitlines()

    for match in JS_CLASS_RE.finditer(masked):
        cls_name = match.group(1)
        base_name = (match.group(2) or "").split(".")[-1]
        start_line = _line_of_offset(source, match.start())
        end_idx = _extract_js_class_span(masked, match.end() - 1)
        end_line = _line_of_offset(source, end_idx)
        cls_sloc = sum(1 for ln in src_lines[start_line - 1 : end_line] if ln.strip())
        if cls_sloc > max_cls_sloc:
            violations.append(
                Violation(
                    rule_id="CODE-ORG-JS-001",
                    severity="ERROR",
                    path=rel_path,
                    line=start_line,
                    message=(
                        f"JS/OWL class {cls_name!r} has {cls_sloc} SLOC "
                        f"(max {max_cls_sloc}). [AGENT-FIX] Extract pure state "
                        "logic to `static/src/domain/` or split child components."
                    ),
                )
            )
        if base_name == "Component":
            owl_component_count += 1
            cls_slice = no_comments[match.start() : end_idx + 1]
            if not cls_name.startswith(("Abstract", "Base")) and not (
                JS_TEMPLATE_RE.search(cls_slice)
            ):
                violations.append(
                    Violation(
                        rule_id="CODE-ORG-JS-005",
                        severity="ERROR",
                        path=rel_path,
                        line=start_line,
                        message=(
                            f"OWL Component {cls_name!r} must define "
                            "`static template = ...`. [AGENT-FIX] Bind an explicit "
                            "QWeb template name."
                        ),
                    )
                )

    if owl_component_count > 1:
        violations.append(
            Violation(
                rule_id="CODE-ORG-JS-005",
                severity="ERROR",
                path=rel_path,
                line=1,
                message=(
                    f"File defines {owl_component_count} OWL Components (max 1). "
                    "[AGENT-FIX] Place one OWL Component per file."
                ),
            )
        )
    return violations


def _check_js_domain_dir(
    source: str,
    no_comments: str,
    rel_path: str,
) -> list[Violation]:
    violations: list[Violation] = []
    for bad in JS_DOMAIN_IMPORT_RE.finditer(no_comments):
        violations.append(
            Violation(
                rule_id="CODE-ORG-JS-002",
                severity="ERROR",
                path=rel_path,
                line=_line_of_offset(source, bad.start()),
                message=(
                    "Pure `static/src/domain/` forbids importing OWL/Odoo "
                    "or UI/service modules. [AGENT-FIX] Keep domain logic pure JS."
                ),
            )
        )
    for bad in JS_DOMAIN_FORBIDDEN_RE.finditer(no_comments):
        violations.append(
            Violation(
                rule_id="CODE-ORG-JS-002",
                severity="ERROR",
                path=rel_path,
                line=_line_of_offset(source, bad.start()),
                message=(
                    "Pure `static/src/domain/` forbids DOM, storage, network, "
                    "Date.now(), new Date(), or Math.random(). "
                    "[AGENT-FIX] Pass values as function arguments."
                ),
            )
        )
    return violations


def _check_js_ui_dir(
    source: str,
    no_comments: str,
    rel_path: str,
    fe_prof: dict[str, Any],
) -> list[Violation]:
    violations: list[Violation] = []
    for bad in JS_COMPONENT_IO_RE.finditer(no_comments):
        violations.append(
            Violation(
                rule_id="CODE-ORG-JS-003",
                severity="ERROR",
                path=rel_path,
                line=_line_of_offset(source, bad.start()),
                message=(
                    "OWL components/views forbid raw I/O or innerHTML/outerHTML "
                    "injection. [AGENT-FIX] Move calls to `static/src/services/`."
                ),
            )
        )
    if fe_prof.get("forbid_use_service_rpc", True):
        for bad_rpc in JS_USE_SERVICE_RPC_RE.finditer(no_comments):
            violations.append(
                Violation(
                    rule_id="CODE-ORG-JS-003",
                    severity="ERROR",
                    path=rel_path,
                    line=_line_of_offset(source, bad_rpc.start()),
                    message=(
                        "`useService('rpc')` was removed in Odoo 18/19; "
                        "use `import {rpc} from '@web/core/network/rpc'` "
                        "inside `static/src/services/` or `static/src/primitives/`."
                    ),
                )
            )
    return violations


def _check_js_boundaries(
    source: str,
    no_comments: str,
    paths: tuple[str, str],
    fe_prof: dict[str, Any],
) -> list[Violation]:
    rel_path, rel_in_addon = paths
    violations: list[Violation] = []
    for props_mut in JS_PROPS_MUTATION_RE.finditer(no_comments):
        violations.append(
            Violation(
                rule_id="CODE-ORG-JS-005",
                severity="ERROR",
                path=rel_path,
                line=_line_of_offset(source, props_mut.start()),
                message=(
                    "Direct `this.props` mutation breaks OWL reactivity. "
                    "[AGENT-FIX] Copy into `useState()` or invoke callback prop."
                ),
            )
        )
    if fe_prof.get("forbid_odoo_define", True):
        for bad_def in JS_ODOO_DEFINE_RE.finditer(no_comments):
            violations.append(
                Violation(
                    rule_id="CODE-ORG-JS-006",
                    severity="ERROR",
                    path=rel_path,
                    line=_line_of_offset(source, bad_def.start()),
                    message=(
                        "`odoo.define(...)` legacy AMD modules are forbidden; "
                        "use native ES module `import` / `export`."
                    ),
                )
            )
    if rel_in_addon.startswith("static/src/domain/"):
        violations.extend(_check_js_domain_dir(source, no_comments, rel_path))
    if rel_in_addon.startswith(("static/src/components/", "static/src/views/")):
        violations.extend(_check_js_ui_dir(source, no_comments, rel_path, fe_prof))
    return violations


def _check_js_test_file(
    source: str,
    rel_path: str,
    fe_prof: dict[str, Any],
) -> list[Violation]:
    if not fe_prof.get("forbid_qunit", True):
        return []
    no_comments = _mask_js_comments_and_strings(source, mask_strings=False)
    violations: list[Violation] = []
    for match in JS_QUNIT_RE.finditer(no_comments):
        violations.append(
            Violation(
                rule_id="CODE-ORG-JS-007",
                severity="ERROR",
                path=rel_path,
                line=_line_of_offset(source, match.start()),
                message=(
                    "Legacy `QUnit` tests are removed in Odoo 18/19; "
                    "use `@odoo/hoot` (`describe`, `test`, `expect`)."
                ),
            )
        )
    return violations


def _check_js_owl_file(
    source: str,
    paths: tuple[str, str],
    cfg: dict[str, Any],
    fe_prof: dict[str, Any] | None = None,
) -> list[Violation]:
    rel_path, rel_in_addon = paths
    if not rel_in_addon.startswith("static/src/"):
        return []
    no_comments = _mask_js_comments_and_strings(source, mask_strings=False)
    violations = _check_js_slop(source, rel_path)
    violations.extend(
        _check_js_classes(
            source,
            no_comments,
            rel_path,
            int(cfg.get("max_class_sloc", 300)),
        )
    )
    if cfg.get("enforce_owl_boundaries", True):
        violations.extend(
            _check_js_boundaries(source, no_comments, paths, fe_prof or {})
        )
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
    org_cfg = cfg.get("code_organization", {})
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
