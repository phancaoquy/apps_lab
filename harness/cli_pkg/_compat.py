"""Call-time access to the `harness.cli` facade so test monkeypatches still intercept."""

from __future__ import annotations

from types import ModuleType


def cli_mod() -> ModuleType:
    """Return the `harness.cli` facade module."""
    import harness.cli as m

    return m
