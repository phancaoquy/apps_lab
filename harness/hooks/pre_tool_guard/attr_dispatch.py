"""In-process Cedar FFI evaluator and plugin PreToolUse attribute provider dispatcher."""

from __future__ import annotations

import json
import time
from functools import cache
from pathlib import Path
from typing import Any

import cedarpy
import yaml

from harness.checks.text_policy import check_unsolicited_text_file_write
from harness.core.plugin_loader import (
    Plugin,
    PluginLoadError,
    load_enabled_plugins,
    load_module_from_path,
    ordered_handlers,
)
from harness.core.policies.schema_merge import (
    SchemaMergeConflictError,
    merge_cedar_schemas,
)
from harness.hooks.pre_tool_guard.interactive_guard import INTERACTIVE_COORDINATOR_TOOLS
from harness.hooks.pre_tool_guard.path_scope import GuardEnv, build_path_resource_attrs
from harness.hooks.pre_tool_guard.run_command_parser import build_command_resource_attrs

CEDAR_TIMEOUT_MS = 50
ALLOWED_TOOLS = frozenset({"write_file", "edit_file", "read_file", "run_command"})


def _load_yaml_config(repo_root: Path) -> dict[str, Any]:
    cfg_path = repo_root / "harness" / "config.yaml"
    if not cfg_path.is_file():
        return {}
    return yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}


@cache
def _load_bundle_cached(
    core_dir_str: str,
    overlay_key: tuple[tuple[str, ...], tuple[str, ...]],
) -> tuple[str, cedarpy.Schema, frozenset[str], frozenset[str]]:
    core_dir = Path(core_dir_str)
    core_schema = json.loads((core_dir / "core.cedarschema.json").read_text(encoding="utf-8"))
    core_cedar = (core_dir / "core.cedar").read_text(encoding="utf-8")
    schema_paths, policy_paths = overlay_key
    overlays = [json.loads(Path(p).read_text(encoding="utf-8")) for p in schema_paths]
    merged = merge_cedar_schemas(core_schema, overlays)
    core_res_attrs = frozenset(core_schema[""]["entityTypes"]["Resource"]["shape"]["attributes"].keys())
    core_ctx_attrs = frozenset(
        core_schema[""]["commonTypes"]["CoreContext"]["attributes"].keys()
    )
    policies = "\n\n".join([core_cedar, *(Path(p).read_text(encoding="utf-8") for p in policy_paths)])
    return (
        policies,
        cedarpy.Schema.from_json_str(json.dumps(merged)),
        core_res_attrs,
        core_ctx_attrs,
    )


def _resolve_provider_fn(plugin_dir: Path, entrypoint: str) -> Any:
    rel_file, fn_name = entrypoint.split(":", 1)
    file_path = (plugin_dir / rel_file).resolve()
    mod_key = f"_pretool_provider_{plugin_dir.name}_{rel_file.replace('/', '_')}"
    mod = load_module_from_path(file_path, mod_name=mod_key, cache=True)
    return getattr(mod, fn_name)


def _run_plugin_providers(
    plugins: list[Plugin],
    provider_event: dict[str, Any],
    core_res_attrs: frozenset[str],
    core_ctx_attrs: frozenset[str] = frozenset(),
    start_ns: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    extra_attrs: dict[str, Any] = {}
    extra_ctx: dict[str, Any] = {}
    p_map = {p.plugin_id: p for p in plugins}
    for handler in ordered_handlers(plugins, "PreToolUse"):
        if start_ns is not None and (deadline_err := _check_deadline(start_ns)) is not None:
            raise RuntimeError(deadline_err["reason"])
        plugin = p_map[handler.plugin_id]
        fn = _resolve_provider_fn(plugin.plugin_dir, handler.entrypoint)
        out = fn(provider_event)
        if not isinstance(out, dict):
            raise TypeError(f"Plugin provider {handler.plugin_id} returned non-dict output.")
        res_upd = out.get("resource_attrs") or {}
        ctx_upd = out.get("context") or {}
        if not isinstance(res_upd, dict) or not isinstance(ctx_upd, dict):
            raise TypeError(f"Plugin provider {handler.plugin_id} returned malformed attrs.")
        overlap = core_res_attrs.intersection(res_upd.keys())
        if overlap:
            raise RuntimeError(f"Plugin provider {handler.plugin_id} attempted Core attr override: {sorted(overlap)}")
        ctx_overlap = core_ctx_attrs.intersection(ctx_upd.keys())
        if ctx_overlap:
            raise RuntimeError(
                f"Plugin provider {handler.plugin_id} attempted Core context override: "
                f"{sorted(ctx_overlap)}"
            )
        extra_attrs.update(res_upd)
        extra_ctx.update(ctx_upd)
    return extra_attrs, extra_ctx


def _default_fsm_ctx(repo_root: Path, rel_unit: str) -> dict[str, Any]:
    hitl1 = False
    if rel_unit:
        spec_dir = repo_root / "docs" / "02_specs" / rel_unit
        hitl1 = (spec_dir / "approval_lock.json").is_file() or (spec_dir / "APPROVED.lock").is_file()
    return {
        "fsm_active": False,
        "state": "INIT",
        "hitl1_locked": hitl1,
        "locked_target_unit": rel_unit,
        "task_id": "",
        "debug_gate_state": "NONE",
        "active_stage": {"allowed_skills": []},
    }


def _check_deadline(start_ns: int) -> dict[str, str] | None:
    if CEDAR_TIMEOUT_MS <= 0:
        return {"decision": "deny", "reason": "Cedar PreToolUse timeout budget expired (0ms)."}
    elapsed_ms = (time.perf_counter_ns() - start_ns) / 1_000_000.0
    if elapsed_ms > CEDAR_TIMEOUT_MS:
        return {"decision": "deny", "reason": f"Cedar PreToolUse exceeded {CEDAR_TIMEOUT_MS}ms budget ({elapsed_ms:.1f}ms)."}
    return None


def _build_action_and_attrs(
    tool_name: str,
    args: dict[str, Any],
    env: GuardEnv,
) -> tuple[str | None, dict[str, Any] | None, str | None]:
    if tool_name == "read_file":
        raw_path = str(args.get("Path") or args.get("TargetFile") or args.get("file_path") or "")
        attrs, err = build_path_resource_attrs(raw_path, env)
        if err or attrs is None:
            return None, None, err or "Read path rejected."
        action = 'Action::"LoadSkill"' if attrs["path_zone"] == "projected_stage_skills" else 'Action::"RawRead"'
        return action, attrs, None
    if tool_name in {"write_file", "edit_file"}:
        raw_path = str(args.get("Path") or args.get("TargetFile") or args.get("file_path") or "")
        attrs, err = build_path_resource_attrs(raw_path, env)
        if err or attrs is None:
            return None, None, err or "Write path rejected."
        text_deny = check_unsolicited_text_file_write(
            str(attrs.get("rel_posix") or ""),
            env.repo_root,
            tool_name,
        )
        if text_deny is not None:
            return None, None, text_deny["reason"]
        action = 'Action::"Write"' if tool_name == "write_file" else 'Action::"Edit"'
        return action, attrs, None
    if tool_name == "run_command":
        cmd = str(args.get("CommandLine") or args.get("command") or "")
        attrs, err = build_command_resource_attrs(cmd, env)
        return ('Action::"RunCommand"', attrs, None) if not err else (None, None, err)
    return None, None, f"Unrecognized tool {tool_name!r} outside PreToolUse matcher."


def _run_auth(
    action: str,
    attrs: dict[str, Any],
    base_ctx: dict[str, Any],
    bundle: tuple[str, cedarpy.Schema],
) -> dict[str, str]:
    policies, schema = bundle
    rel_posix = str(attrs.pop("rel_posix", ""))
    try:
        auth_res = cedarpy.is_authorized(
            {"principal": 'Agent::"worker"', "action": action, "resource": 'Resource::"target"', "context": base_ctx},
            policies,
            [{"uid": {"type": "Agent", "id": "worker"}, "attrs": {}, "parents": []}, {"uid": {"type": "Resource", "id": "target"}, "attrs": attrs, "parents": []}],
            schema,
        )
    except (ValueError, TypeError, RuntimeError) as exc:
        return {"decision": "deny", "reason": f"Cedar FFI exception: {exc}"}
    if auth_res.diagnostics.errors:
        return {"decision": "deny", "reason": f"Cedar diagnostics failed closed: {auth_res.diagnostics.errors}"}
    if not auth_res.allowed:
        return {"decision": "deny", "reason": f"Denied by Core Cedar policy ({action} on {rel_posix or 'command'})."}
    return {"decision": "allow"}


def evaluate_cedar_pre_tool(
    payload: dict[str, Any],
    repo_root: Path,
    fsm_context: dict[str, Any] | None = None,
    *,
    allow_interactive_tools: bool = False,
) -> dict[str, str]:
    """Evaluate PreToolUse deterministically via Cedar FFI (fail-closed DENY)."""
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return {"decision": "deny", "reason": "Malformed PreToolUse payload."}
    tool_name = str(tool_call.get("name") or "")
    args = tool_call.get("args") or {}
    if not isinstance(args, dict):
        return {"decision": "deny", "reason": f"Unlisted or malformed tool call {tool_name!r}."}
    if (
        allow_interactive_tools
        and fsm_context is None
        and tool_name in INTERACTIVE_COORDINATOR_TOOLS
    ):
        return {"decision": "allow"}
    if tool_name not in ALLOWED_TOOLS:
        return {"decision": "deny", "reason": f"Unlisted or malformed tool call {tool_name!r}."}

    try:
        cfg = _load_yaml_config(repo_root)
        plugins = load_enabled_plugins(repo_root) if (repo_root / "harness" / "config.yaml").is_file() else []
        overlay_schemas = tuple(str((p.plugin_dir / rel).resolve()) for p in plugins for rel in p.manifest.get("cedar_schemas", []))
        overlay_policies = tuple(str((p.plugin_dir / rel).resolve()) for p in plugins for rel in p.manifest.get("policies", []))
        policies, schema, core_res_attrs, core_ctx_attrs = _load_bundle_cached(
            str((repo_root / "harness" / "core" / "policies").resolve()),
            (overlay_schemas, overlay_policies),
        )
    except (PluginLoadError, SchemaMergeConflictError, OSError, ValueError, KeyError) as exc:
        return {"decision": "deny", "reason": f"Cedar bundle load failed closed: {exc}"}

    start_ns = time.perf_counter_ns()
    base_ctx = dict(fsm_context) if fsm_context is not None else _default_fsm_ctx(repo_root, "")
    action, attrs, attr_err = _build_action_and_attrs(tool_name, args, GuardEnv(repo_root, plugins, cfg, base_ctx))
    if attr_err or action is None or attrs is None:
        return {"decision": "deny", "reason": attr_err or "Request rejected before Cedar evaluation."}
    if fsm_context is None and attrs.get("unit"):
        base_ctx = _default_fsm_ctx(repo_root, str(attrs["unit"]))

    try:
        extra_res, extra_ctx = _run_plugin_providers(
            plugins,
            {"tool_name": tool_name, "args": args, "rel_posix": attrs.get("rel_posix", ""), "unit": attrs.get("unit", ""), "repo_root": str(repo_root)},
            core_res_attrs,
            core_ctx_attrs,
            start_ns,
        )
    except (OSError, ValueError, TypeError, RuntimeError, KeyError, AttributeError) as exc:
        return {"decision": "deny", "reason": f"Plugin PreToolUse provider failed closed: {exc}"}

    attrs.update(extra_res)
    base_ctx.update(extra_ctx)
    if (deadline_err := _check_deadline(start_ns)) is not None:
        return deadline_err
    result = _run_auth(action, attrs, base_ctx, (policies, schema))
    return _check_deadline(start_ns) or result
