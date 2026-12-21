"""DEP-007 (Runtime Coupling Closure) & DEP-008 (End-of-Task Zero Redundant Depends)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from harness.core.decisions_store import read_decisions

from . import load_docs_sibling

ENV_LITERAL_RE = re.compile(r"""env\[['"]([a-z0-9_.]+)['"]\]""")
ENV_REF_RE = re.compile(r"""(?:env\.ref|has_group)\(\s*['"]([a-z0-9_]+)\.[^'"]+['"]""")
ADDONS_IMP_RE = re.compile(r"""odoo\.addons\.([a-z0-9_]+)""")
XML_ID_ATTR_RE = re.compile(r"""(?:ref|inherit_id|parent|action)=["']([a-z0-9_]+)\.[^"']+["']""")
JS_IMP_RE = re.compile(r"""from\s+["']@([a-z0-9_]+)/""")


def _inherit_literals(value: Any) -> set[str]:
    import ast

    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return {value.value}
    if isinstance(value, (ast.List, ast.Tuple)):
        return {e.value for e in value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    return set()


def _class_owned_model(node: Any) -> str | None:
    import ast

    name_val: str | None = None
    inherits: set[str] = set()
    for stmt in node.body:
        if not isinstance(stmt, ast.Assign):
            continue
        for tgt in stmt.targets:
            if not isinstance(tgt, ast.Name):
                continue
            if tgt.id == "_name" and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                name_val = stmt.value.value
            elif tgt.id == "_inherit":
                inherits.update(_inherit_literals(stmt.value))
    return name_val if name_val and name_val not in inherits else None


def _extract_owned_models_ast(py_file: Path) -> set[str]:
    import ast

    try:
        tree = ast.parse(py_file.read_text(encoding="utf-8", errors="replace"), filename=str(py_file))
    except SyntaxError:
        return set()
    return {
        model
        for node in tree.body
        if isinstance(node, ast.ClassDef) and (model := _class_owned_model(node))
    }


def _scan_base_model_owners(repo_root: Path, owners: dict[str, set[str]]) -> None:
    for ed in ("community", "enterprise"):
        for sub in ("odoo/addons", "addons"):
            base_addons = repo_root / "01_base" / ed / sub
            if not base_addons.is_dir():
                continue
            for adir in base_addons.iterdir():
                mpath = adir / "models"
                if not mpath.is_dir():
                    continue
                for py in mpath.glob("*.py"):
                    for owned_model in _extract_owned_models_ast(py):
                        owners.setdefault(owned_model, set()).add(adir.name)


def _collect_model_owners(repo_root: Path, addons: dict[str, tuple[str, Path, dict[str, Any]]]) -> dict[str, set[str]]:
    from harness.checks.odoo19_index import load_upstream_core_index

    facts_mod = load_docs_sibling("facts")
    owners: dict[str, set[str]] = {}
    for mod_name, meta in load_upstream_core_index(repo_root).items():
        for model_name in meta.get("models", []):
            owners.setdefault(str(model_name), set()).add(mod_name)
    for unit, (_, adir, _) in addons.items():
        facts = facts_mod.extract_facts(adir, target_unit=unit, repo_root=repo_root)
        for mod in facts["models"]:
            if mod["name"] and mod["name"] not in mod["inherit"]:
                owners.setdefault(mod["name"], set()).add(unit)
    _scan_base_model_owners(repo_root, owners)
    return owners


def _active_side_effect_waivers(repo_root: Path, unit: str) -> set[str]:
    try:
        rows = read_decisions(repo_root, unit)
    except (FileNotFoundError, ValueError):
        return set()
    return {str(r["scope_target"]) for r in rows if r.get("waiver_kind") == "side-effect-dep" and r.get("scope_target")}


def _scan_model_refs(addon_dir: Path, unit: str, owners: dict[str, set[str]]) -> tuple[set[str], dict[str, list[str]]]:
    referenced_models: set[str] = set()
    footprints: dict[str, list[str]] = {}
    facts_mod = load_docs_sibling("facts")
    facts = facts_mod.extract_facts(addon_dir, target_unit=unit)
    for mod in facts["models"]:
        for inh in mod["inherit"]:
            referenced_models.add(inh)
            for own in owners.get(inh, ()):
                if own != unit:
                    footprints.setdefault(own, []).append(f"_inherit:{inh}")
        for fld in mod["fields"]:
            if fld["comodel"]:
                referenced_models.add(fld["comodel"])
                for own in owners.get(fld["comodel"], ()):
                    if own != unit:
                        footprints.setdefault(own, []).append(f"comodel:{fld['comodel']}")
    return referenced_models, footprints


def _scan_py_text(txt: str, unit: str, owners: dict[str, set[str]], out: tuple[set[str], dict[str, list[str]]]) -> None:
    ref_models, footprints = out
    for mname in ENV_LITERAL_RE.findall(txt):
        ref_models.add(mname)
        for own in owners.get(mname, ()):
            if own != unit:
                footprints.setdefault(own, []).append(f"env:{mname}")
    for mod_ref in [*ENV_REF_RE.findall(txt), *ADDONS_IMP_RE.findall(txt)]:
        if mod_ref != unit:
            footprints.setdefault(mod_ref, []).append(f"py_ref:{mod_ref}")


def _scan_unit_refs(addon_dir: Path, unit: str, owners: dict[str, set[str]]) -> tuple[set[str], dict[str, list[str]], list[str]]:
    referenced_models, footprints = _scan_model_refs(addon_dir, unit, owners)
    for p in sorted(addon_dir.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts:
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        if p.suffix == ".py":
            _scan_py_text(txt, unit, owners, (referenced_models, footprints))
        elif p.suffix in {".xml", ".js"}:
            pat = XML_ID_ATTR_RE if p.suffix == ".xml" else JS_IMP_RE
            kind = "xml_ref" if p.suffix == ".xml" else "js_ref"
            for mod_ref in pat.findall(txt):
                if mod_ref != unit:
                    footprints.setdefault(mod_ref, []).append(f"{kind}:{mod_ref}")
    return referenced_models, {k: sorted(set(v)) for k, v in footprints.items()}, []


def _find_redundant_deps(repo_root: Path, target_unit: str, deps: list[str], ctx: dict[str, Any]) -> list[str]:
    footprints: dict[str, list[str]] = ctx["footprints"]
    redundant: list[str] = []
    seen_d: set[str] = set()
    for dep in deps:
        if dep in seen_d:
            redundant.append(f"duplicate:{dep}")
        seen_d.add(dep)
    if "base" in deps and len(deps) > 1:
        redundant.append("base_shortcut")
    if ctx["end_of_task"] and deps != ["base"]:
        waived = _active_side_effect_waivers(repo_root, target_unit)
        for dep in deps:
            if dep != "base" and dep not in waived and not footprints.get(dep):
                redundant.append(dep)
    return sorted(set(redundant))


def analyze_coupling_and_footprint(
    repo_root: Path,
    target_unit: str,
    addons: dict[str, tuple[str, Path, dict[str, Any]]],
    opts: dict[str, Any],
) -> dict[str, Any]:
    """Run DEP-007 (hidden coupling) and DEP-008 (duplicate/'base'/end-of-task redundant)."""
    _, addon_dir, man = addons[target_unit]
    unit_rel = addon_dir.resolve().relative_to(repo_root.resolve()).as_posix()
    deps = [str(d) for d in man.get("depends", [])]
    owners = _collect_model_owners(repo_root, addons)
    allowed_set = {target_unit, *opts["transitive_deps"], "base"}
    ref_models, footprints, _ = _scan_unit_refs(addon_dir, target_unit, owners)

    hidden: list[str] = [mod for mod in sorted(ref_models) if not owners.get(mod, set()).intersection(allowed_set)]
    hidden.extend(f"addon:{ref_addon}" for ref_addon in sorted(footprints) if ref_addon not in allowed_set and ref_addon != "web")
    hidden = sorted(set(hidden))
    redundant = _find_redundant_deps(repo_root, target_unit, deps, {"footprints": footprints, "end_of_task": bool(opts.get("end_of_task"))})

    viols = [
        {"rule_id": "DEP-007", "severity": "ERROR", "path": unit_rel, "message": f"Hidden coupling outside transitive depends: {h}"}
        for h in hidden
    ] + [
        {"rule_id": "DEP-008", "severity": "ERROR", "path": f"{unit_rel}/__manifest__.py", "message": f"Redundant/duplicate dependency: {r}"}
        for r in redundant
    ]
    return {
        "violations": viols,
        "hidden_coupling_violations": hidden,
        "redundant_dependencies": redundant,
        "footprints": {d: footprints.get(d, []) for d in sorted(set(deps)) if footprints.get(d)},
    }
