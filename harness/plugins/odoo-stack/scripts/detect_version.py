"""odoo-stack wrapper for detect-version delegating to Core/standards detector."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from harness.standards import detect_project_odoo_version


def detect_version(target_dir: Path) -> dict[str, Any]:
    """Detect Odoo series, edition, OWL version, and JS test runner."""
    return detect_project_odoo_version(target_dir.resolve()).to_dict()
