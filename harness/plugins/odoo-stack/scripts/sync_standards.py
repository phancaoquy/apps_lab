"""odoo-stack standards synchronizer delegating cleanly to harness.standards.sync_standards."""

from __future__ import annotations

from pathlib import Path

from harness.standards import SyncOptions, SyncReport, sync_standards


def sync_odoo_standards(
    repo_root: Path,
    *,
    version: str = "auto",
    apply: bool = False,
    offline: bool = False,
) -> SyncReport:
    """Detect active Odoo series in 01_base/ and sync standards profile."""
    return sync_standards(
        repo_root.resolve(),
        SyncOptions(version=version, apply=apply, offline=offline),
    )
