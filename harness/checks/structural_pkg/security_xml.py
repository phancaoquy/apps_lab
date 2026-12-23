"""Security ACL, XML/OWL/QWeb view rules, multi-company ir.rule, and migration checks."""

from __future__ import annotations

import ast
import csv
import re
from pathlib import Path

from lxml import etree

from harness.checks.check_types import Violation, _rel_posix
from harness.checks.structural_pkg.constants import (
    DEFAULT_MANIFEST_VERSION_RE,
    EVAL_REF_RE,
    MIGRATION_FILE_RE,
    QUALIFIED_XML_ID_RE,
)
from harness.checks.structural_pkg.python_ast import _validate_cross_module_ref


def _check_security_acl(
    addon_dir: Path,
    base: Path,
    manifest: dict[str, object] | None,
    acl_models: list[tuple[str, str, int]],
    *,
    combined_index: dict[str, dict[str, list[str]]] | None = None,
    trans_deps: set[str] | None = None,
) -> list[Violation]:
    """Verify every new concrete/transient model has valid ACL rows with groups."""
    violations: list[Violation] = []
    acl_path = addon_dir / "security" / "ir.model.access.csv"
    acl_rel = _rel_posix(acl_path, base)

    if acl_models and manifest is not None:
        data_files = manifest.get("data") or []
        if isinstance(data_files, list) and "security/ir.model.access.csv" not in data_files:
            violations.append(
                Violation(
                    rule_id="ODOO19-SEC-001",
                    severity="ERROR",
                    path=_rel_posix(addon_dir / "__manifest__.py", base),
                    line=1,
                    message=(
                        "Module defines concrete/transient models so 'security/ir.model.access.csv' "
                        "must be listed in manifest 'data'."
                    ),
                )
            )

    if not acl_path.is_file():
        for model_name, model_path, lineno in acl_models:
            violations.append(
                Violation(
                    rule_id="ODOO19-SEC-001",
                    severity="ERROR",
                    path=model_path,
                    line=lineno,
                    message=f"Model {model_name!r} has no security/ir.model.access.csv file.",
                )
            )
        return violations

    declared_models: set[str] = set()
    with acl_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "model_id:id" not in reader.fieldnames:
            violations.append(
                Violation(
                    rule_id="ODOO19-SEC-001",
                    severity="ERROR",
                    path=acl_rel,
                    line=1,
                    message="security/ir.model.access.csv must include 'model_id:id' header.",
                )
            )
            return violations

        for row_num, row in enumerate(reader, start=2):
            model_id = (row.get("model_id:id") or "").strip()
            group_id = (row.get("group_id:id") or "").strip()
            if model_id:
                declared_models.add(model_id)
                violations.extend(
                    _validate_cross_module_ref(
                        model_id,
                        addon_name=addon_dir.name,
                        rel_path=acl_rel,
                        lineno=row_num,
                        combined_index=combined_index,
                        trans_deps=trans_deps,
                    )
                )
            if group_id:
                violations.extend(
                    _validate_cross_module_ref(
                        group_id,
                        addon_name=addon_dir.name,
                        rel_path=acl_rel,
                        lineno=row_num,
                        combined_index=combined_index,
                        trans_deps=trans_deps,
                    )
                )
            grants_perm = any(
                (row.get(col) or "").strip() == "1"
                for col in ("perm_read", "perm_write", "perm_create", "perm_unlink")
            )
            if grants_perm and not group_id:
                violations.append(
                    Violation(
                        rule_id="ODOO19-SEC-005",
                        severity="ERROR",
                        path=acl_rel,
                        line=row_num,
                        message=(
                            "Access rule granting permissions must specify a non-empty 'group_id:id' "
                            "(groupless ACLs are forbidden in this Odoo version)."
                        ),
                    )
                )

    for model_name, model_path, lineno in acl_models:
        expected_xml_id = f"model_{model_name.replace('.', '_')}"
        if expected_xml_id not in declared_models and not any(
            m.endswith(f".{expected_xml_id}") for m in declared_models
        ):
            violations.append(
                Violation(
                    rule_id="ODOO19-SEC-001",
                    severity="ERROR",
                    path=model_path,
                    line=lineno,
                    message=(
                        f"Model {model_name!r} is missing an ACL row for "
                        f"{expected_xml_id!r} in security/ir.model.access.csv."
                    ),
                )
            )
    return violations


def _check_xml_element_rules(
    elem: etree._Element,
    *,
    rel_path: str,
    xml_prof: dict[str, object],
    is_static_owl: bool,
    is_static_or_test: bool,
) -> list[Violation]:
    """Validate Odoo version XML, view, QWeb, and OWL template rules on a single element."""
    violations: list[Violation] = []
    lineno = elem.sourceline or 1
    if elem.tag == "tree" and xml_prof.get("forbid_tree_tag", True):
        violations.append(
            Violation(
                rule_id="ODOO19-XML-002",
                severity="ERROR",
                path=rel_path,
                line=lineno,
                message="'<tree>' view tag was removed in Odoo 18+; use '<list>'.",
            )
        )
    if xml_prof.get("forbid_attrs_states", True) and (
        "attrs" in elem.attrib or "states" in elem.attrib
    ):
        bad_attr = "attrs" if "attrs" in elem.attrib else "states"
        violations.append(
            Violation(
                rule_id="ODOO19-XML-003",
                severity="ERROR",
                path=rel_path,
                line=lineno,
                message=(
                    f"Deprecated '{bad_attr}=' attribute is removed in Odoo 17+; "
                    "use direct Python expressions on invisible/readonly/required."
                ),
            )
        )
    if "t-raw" in elem.attrib and xml_prof.get("forbid_t_raw", True):
        violations.append(
            Violation(
                rule_id="ODOO19-XML-004",
                severity="ERROR",
                path=rel_path,
                line=lineno,
                message="'t-raw' is removed/unsafe (XSS); use 't-out'.",
            )
        )
    if "t-esc" in elem.attrib and xml_prof.get("forbid_t_esc", True):
        violations.append(
            Violation(
                rule_id="ODOO19-XML-011",
                severity="ERROR",
                path=rel_path,
                line=lineno,
                message="'t-esc' is deprecated; use 't-out'.",
            )
        )
    if (
        is_static_owl
        and xml_prof.get("require_t_key_in_owl_foreach", True)
        and "t-foreach" in elem.attrib
        and "t-key" not in elem.attrib
    ):
        violations.append(
            Violation(
                rule_id="ODOO19-OWL-001",
                severity="ERROR",
                path=rel_path,
                line=lineno,
                message="OWL 't-foreach' element must declare a unique 't-key' attribute.",
            )
        )
    if not is_static_or_test and elem.tag == "field":
        fname = elem.attrib.get("name")
        if fname == "view_mode" and xml_prof.get("forbid_tree_in_view_mode", True):
            modes = [tok.strip() for tok in (elem.text or "").split(",") if tok.strip()]
            if "tree" in modes:
                violations.append(
                    Violation(
                        rule_id="ODOO19-XML-008",
                        severity="ERROR",
                        path=rel_path,
                        line=lineno,
                        message=(
                            "'tree' inside <field name='view_mode'> was removed in "
                            "Odoo 18+; use 'list'."
                        ),
                    )
                )
        elif fname == "groups_id" and xml_prof.get("forbid_xml_groups_id", True):
            violations.append(
                Violation(
                    rule_id="ODOO19-XML-010",
                    severity="ERROR",
                    path=rel_path,
                    line=lineno,
                    message="XML field 'groups_id' was renamed to 'group_ids' in Odoo 19+.",
                )
            )
        elif fname == "numbercall" and xml_prof.get("forbid_cron_numbercall", True):
            parent = elem.getparent()
            if (
                parent is not None
                and parent.tag == "record"
                and parent.attrib.get("model") == "ir.cron"
            ):
                violations.append(
                    Violation(
                        rule_id="ODOO19-XML-009",
                        severity="ERROR",
                        path=rel_path,
                        line=lineno,
                        message="'numbercall' field on ir.cron was removed in Odoo 18+.",
                    )
                )
    return violations


def _check_xml_file(
    xml_file: Path,
    *,
    addon_dir: Path,
    base: Path,
    combined_index: dict[str, dict[str, list[str]]] | None = None,
    trans_deps: set[str] | None = None,
    edition: str = "community",
    enterprise_only: set[str] | None = None,
    profile: dict[str, object] | None = None,
) -> tuple[list[Violation], set[str]]:
    """Validate XML well-formedness, versioned XML rules, cross-module refs, and ir.rule MC."""
    violations: list[Violation] = []
    mc_rule_models: set[str] = set()
    rel_path = _rel_posix(xml_file, base)
    rel_parts = xml_file.relative_to(addon_dir).parts
    is_static_or_test = "static" in rel_parts or "tests" in rel_parts
    is_static_owl = "static" in rel_parts and "src" in rel_parts and "tests" not in rel_parts
    xml_prof = dict((profile or {}).get("xml") or {})

    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        tree = etree.parse(str(xml_file), parser=parser)
    except etree.XMLSyntaxError as exc:
        violations.append(
            Violation(
                rule_id="ODOO19-XML-001",
                severity="ERROR",
                path=rel_path,
                line=exc.lineno or 1,
                message=f"XML syntax error: {exc}",
            )
        )
        return violations, mc_rule_models

    root = tree.getroot()
    if root.tag == "openerp" and xml_prof.get("forbid_openerp_tag", True):
        violations.append(
            Violation(
                rule_id="ODOO19-XML-005",
                severity="ERROR",
                path=rel_path,
                line=root.sourceline or 1,
                message="Deprecated '<openerp>' root tag; use '<odoo>'.",
            )
        )

    for elem in root.iter():
        if not isinstance(elem.tag, str):
            continue
        lineno = elem.sourceline or 1
        violations.extend(
            _check_xml_element_rules(
                elem,
                rel_path=rel_path,
                xml_prof=xml_prof,
                is_static_owl=is_static_owl,
                is_static_or_test=is_static_or_test,
            )
        )

        if not is_static_or_test:
            for attr_name in ("ref", "parent", "action"):
                val = (elem.attrib.get(attr_name) or "").strip()
                if val and QUALIFIED_XML_ID_RE.match(val):
                    violations.extend(
                        _validate_cross_module_ref(
                            val,
                            addon_name=addon_dir.name,
                            rel_path=rel_path,
                            lineno=lineno,
                            combined_index=combined_index,
                            trans_deps=trans_deps,
                            edition=edition,
                            enterprise_only=enterprise_only,
                        )
                    )
            if elem.tag == "record":
                rec_id = (elem.attrib.get("id") or "").strip()
                if rec_id and QUALIFIED_XML_ID_RE.match(rec_id):
                    violations.extend(
                        _validate_cross_module_ref(
                            rec_id,
                            addon_name=addon_dir.name,
                            rel_path=rel_path,
                            lineno=lineno,
                            combined_index=combined_index,
                            trans_deps=trans_deps,
                            edition=edition,
                            enterprise_only=enterprise_only,
                        )
                    )
                if elem.attrib.get("model") == "ir.rule":
                    mc_model = _extract_mc_rule_model(elem)
                    if mc_model:
                        mc_rule_models.add(mc_model)
            groups_attr = (elem.attrib.get("groups") or "").strip()
            if groups_attr:
                for token in groups_attr.split(","):
                    cleaned = token.strip().lstrip("!")
                    if QUALIFIED_XML_ID_RE.match(cleaned):
                        violations.extend(
                            _validate_cross_module_ref(
                                cleaned,
                                addon_name=addon_dir.name,
                                rel_path=rel_path,
                                lineno=lineno,
                                combined_index=combined_index,
                                trans_deps=trans_deps,
                                edition=edition,
                                enterprise_only=enterprise_only,
                            )
                        )
            eval_attr = elem.attrib.get("eval") or ""
            if eval_attr:
                for match in EVAL_REF_RE.finditer(eval_attr):
                    violations.extend(
                        _validate_cross_module_ref(
                            match.group(1),
                            addon_name=addon_dir.name,
                            rel_path=rel_path,
                            lineno=lineno,
                            combined_index=combined_index,
                            trans_deps=trans_deps,
                            edition=edition,
                            enterprise_only=enterprise_only,
                        )
                    )

    return violations, mc_rule_models


def _extract_mc_rule_model(record_elem: etree._Element) -> str | None:
    """Return local model XML ID (e.g. 'model_foo_bar') if an ir.rule <record> filters on company_ids."""
    model_ref: str | None = None
    has_company_ids = False
    for field_elem in record_elem.findall("field"):
        fname = field_elem.attrib.get("name")
        if fname == "model_id":
            model_ref = (field_elem.attrib.get("ref") or "").strip()
        elif fname == "domain_force":
            domain_txt = (field_elem.text or "") + " " + (field_elem.attrib.get("eval") or "")
            if "company_ids" in domain_txt:
                has_company_ids = True
    if not (model_ref and has_company_ids):
        return None
    local_ref = model_ref.split(".", 1)[-1]
    return local_ref if local_ref.startswith("model_") else None


def _check_migrations(
    addon_dir: Path,
    base: Path,
    *,
    profile: dict[str, object] | None = None,
) -> list[Violation]:
    """Validate OCA/Odoo migration folder versions and migrate(cr, version) scripts."""
    mig_dir = addon_dir / "migrations"
    if not mig_dir.is_dir():
        return []

    manifest_prof = dict((profile or {}).get("manifest") or {})
    ver_regex_str = str(manifest_prof.get("version_regex") or "")
    ver_re = re.compile(ver_regex_str) if ver_regex_str else DEFAULT_MANIFEST_VERSION_RE
    ver_prefix = str(manifest_prof.get("version_prefix") or "19.0.")
    odoo_ver = str((profile or {}).get("odoo_version") or "19.0")

    violations: list[Violation] = []
    for sub in sorted(mig_dir.iterdir()):
        if not sub.is_dir() or sub.name == "__pycache__":
            continue
        sub_rel = _rel_posix(sub, base)
        if not ver_re.match(sub.name):
            violations.append(
                Violation(
                    rule_id="ODOO19-MIG-001",
                    severity="ERROR",
                    path=sub_rel,
                    line=1,
                    message=(
                        f"Migration folder {sub.name!r} must match Odoo {odoo_ver} version "
                        f"format '{ver_prefix}x.y.z'."
                    ),
                )
            )
            continue

        for py_file in sorted(sub.glob("*.py")):
            if py_file.name == "__init__.py":
                continue
            py_rel = _rel_posix(py_file, base)
            if not MIGRATION_FILE_RE.match(py_file.name):
                violations.append(
                    Violation(
                        rule_id="ODOO19-MIG-001",
                        severity="ERROR",
                        path=py_rel,
                        line=1,
                        message=(
                            f"Migration script {py_file.name!r} must match "
                            "'^(pre|post|end)-.*\\.py$'."
                        ),
                    )
                )
                continue
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            except SyntaxError as exc:
                violations.append(
                    Violation(
                        rule_id="ODOO19-MIG-001",
                        severity="ERROR",
                        path=py_rel,
                        line=exc.lineno or 1,
                        message=f"Syntax error in migration script: {exc.msg}",
                    )
                )
                continue
            has_migrate_fn = any(
                isinstance(stmt, ast.FunctionDef)
                and stmt.name == "migrate"
                and len(stmt.args.args) >= 2
                for stmt in tree.body
            )
            if not has_migrate_fn:
                violations.append(
                    Violation(
                        rule_id="ODOO19-MIG-001",
                        severity="ERROR",
                        path=py_rel,
                        line=1,
                        message="Migration script must define top-level 'def migrate(cr, version):'.",
                    )
                )
    return violations
