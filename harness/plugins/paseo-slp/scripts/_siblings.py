"""Load trusted sibling scripts without changing the import search path."""

from __future__ import annotations

from pathlib import Path
from types import ModuleType

from harness.core.plugin_loader import load_module_from_path

SCRIPTS_DIR = Path(__file__).resolve().parent
_DEPENDENCIES = {
    "candidate": (),
    "handback": (),
    "staging": (),
    "host_proxy": (),
    "host_auth": ("host_proxy",),
    "oci_runtime": (),
    "host_ipc": (),
    "trusted_run": ("candidate", "handback"),
    "agy_runtime": ("candidate", "handback", "staging"),
    "run_peer": (
        "agy_runtime", "candidate", "host_auth", "host_ipc", "host_proxy",
        "oci_runtime", "staging", "trusted_run",
    ),
    "scheduler": ("run_peer",),
    "fleet": (),
    "fleet_sync": (),
}


def load_siblings(*names: str) -> tuple[ModuleType, ...]:
    """Preload transitive imports in dependency order and return requested modules."""
    unknown = set(names).difference(_DEPENDENCIES)
    if unknown:
        raise ValueError(f"unknown sibling modules: {sorted(unknown)}")
    loaded: dict[str, ModuleType] = {}

    def load(name: str) -> ModuleType:
        if name not in loaded:
            for dependency in _DEPENDENCIES[name]:
                load(dependency)
            loaded[name] = load_module_from_path(
                SCRIPTS_DIR / f"{name}.py",
                mod_name=name,
                contain_within=SCRIPTS_DIR,
                cache=True,
            )
        return loaded[name]

    return tuple(load(name) for name in names)
