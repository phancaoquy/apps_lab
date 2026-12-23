"""Shared violation and addon-discovery types for Harness checks."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

from harness.config import load_harness_config

ADDON_SEARCH_ROOTS = ("02_modules/apps", "02_modules/custom")


@dataclass(frozen=True)
class Violation:
    """Represents a single deterministic rule violation."""

    rule_id: str
    severity: str
    path: str
    line: int
    message: str

    def format_line(self) -> str:
        """Render a compiler-style diagnostic line."""
        return f"{self.path}:{self.line}: [{self.severity}:{self.rule_id}] {self.message}"

    def to_dict(self) -> dict[str, object]:
        """Serialize violation to a plain dictionary."""
        return asdict(self)


def _find_enclosing_addon(file_path: Path) -> Path | None:
    """Walk upwards to find the addon directory containing file_path."""
    current = file_path.resolve().parent
    while current != current.parent:
        if (current / "__manifest__.py").is_file():
            return current
        current = current.parent
    return None


def _rel_posix(path: Path, base: Path) -> str:
    """Return path relative to base using forward slashes when possible."""
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def discover_addon_dirs(
    targets: Iterable[Path],
    repo_root: Path | None = None,
    *,
    include_third_party: bool = False,
) -> list[Path]:
    """Discover Odoo addon directories (containing __manifest__.py) from target paths."""
    root = repo_root or Path.cwd()
    ignored = (
        set()
        if include_third_party
        else {
            str(x)
            for x in (
                load_harness_config(root)
                .get("plugins", {})
                .get("odoo_stack", {})
                .get("third_party_addons")
                or []
            )
        }
    )
    candidates = list(targets)
    if not candidates:
        candidates = [root / rel for rel in ADDON_SEARCH_ROOTS if (root / rel).exists()]

    addons: dict[Path, None] = {}
    for target in candidates:
        resolved = target if target.is_absolute() else (root / target)
        if not resolved.exists():
            continue
        if resolved.is_file():
            addon_dir = _find_enclosing_addon(resolved)
            if addon_dir is not None:
                addons[addon_dir] = None
            continue
        if (resolved / "__manifest__.py").is_file():
            addons[resolved.resolve()] = None
            continue
        for manifest in sorted(resolved.rglob("__manifest__.py")):
            addons[manifest.parent.resolve()] = None
    return sorted(
        p
        for p in addons
        if include_third_party or not (p.parent.name == "apps" and p.name in ignored)
    )
