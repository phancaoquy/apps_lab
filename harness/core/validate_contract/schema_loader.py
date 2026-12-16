"""Dynamic Core + Plugin Draft 2020-12 schema loader and aadr_pipeline_contracts parity checker."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from harness.core.plugin_loader import Plugin, load_enabled_plugins

CORE_SCHEMAS_DIR = Path(__file__).resolve().parents[1] / "schemas"
STATE_RE = re.compile(r"\b(INIT|AADR0\d_[A-Z_0-9]+|CIRCUIT_OPEN|TAMPER_ABORT|DONE|ABORTED)\b")


def load_schema_registry(repo_root: Path, plugins: list[Plugin] | None = None) -> dict[str, dict[str, Any]]:
    """Load 12 Core schemas plus enabled plugins' schemas[] indexed by schema id."""
    root = repo_root.resolve()
    local_schemas = root / "harness" / "core" / "schemas"
    schemas_dir = local_schemas if (local_schemas / "registry.json").is_file() else CORE_SCHEMAS_DIR
    registry = json.loads((schemas_dir / "registry.json").read_text(encoding="utf-8"))
    loaded: dict[str, dict[str, Any]] = {}
    for entry in registry["schemas"]:
        schema = json.loads((schemas_dir / entry["path"]).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        loaded[str(entry["id"])] = schema
    if plugins is None:
        active = load_enabled_plugins(root) if (root / "harness" / "config.yaml").is_file() else []
    else:
        active = plugins
    for plugin in active:
        for rel in plugin.manifest.get("schemas", []):  # type: ignore[attr-defined]
            path = (plugin.plugin_dir / str(rel)).resolve()
            schema = json.loads(path.read_text(encoding="utf-8"))
            Draft202012Validator.check_schema(schema)
            sid = path.name.removesuffix(".v1.json").removesuffix(".json")
            loaded[sid] = schema
    return loaded


def validate_artifact(schema: dict[str, Any], payload: Any) -> list[str]:
    """Validate payload against Draft 2020-12 schema and return human-readable error strings."""
    validator = Draft202012Validator(schema)
    errs = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    return [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in errs]


def validate_pipeline_config(repo_root: Path) -> list[str]:
    """Validate harness/aadr_pipeline_contracts.yaml schema & 1-to-1 state parity with 03_orchestrator_fsm.mmd."""
    root = repo_root.resolve()
    cfg_path = root / "harness" / "aadr_pipeline_contracts.yaml"
    mmd_path = root / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd"
    if not cfg_path.is_file():
        return ["Missing harness/aadr_pipeline_contracts.yaml"]
    if not mmd_path.is_file():
        return ["Missing docs/05_workflows/agentic_arch/03_orchestrator_fsm.mmd"]
    schemas = load_schema_registry(root)
    data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    errors = validate_artifact(schemas["aadr_pipeline_contracts"], data)
    if errors:
        return errors
    diagram_states = set(STATE_RE.findall(mmd_path.read_text(encoding="utf-8"))) - {"ACTIVE_PIPELINE", "RESUME_ROUTER"}
    cfg_states = set(data.get("states", []))
    if cfg_states != diagram_states:
        missing = sorted(diagram_states - cfg_states)
        extra = sorted(cfg_states - diagram_states)
        errors.append(f"State parity mismatch vs 03_orchestrator_fsm.mmd (missing={missing}, extra={extra})")
    return errors
