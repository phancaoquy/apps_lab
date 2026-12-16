"""Odoo READ-AST-001 path classifier for raw reads on 01_base/ or sibling 02_modules/."""

from __future__ import annotations


def _norm(rel_posix: str) -> str:
    return rel_posix.strip().replace("\\", "/").lstrip("./")


def is_odoo_core_or_sibling_read(rel_posix: str, target_unit_path: str | None = None) -> bool:
    """Return True if reading raw 01_base/ source or sibling 02_modules/ source outside write scope."""
    norm = _norm(rel_posix).lower()
    if norm.startswith("01_base/") and norm.endswith((".py", ".xml", ".js", ".scss")):
        return True
    if norm.startswith("02_modules/") and norm.endswith((".py", ".xml", ".js", ".scss")):
        if not target_unit_path:
            return False
        unit_prefix = _norm(target_unit_path).lower().rstrip("/")
        return not (norm == unit_prefix or norm.startswith(f"{unit_prefix}/"))
    return False
