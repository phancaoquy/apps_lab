"""odoo-stack DAG task splitter delegating cleanly to Core harness.state.split_module_tasks."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from harness.state import split_module_tasks


def split_odoo_module_tasks(
    repo_root: Path,
    module: str,
    *,
    with_owl: bool = False,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    """Generate 1-writer-per-scope Odoo tasks with optional OWL slice."""
    return split_module_tasks(repo_root.resolve(), module, with_owl=with_owl, dry_run=dry_run)
