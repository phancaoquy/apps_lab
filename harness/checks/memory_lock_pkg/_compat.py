"""Call-time access to the `harness.checks.memory_lock` facade.

Tests and callers monkeypatch symbols on `harness.checks.memory_lock`. Package modules must
therefore resolve cross-module collaborators through the facade at call time (never bind them
at import time) so the patches still intercept. The lazy import also avoids circular-import
failures regardless of which module is imported first.
"""

from __future__ import annotations

from types import ModuleType


def ml() -> ModuleType:
    """Return the `harness.checks.memory_lock` facade module."""
    import harness.checks.memory_lock as facade

    return facade
