"""Deterministic static AST technical facts extractor (AADR-08 R1/R2)."""

from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import DocsParseError, canonical_json, load_sibling, resolve_series

EXCLUDED_BASENAMES = {"README.rst"}
EXCLUDED_REL_PREFIXES = ("readme/", "__pycache__/")
EXCLUDED_REL_PATHS = {"static/description/index.html"}
AC_REF_RE = re.compile(r"\bAC[-_]?(\d{2,})\b")
SQL_COL_RE = re.compile(r"\(([^)]+)\)")


class _UnresolvedType:
    pass


_UNRESOLVED = _UnresolvedType()


@dataclass
class _ClassAccum:
    rel: str
    dynamic: list[dict[str, Any]]
    meta: dict[str, Any] = field(
        default_factory=lambda: {
            "name": None,
            "inherit": [],
            "inherits": {},
            "description": None,
            "order": None,
            "rec_name": None,
            "check_company_auto": False,
        }
    )
    fields_out: list[dict[str, Any]] = field(default_factory=list)
    constraints: list[dict[str, Any]] = field(default_factory=list)
    indexes: list[dict[str, Any]] = field(default_factory=list)
    methods: list[dict[str, Any]] = field(default_factory=list)


def _lit(node: ast.AST | None) -> Any:
    if node is None:
        return None
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError):
        return _UNRESOLVED


def _is_excluded_for_hash(rel: str) -> bool:
    if rel in EXCLUDED_REL_PATHS or Path(rel).name in EXCLUDED_BASENAMES:
        return True
    return rel.startswith(EXCLUDED_REL_PREFIXES) or "/__pycache__/" in rel or rel.endswith(".pyc")


def _manifest_canonical_bytes(raw_text: str) -> bytes:
    try:
        obj = ast.literal_eval(raw_text)
    except (SyntaxError, ValueError, TypeError) as exc:
        raise DocsParseError(f"DOCS-009: Invalid __manifest__.py: {exc}") from exc
    if not isinstance(obj, dict):
        raise DocsParseError("DOCS-009: __manifest__.py must evaluate to a dict")
    cleaned = {k: v for k, v in obj.items() if k != "version"}
    return json.dumps(cleaned, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def compute_source_sha256(addon_dir: Path) -> str:
    """Compute canonical SHA-256 across addon source files (excluding docs & manifest version)."""
    hasher = hashlib.sha256()
    files = sorted((p for p in addon_dir.rglob("*") if p.is_file()), key=lambda p: p.relative_to(addon_dir).as_posix())
    for path in files:
        rel = path.relative_to(addon_dir).as_posix()
        if _is_excluded_for_hash(rel):
            continue
        raw = path.read_bytes()
        canon = _manifest_canonical_bytes(raw.decode("utf-8").replace("\r\n", "\n")) if rel == "__manifest__.py" else raw.replace(b"\r\n", b"\n")
        hasher.update(rel.encode("utf-8") + b"\x00" + canon + b"\x00")
    return "sha256:" + hasher.hexdigest()


def _parse_manifest(addon_dir: Path, series: str) -> dict[str, Any]:
    mpath = addon_dir / "__manifest__.py"
    if not mpath.is_file():
        raise DocsParseError(f"DOCS-009: Missing __manifest__.py in {addon_dir}")
    try:
        raw = ast.literal_eval(mpath.read_text(encoding="utf-8"))
    except (SyntaxError, ValueError, TypeError) as exc:
        raise DocsParseError(f"DOCS-009: Invalid __manifest__.py: {exc}") from exc
    if not isinstance(raw, dict):
        raise DocsParseError("DOCS-009: __manifest__.py must be a dict")
    ext = raw.get("external_dependencies") or {}
    assets = {str(k): sorted(str(x) for x in (v or [])) for k, v in sorted((raw.get("assets") or {}).items())}
    return {
        "version": str(raw.get("version") or f"{series}.1.0.0"),
        "license": str(raw["license"]) if raw.get("license") is not None else None,
        "depends": sorted(str(x) for x in (raw.get("depends") or [])),
        "external_dependencies": {
            "python": sorted(str(x) for x in (ext.get("python") or [])),
            "bin": sorted(str(x) for x in (ext.get("bin") or [])),
        },
        "data": [str(x) for x in (raw.get("data") or [])],
        "demo": [str(x) for x in (raw.get("demo") or [])],
        "assets": assets,
    }


def _base_model_kind(class_node: ast.ClassDef) -> str | None:
    for base in class_node.bases:
        txt = ast.unparse(base)
        if txt.endswith("TransientModel"):
            return "transient"
        if txt.endswith("AbstractModel"):
            return "abstract"
        if txt.endswith(".Model") or txt == "Model":
            return "model"
    return None


def _kw_bool(kw: dict[str, ast.AST], key: str, default: bool = False) -> bool:
    if key not in kw:
        return default
    val = _lit(kw[key])
    return bool(val) if val is not _UNRESOLVED else default


def _kw_str(kw: dict[str, ast.AST], key: str) -> str | None:
    if key not in kw:
        return None
    val = _lit(kw[key])
    return str(val) if isinstance(val, str) else None


def _sql_cols(expr: str) -> list[str]:
    match = SQL_COL_RE.search(expr)
    return sorted(col.strip() for col in match.group(1).split(",") if col.strip()) if match else []


def _parse_field_call(name: str, call: ast.Call, acc: _ClassAccum) -> dict[str, Any] | None:
    func = call.func
    if not (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "fields"):
        return None
    ftype = func.attr.lower()
    is_dyn = any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords)
    if is_dyn:
        acc.dynamic.append({"file": acc.rel, "line": call.lineno, "reason": f"dynamic kwargs on fields.{func.attr}"})
    kw = {k.arg: k.value for k in call.keywords if k.arg is not None}
    comodel = _kw_str(kw, "comodel_name")
    if comodel is None and call.args and ftype in {"many2one", "one2many", "many2many"}:
        lit0 = _lit(call.args[0])
        if isinstance(lit0, str):
            comodel = lit0
    return {
        "name": name,
        "type": ftype,
        "comodel": comodel,
        "required": _kw_bool(kw, "required", False),
        "readonly": _kw_bool(kw, "readonly", False),
        "store": _kw_bool(kw, "store", _kw_str(kw, "compute") is None and _kw_str(kw, "related") is None),
        "index": bool(kw.get("index") is not None and _lit(kw["index"]) not in (False, None, _UNRESOLVED)),
        "translate": _kw_bool(kw, "translate", False),
        "compute": _kw_str(kw, "compute"),
        "related": _kw_str(kw, "related"),
        "inverse": _kw_str(kw, "inverse"),
        "company_dependent": _kw_bool(kw, "company_dependent", False),
        "tracking": bool(kw.get("tracking") is not None and _lit(kw["tracking"]) not in (False, None, 0, _UNRESOLVED)),
        "groups": _kw_str(kw, "groups"),
        "has_default": "default" in kw,
        "dynamic": is_dyn,
    }


def _parse_method(fn: ast.FunctionDef, acc: _ClassAccum) -> dict[str, Any]:
    decs = [ast.unparse(d) for d in fn.decorator_list]
    kind = "public"
    if any("api.depends" in d for d in decs):
        kind = "compute"
    elif any("api.onchange" in d for d in decs):
        kind = "onchange"
    elif any("api.constrains" in d for d in decs):
        kind = "constrains"
        c_fields = [str(_lit(a)) for d in fn.decorator_list if isinstance(d, ast.Call) and "constrains" in ast.unparse(d.func) for a in d.args if isinstance(_lit(a), str)]
        acc.constraints.append({"name": fn.name, "kind": "python", "fields": sorted(set(c_fields))})
    elif fn.name.startswith("_cron_"):
        kind = "cron"
    elif fn.name.startswith("action_"):
        kind = "action"
    calls_super = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "super" for n in ast.walk(fn))
    if kind == "public" and calls_super:
        kind = "override"
    return {"name": fn.name, "kind": kind, "calls_super": calls_super}


def _assign_inherit(stmt: ast.Assign, val: Any, acc: _ClassAccum) -> None:
    if val is _UNRESOLVED:
        acc.dynamic.append({"file": acc.rel, "line": stmt.lineno, "reason": "non-literal _inherit"})
    elif isinstance(val, str):
        acc.meta["inherit"] = [val]
    elif isinstance(val, (list, tuple)):
        acc.meta["inherit"] = [str(x) for x in val]


def _handle_meta_assign(tname: str, stmt: ast.Assign, val: Any, acc: _ClassAccum) -> bool:
    if tname == "_name" and isinstance(val, str):
        acc.meta["name"] = val
    elif tname == "_inherit":
        _assign_inherit(stmt, val, acc)
    elif tname == "_inherits" and isinstance(val, dict):
        acc.meta["inherits"] = {str(k): str(v) for k, v in sorted(val.items())}
    elif tname in {"_description", "_order", "_rec_name"} and isinstance(val, str):
        acc.meta[tname.lstrip("_")] = val
    elif tname == "_check_company_auto" and isinstance(val, bool):
        acc.meta["check_company_auto"] = val
    elif tname == "_sql_constraints" and isinstance(val, (list, tuple)):
        acc.constraints.extend(
            {"name": str(row[0]), "kind": "sql", "fields": _sql_cols(str(row[1]))}
            for row in val if isinstance(row, (list, tuple)) and len(row) >= 2
        )
    else:
        return False
    return True


def _collect_class(node: ast.ClassDef, acc: _ClassAccum) -> None:
    for stmt in node.body:
        if isinstance(stmt, ast.FunctionDef):
            acc.methods.append(_parse_method(stmt, acc))
            continue
        if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name):
            continue
        tname = stmt.targets[0].id
        if _handle_meta_assign(tname, stmt, _lit(stmt.value), acc) or not isinstance(stmt.value, ast.Call):
            continue
        callee = ast.unparse(stmt.value.func)
        if callee.endswith("models.Constraint") or callee == "Constraint":
            sql_arg = str(_lit(stmt.value.args[0])) if stmt.value.args and isinstance(_lit(stmt.value.args[0]), str) else ""
            acc.constraints.append({"name": tname, "kind": "sql", "fields": _sql_cols(sql_arg)})
        elif callee.endswith("models.Index") or callee == "Index":
            idx_arg = str(_lit(stmt.value.args[0])) if stmt.value.args and isinstance(_lit(stmt.value.args[0]), str) else ""
            acc.indexes.append({"name": tname, "fields": _sql_cols(idx_arg), "unique": "unique" in idx_arg.lower()})
        else:
            fld = _parse_field_call(tname, stmt.value, acc)
            if fld is not None:
                acc.fields_out.append(fld)


def _extract_routes(cls: ast.ClassDef, rel: str) -> list[dict[str, Any]]:
    routes: list[dict[str, Any]] = []
    for stmt in cls.body:
        if not isinstance(stmt, ast.FunctionDef):
            continue
        for dec in stmt.decorator_list:
            if not isinstance(dec, ast.Call) or not ast.unparse(dec.func).endswith("route"):
                continue
            kw = {k.arg: k.value for k in dec.keywords if k.arg is not None}
            raw_p = _lit(dec.args[0]) if dec.args else _lit(kw.get("route"))
            paths = [raw_p] if isinstance(raw_p, str) else list(raw_p) if isinstance(raw_p, list) else []
            rtype = _kw_str(kw, "type") or "http"
            auth = _kw_str(kw, "auth") or "user"
            mlit = _lit(kw["methods"]) if "methods" in kw else ["GET"]
            methods = sorted(str(m) for m in mlit) if isinstance(mlit, list) else ["GET"]
            for p in paths:
                routes.append({"path": str(p), "type": rtype if rtype in {"http", "jsonrpc"} else "http", "auth": auth if auth in {"user", "public", "none"} else "user", "methods": methods, "csrf": _kw_bool(kw, "csrf", True), "file": rel, "line": stmt.lineno})
    return routes


def _extract_py_file(rel: str, text: str, buckets: dict[str, Any]) -> None:
    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError as exc:
        raise DocsParseError(f"DOCS-009: Python syntax error in {rel}:{exc.lineno}: {exc.msg}") from exc
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "setattr":
            buckets["dynamic"].append({"file": rel, "line": node.lineno, "reason": "field defined via setattr"})
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        kind = _base_model_kind(node)
        if kind is not None:
            acc = _ClassAccum(rel=rel, dynamic=buckets["dynamic"])
            _collect_class(node, acc)
            mname = acc.meta["name"] or (acc.meta["inherit"][0] if acc.meta["inherit"] else f"_anon.{node.name}")
            buckets["models"].append({
                "name": mname, "class": node.name, "file": rel, "line": node.lineno, "kind": kind,
                "inherit": sorted(acc.meta["inherit"]), "inherits": acc.meta["inherits"],
                "description": acc.meta["description"], "order": acc.meta["order"],
                "rec_name": acc.meta["rec_name"], "check_company_auto": acc.meta["check_company_auto"],
                "fields": sorted(acc.fields_out, key=lambda f: f["name"]),
                "constraints": sorted(acc.constraints, key=lambda c: c["name"]),
                "indexes": sorted(acc.indexes, key=lambda i: i["name"]),
                "methods": sorted(acc.methods, key=lambda m: m["name"]),
            })
        if any(ast.unparse(b).endswith("Controller") for b in node.bases):
            buckets["routes"].extend(_extract_routes(node, rel))


def _extract_tests_py(rel: str, text: str) -> list[dict[str, Any]]:
    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError as exc:
        raise DocsParseError(f"DOCS-009: Python syntax error in {rel}:{exc.lineno}: {exc.msg}") from exc
    lines = text.splitlines()
    return [
        {
            "file": rel,
            "class": node.name,
            "method": stmt.name,
            "ac_refs": sorted({f"AC-{m}" for m in AC_REF_RE.findall("\n".join(lines[stmt.lineno - 1 : getattr(stmt, "end_lineno", stmt.lineno)]))}),
        }
        for node in tree.body if isinstance(node, ast.ClassDef)
        for stmt in node.body if isinstance(stmt, ast.FunctionDef) and stmt.name.startswith("test_")
    ]


def _consume_file(path: Path, rel: str, unit: str, buckets: dict[str, Any]) -> None:
    fxml = load_sibling("facts_xml")
    if rel.endswith(".py"):
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        if rel.startswith("tests/") and path.name.startswith("test_"):
            buckets["tests"].extend(_extract_tests_py(rel, text))
        else:
            _extract_py_file(rel, text, buckets)
    elif rel.endswith(".xml") and not rel.startswith("readme/"):
        fxml.extract_xml_file(rel, path.read_text(encoding="utf-8"), unit, buckets)
    elif rel.endswith(".csv") and "ir.model.access.csv" in rel:
        buckets["security"]["acl"].extend(fxml.extract_acl_csv(rel, path.read_text(encoding="utf-8")))
    else:
        fxml.extract_owl_and_i18n(path, rel, buckets)


def _sort_buckets(buckets: dict[str, Any]) -> None:
    buckets["models"].sort(key=lambda m: (m["name"], m["file"], m["line"]))
    buckets["security"]["groups"].sort(key=lambda g: g["xml_id"])
    buckets["security"]["acl"].sort(key=lambda a: a["id"])
    buckets["security"]["rules"].sort(key=lambda r: r["xml_id"])
    for key in ("views", "actions", "menus", "reports"):
        buckets["ui"][key].sort(key=lambda item: item["xml_id"])
    buckets["ui"]["owl_registries"].sort(key=lambda o: (o["category"], o["name"], o["file"], o["line"]))
    for key in ("crons", "server_actions"):
        buckets["automation"][key].sort(key=lambda item: item["xml_id"])
    buckets["routes"].sort(key=lambda r: (r["path"], r["file"], r["line"]))
    buckets["data_records"].sort(key=lambda d: d["xml_id"])
    buckets["tests"].sort(key=lambda t: (t["file"], t["class"] or "", t["method"]))
    buckets["i18n"] = sorted(set(buckets["i18n"]))
    buckets["dynamic"].sort(key=lambda d: (d["file"], d["line"], d["reason"]))


def extract_facts(
    addon_dir: Path,
    *,
    target_unit: str | None = None,
    series: str | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Deterministically extract canonical technical facts for an Odoo addon."""
    unit = target_unit or addon_dir.name
    ser = series or resolve_series(repo_root)
    manifest = _parse_manifest(addon_dir, ser)
    buckets: dict[str, Any] = {
        "models": [],
        "security": {"groups": [], "acl": [], "rules": []},
        "ui": {"views": [], "actions": [], "menus": [], "reports": [], "owl_registries": []},
        "automation": {"crons": [], "server_actions": []},
        "routes": [],
        "data_records": [],
        "tests": [],
        "i18n": [],
        "dynamic": [],
    }
    for path in sorted((p for p in addon_dir.rglob("*") if p.is_file()), key=lambda p: p.relative_to(addon_dir).as_posix()):
        rel = path.relative_to(addon_dir).as_posix()
        if rel.startswith("__pycache__/") or rel == "__manifest__.py":
            continue
        _consume_file(path, rel, unit, buckets)
    _sort_buckets(buckets)
    return {"schema_version": 1, "target_unit": unit, "series": ser, "manifest": manifest, "source_sha256": compute_source_sha256(addon_dir), **buckets}


def facts_to_json(facts: dict[str, Any]) -> str:
    """Serialize facts dict into byte-identical canonical JSON."""
    return canonical_json(facts)
