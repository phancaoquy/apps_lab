"""JavaScript and OWL code organization checks."""

from __future__ import annotations

import re
from typing import Any

from harness.checks.check_types import Violation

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


def _line_of_offset(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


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
