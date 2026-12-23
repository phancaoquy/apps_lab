"""Shared constants and regex patterns for Odoo structural checks."""

from __future__ import annotations

import re

ALLOWED_LICENSES = {"LGPL-3", "AGPL-3"}
DEFAULT_ALLOWED_LICENSES_BY_EDITION = {
    "community": {"LGPL-3", "AGPL-3"},
    "enterprise": {"LGPL-3", "AGPL-3", "OEEL-1"},
}
DEFAULT_ENTERPRISE_ONLY_MODULES = frozenset({
    "account_accountant", "account_reports", "account_consolidation", "approvals",
    "appointment", "documents", "helpdesk", "hr_appraisal", "hr_referral",
    "industry_fsm", "iot", "knowledge", "marketing_automation", "mrp_plm",
    "mrp_workorder", "planning", "quality_control", "sale_subscription", "sign",
    "social", "stock_barcode", "studio", "timesheet_grid", "voip",
    "web_enterprise", "web_studio",
})
DEFAULT_ENFORCE_TIER_ISOLATION = True
DEFAULT_PRIMITIVE_MODULES: frozenset[str] = frozenset()
DEFAULT_BLOCK_UNSOLICITED_MD = True
DEFAULT_BAN_SLOP_COMMENTS = True
DEPRECATED_MANIFEST_KEYS = {"description", "active"}
DEFAULT_MANIFEST_VERSION_RE = re.compile(r"^19\.0\.\d+\.\d+\.\d+$")
ADDON_SEARCH_ROOTS = ("02_modules/apps", "02_modules/custom")
TEST_FILE_RE = re.compile(r"^(test_[a-z0-9_]+)\.py$")
QUALIFIED_XML_ID_RE = re.compile(r"^([a-z][a-z0-9_]*)\.([a-zA-Z0-9_]+)$")
EVAL_REF_RE = re.compile(r"""\bref\(\s*["']([a-z][a-z0-9_]*\.[a-zA-Z0-9_]+)["']\s*\)""")
MIGRATION_FILE_RE = re.compile(r"^(pre|post|end)-.*\.py$")
MODEL_DOT_NAME_RE = re.compile(r"^[a-z][a-z0-9]*(\.[a-z][a-z0-9]*)+$")
SLOP_COMMENT_RE = re.compile(r"#\s*(?:TODO|FIXME|HACK|XXX|WORKAROUND)\b", re.IGNORECASE)
WAIVER_COMMENT_RE = re.compile(r"#\s*WAIVER\(([a-z-]+)\):\s*(DEC-\d{4}-\d{3})\b")
RELATIONAL_FIELDS = {"Many2one", "One2many", "Many2many"}
SHARED_COMODELS = {
    "res.company",
    "res.currency",
    "res.country",
    "res.country.state",
    "res.lang",
    "res.users",
    "res.groups",
}
SHARED_COMODEL_PREFIXES = ("ir.", "mail.", "utm.", "bus.")
ACL_MODEL_BASES = {"Model", "TransientModel"}
ALL_MODEL_BASES = {"Model", "TransientModel", "AbstractModel"}
