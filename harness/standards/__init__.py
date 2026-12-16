"""Multi-version Odoo + OCA standards detection, profiles, and sync."""

from harness.standards.detector import (
    VersionDetection,
    detect_project_odoo_version,
    probe_base_capabilities,
)
from harness.standards.loader import (
    DEFAULT_ODOO_VERSION,
    DEFAULT_STANDARDS_PROFILE,
    get_effective_odoo_version,
    list_available_versions,
    load_standards_profile,
    version_tuple,
)
from harness.standards.sync import (
    CrawlSummary,
    SyncOptions,
    SyncReport,
    crawl_standards_references,
    ensure_version_folder,
    sync_standards,
    update_config_odoo_version,
    update_pylint_valid_version,
    update_pyproject_odoo_version,
)

__all__ = [
    "DEFAULT_ODOO_VERSION",
    "DEFAULT_STANDARDS_PROFILE",
    "CrawlSummary",
    "SyncOptions",
    "SyncReport",
    "VersionDetection",
    "crawl_standards_references",
    "detect_project_odoo_version",
    "ensure_version_folder",
    "get_effective_odoo_version",
    "list_available_versions",
    "load_standards_profile",
    "probe_base_capabilities",
    "sync_standards",
    "update_config_odoo_version",
    "update_pylint_valid_version",
    "update_pyproject_odoo_version",
    "version_tuple",
]
