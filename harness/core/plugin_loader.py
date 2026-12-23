"""Plugin manifest loader enforcing PLUG-001 (contract) and PLUG-002 (isolation); stack-agnostic Core."""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import sys
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

SCHEMAS_DIR = Path(__file__).resolve().parent / "schemas"
CORE_APPROVE_TARGETS = frozenset({"spec", "architecture", "adr", "feature", "task", "harness"})
SINGLETON_EVENTS = ("AADR-07", "AADR-08")
PATH_FIELDS = ("skills", "schemas", "policies", "cedar_schemas", "cedar_vectors", "arch_constraints")


@dataclass(frozen=True)
class PluginViolation:
    """One deterministic loader finding."""

    rule_id: str
    plugin_id: str
    message: str


@dataclass(frozen=True)
class Plugin:
    """A parsed plugin manifest bound to its directory."""

    plugin_id: str
    plugin_dir: Path
    manifest: dict[str, object]


@dataclass(frozen=True)
class Handler:
    """One registered lifecycle hook handler."""

    plugin_id: str
    event: str
    entrypoint: str
    priority: int
    timeout_ms: int | None


@dataclass(frozen=True)
class PluginSet:
    """Loaded plugins plus every violation found while loading them."""

    plugins: list[Plugin]
    violations: list[PluginViolation]


class PluginLoadError(RuntimeError):
    """Raised when enabled plugins violate PLUG-001 or PLUG-002."""

    def __init__(self, violations: list[PluginViolation]) -> None:
        self.violations = violations
        super().__init__("; ".join(f"{v.rule_id} {v.plugin_id}: {v.message}" for v in violations))


class ModuleContainmentError(PluginLoadError, ValueError):
    """Raised when a module path escapes its declared containment directory."""


@cache
def _manifest_validator() -> Draft202012Validator:
    schema = json.loads((SCHEMAS_DIR / "plugin.v1.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def _v(rule_id: str, plugin_id: str, message: str) -> PluginViolation:
    return PluginViolation(rule_id, plugin_id, message)


def _contained(plugin_dir: Path, rel: str) -> Path | None:
    """Return the resolved path when it stays inside plugin_dir, else None."""
    target = (plugin_dir / rel).resolve()
    return target if target.is_relative_to(plugin_dir.resolve()) else None


def _declared_paths(manifest: dict[str, object]) -> list[str]:
    paths: list[str] = []
    for field in PATH_FIELDS:
        paths.extend(str(p) for p in manifest.get(field, []))  # type: ignore[attr-defined]
    for handler in manifest.get("hook_handlers", []):  # type: ignore[attr-defined]
        paths.append(str(handler["entrypoint"]).split(":", 1)[0])
    for entry in [*manifest.get("cli_commands", []), *manifest.get("approve_targets", [])]:  # type: ignore[attr-defined]
        paths.append(str(entry["entrypoint"]).split(":", 1)[0])
    return paths


def _path_violations(plugin: Plugin) -> list[PluginViolation]:
    found: list[PluginViolation] = []
    for rel in _declared_paths(plugin.manifest):
        target = _contained(plugin.plugin_dir, rel)
        if target is None:
            found.append(_v("PLUG-001", plugin.plugin_id, f"path escapes plugin_dir: {rel}"))
        elif not target.is_file():
            found.append(_v("PLUG-001", plugin.plugin_id, f"declared path missing: {rel}"))
    return found


def _feedback_violations(plugin: Plugin) -> list[PluginViolation]:
    found: list[PluginViolation] = []
    for glob in plugin.manifest.get("run_feedback_globs", []):  # type: ignore[attr-defined]
        norm = str(glob).replace("\\", "/")
        bad = ".." in norm.split("/") or norm.startswith("/") or ":" in norm
        bad = bad or norm == "fsm_trace.jsonl" or (norm.startswith("plugins/") and norm.endswith(".log"))
        if bad:
            found.append(_v("PLUG-001", plugin.plugin_id, f"invalid run_feedback_globs entry: {glob}"))
    return found


def load_plugin(plugin_dir: Path) -> tuple[Plugin | None, list[PluginViolation]]:
    """Parse and validate one plugin directory (manifest schema, declared paths, feedback globs)."""
    manifest_path = plugin_dir / "plugin.json"
    plugin_id = plugin_dir.name
    if not manifest_path.is_file():
        return None, [_v("PLUG-001", plugin_id, "plugin.json missing")]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return None, [_v("PLUG-001", plugin_id, f"plugin.json is not valid JSON: {exc.msg}")]
    errors = sorted(_manifest_validator().iter_errors(manifest), key=lambda e: list(e.path))
    if errors:
        return None, [_v("PLUG-001", plugin_id, f"{'/'.join(map(str, e.path))}: {e.message}") for e in errors]
    plugin = Plugin(str(manifest["id"]), plugin_dir, manifest)
    return plugin, [*_path_violations(plugin), *_feedback_violations(plugin)]


def ordered_handlers(plugins: list[Plugin], event: str) -> list[Handler]:
    """Return handlers for an event sorted by (priority, plugin_id)."""
    handlers = [
        Handler(p.plugin_id, event, h["entrypoint"], h["priority"], h.get("timeout_ms"))  # type: ignore[index,attr-defined]
        for p in plugins
        for h in p.manifest.get("hook_handlers", [])  # type: ignore[attr-defined]
        if h["event"] == event  # type: ignore[index]
    ]
    return sorted(handlers, key=lambda h: (h.priority, h.plugin_id))


def _registration_violations(plugins: list[Plugin]) -> list[PluginViolation]:
    found: list[PluginViolation] = []
    for event in SINGLETON_EVENTS:
        if len(ordered_handlers(plugins, event)) > 1:
            found.append(_v("PLUG-001", "*", f"more than one enabled {event} hook"))
    if ordered_handlers(plugins, "AADR-08") and not ordered_handlers(plugins, "ReleaseValidate"):
        found.append(_v("PLUG-001", "*", "AADR-08 registered without a ReleaseValidate hook"))
    return found


def _duplicate_violations(plugins: list[Plugin], core_commands: frozenset[str]) -> list[PluginViolation]:
    found: list[PluginViolation] = []
    seen: dict[tuple[str, str], str] = {}
    for p in plugins:
        keyed = [("cli", c["subcommand"]) for c in p.manifest.get("cli_commands", [])]  # type: ignore[attr-defined,index]
        keyed += [("approve", t["target"]) for t in p.manifest.get("approve_targets", [])]  # type: ignore[attr-defined,index]
        for key in keyed:
            reserved = core_commands if key[0] == "cli" else CORE_APPROVE_TARGETS
            if key in seen or key[1] in reserved:
                found.append(_v("PLUG-001", p.plugin_id, f"duplicate or reserved {key[0]} registration: {key[1]}"))
            seen[key] = p.plugin_id
    return found


def _dependency_violations(plugins: list[Plugin]) -> list[PluginViolation]:
    found: list[PluginViolation] = []
    by_id = {p.plugin_id: p for p in plugins}
    for p in plugins:
        for dep in p.manifest.get("depends_on", []):  # type: ignore[attr-defined]
            if dep not in by_id:
                found.append(_v("PLUG-001", p.plugin_id, f"depends_on target not enabled: {dep}"))
    for start in by_id:
        if _reaches(start, start, by_id, set()):
            found.append(_v("PLUG-002", start, "circular depends_on"))
    return found


def _reaches(node: str, goal: str, by_id: dict[str, Plugin], seen: set[str]) -> bool:
    for nxt in by_id[node].manifest.get("depends_on", []):  # type: ignore[attr-defined]
        if nxt == goal:
            return True
        if nxt in by_id and nxt not in seen:
            seen.add(nxt)
            if _reaches(nxt, goal, by_id, seen):
                return True
    return False


def _ordering_violations(plugins: list[Plugin]) -> list[PluginViolation]:
    found: list[PluginViolation] = []
    events = {h["event"] for p in plugins for h in p.manifest.get("hook_handlers", [])}  # type: ignore[attr-defined,index]
    for event in sorted(events):
        first = {}
        for h in ordered_handlers(plugins, event):
            first.setdefault(h.plugin_id, (h.priority, h.plugin_id))
        for p in plugins:
            for dep in p.manifest.get("depends_on", []):  # type: ignore[attr-defined]
                if p.plugin_id in first and dep in first and first[p.plugin_id] < first[dep]:
                    found.append(_v("PLUG-001", p.plugin_id, f"sorts ahead of dependency {dep} on {event}"))
    return found


def _imported_modules(py_file: Path) -> list[str]:
    names: list[str] = []
    for node in ast.walk(ast.parse(py_file.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names.append(node.module or "")
    return names


def _cross_import_violations(plugins: list[Plugin]) -> list[PluginViolation]:
    found: list[PluginViolation] = []
    for p in plugins:
        own = p.plugin_dir.name.replace("-", "_")
        for py_file in sorted(p.plugin_dir.rglob("*.py")):
            for mod in _imported_modules(py_file):
                parts = mod.split(".")
                if parts[:2] == ["harness", "plugins"] and len(parts) > 2 and parts[2] != own:
                    found.append(_v("PLUG-002", p.plugin_id, f"cross-plugin import {mod} in {py_file.name}"))
    return found


def check_plugin_set(plugins: list[Plugin], core_commands: frozenset[str] = frozenset()) -> list[PluginViolation]:
    """Run cross-plugin PLUG-001 and PLUG-002 checks over an already-valid plugin set."""
    return [
        *_registration_violations(plugins),
        *_duplicate_violations(plugins, core_commands),
        *_dependency_violations(plugins),
        *_ordering_violations(plugins),
        *_cross_import_violations(plugins),
    ]


def scan_core_imports(repo_root: Path) -> list[PluginViolation]:
    """PLUG-002: harness/core and harness/hooks must not import harness.plugins.* or odoo."""
    found: list[PluginViolation] = []
    for sub in ("core", "hooks"):
        for py_file in sorted((repo_root / "harness" / sub).rglob("*.py")):
            for mod in _imported_modules(py_file):
                if mod == "odoo" or mod.startswith(("odoo.", "harness.plugins")):
                    found.append(_v("PLUG-002", f"harness/{sub}", f"{py_file.name} imports {mod}"))
    return found


def load_plugins(plugins_root: Path, ids: list[str], core_commands: frozenset[str] = frozenset()) -> PluginSet:
    """Load the given plugin IDs from plugins_root and run the full PLUG-001/002 check set."""
    plugins: list[Plugin] = []
    violations: list[PluginViolation] = []
    for plugin_id in ids:
        plugin, found = load_plugin(plugins_root / plugin_id)
        violations.extend(found)
        if plugin is not None:
            plugins.append(plugin)
    violations.extend(check_plugin_set(plugins, core_commands))
    return PluginSet(plugins, violations)


def _enabled_ids(repo_root: Path) -> list[str]:
    config = yaml.safe_load((repo_root / "harness" / "config.yaml").read_text(encoding="utf-8")) or {}
    return [str(p) for p in config.get("enabled_plugins", [])]


def load_enabled_plugins(repo_root: Path, core_commands: frozenset[str] = frozenset()) -> list[Plugin]:
    """Load plugins listed in harness/config.yaml enabled_plugins; raise PluginLoadError on violations."""
    result = load_plugins(repo_root / "harness" / "plugins", _enabled_ids(repo_root), core_commands)
    violations = [*result.violations, *scan_core_imports(repo_root)]
    if violations:
        raise PluginLoadError(violations)
    return result.plugins


def registered_schemas(repo_root: Path, plugins: list[Plugin]) -> list[Path]:
    """Return Core registry schema paths followed by every enabled plugin's schemas[]."""
    registry = json.loads((SCHEMAS_DIR / "registry.json").read_text(encoding="utf-8"))
    paths = [SCHEMAS_DIR / entry["path"] for entry in registry["schemas"]]
    for plugin in plugins:
        paths.extend(plugin.plugin_dir / str(rel) for rel in plugin.manifest.get("schemas", []))  # type: ignore[attr-defined]
    return paths


def has_hook(plugins: list[Plugin], event: str) -> bool:
    """Return True when any enabled plugin registers the event."""
    return bool(ordered_handlers(plugins, event))


def load_module_from_path(
    path: Path,
    *,
    mod_name: str | None = None,
    contain_within: Path | None = None,
    cache: bool = False,
    submodule_search_locations: list[str] | None = None,
) -> Any:
    """Load a Python file as a module; the single `spec_from_file_location` call site in `harness/`.

    `contain_within` rejects paths outside that directory. When `mod_name` is omitted the name is
    `_harness_mod_<stem>_<sha256(resolved)[:12]>`, so equal stems in different dirs never collide.
    `cache=True` registers the module in `sys.modules` and reuses an existing entry.
    """
    resolved = Path(path).resolve()
    if contain_within is not None and not resolved.is_relative_to(Path(contain_within).resolve()):
        raise ModuleContainmentError([_v("PLUG-001", "loader", f"module path escapes containment: {path}")])
    if not resolved.is_file():
        raise PluginLoadError([_v("PLUG-001", "loader", f"module file not found: {path}")])
    if mod_name is None:
        digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:12]
        mod_name = f"_harness_mod_{resolved.stem}_{digest}"
    if cache and mod_name in sys.modules:
        return sys.modules[mod_name]
    spec = importlib.util.spec_from_file_location(
        mod_name,
        str(resolved),
        submodule_search_locations=submodule_search_locations,
    )
    if spec is None or spec.loader is None:
        raise PluginLoadError([_v("PLUG-001", "loader", f"cannot load module spec: {path}")])
    mod = importlib.util.module_from_spec(spec)
    if cache:
        sys.modules[mod_name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        if cache:
            sys.modules.pop(mod_name, None)
        raise
    return mod


def load_entrypoint_callable(
    plugin: Plugin,
    entrypoint: str,
    *,
    mod_name: str | None = None,
    cache: bool = False,
) -> Any:
    """Resolve `rel_py:fn_name` inside `plugin.plugin_dir` and return the callable."""
    rel_py, fn_name = entrypoint.split(":", 1)
    target = _contained(plugin.plugin_dir, rel_py)
    if target is None or not target.is_file():
        raise PluginLoadError([_v("PLUG-001", plugin.plugin_id, f"missing or escaping entrypoint: {entrypoint}")])
    if mod_name is None:
        mod_name = f"_harness_plugin_{plugin.plugin_id.replace('-', '_')}_{target.stem}"
    mod = load_module_from_path(target, mod_name=mod_name, contain_within=plugin.plugin_dir, cache=cache)
    return getattr(mod, fn_name)


def invoke_entrypoint(plugin: Plugin, entrypoint: str, argv: list[str]) -> int:
    """Load a contained plugin module entrypoint and invoke func(argv) -> int."""
    func = load_entrypoint_callable(plugin, entrypoint)
    res = func(argv)
    return int(res) if isinstance(res, int) else 0


def mount_cli_commands(subparsers: argparse._SubParsersAction, plugins: list[Plugin]) -> list[str]:
    """Mount enabled plugins' cli_commands[] onto Core argparse subparsers."""
    mounted: list[str] = []
    for plugin in plugins:
        for entry in plugin.manifest.get("cli_commands", []):  # type: ignore[attr-defined]
            cmd_name = str(entry["subcommand"]).strip()  # type: ignore[index]
            p_cmd = subparsers.add_parser(cmd_name, add_help=False, help=str(entry["description"]))  # type: ignore[index]
            p_cmd.set_defaults(
                _plugin_passthrough=True,
                _plugin_cmd=cmd_name,
                func=lambda a, _p=plugin, _ep=str(entry["entrypoint"]): invoke_entrypoint(  # type: ignore[index]
                    _p, _ep, list(getattr(a, "plugin_args", []) or [])
                ),
            )
            mounted.append(cmd_name)
    return mounted
