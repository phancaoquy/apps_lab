"""T-000 Foundation proofs: Core schema registry, plugin loader (PLUG-001/002), contracts YAML, task next --json."""

from __future__ import annotations

import argparse
import ast
import json
import re
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator

from harness.cli import main as cli_main
from harness.core import plugin_loader as pl

REPO_ROOT = Path(__file__).resolve().parents[1]
CORE_SCHEMAS = REPO_ROOT / "harness" / "core" / "schemas"
CORE_IDS = (
    "plugin", "decisions", "dep_manifest", "static_gate", "aadr_pipeline_contracts", "proof_state",
    "review_decision", "module_releases", "deploy_receipt", "ac_contract", "approval_lock", "qa_review",
)
VALID_PLUGIN = {"schema_version": 1, "id": "alpha", "version": "1.0.0", "kind": "execution"}


def _write_plugin(root: Path, manifest: dict[str, object], files: tuple[str, ...] = ()) -> Path:
    """Create plugins_root/<id>/plugin.json plus empty declared files."""
    plugin_dir = root / str(manifest["id"])
    plugin_dir.mkdir(parents=True, exist_ok=True)
    (plugin_dir / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    for rel in files:
        target = plugin_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("def run(context):\n    return None\n", encoding="utf-8")
    return plugin_dir


def _rules(root: Path, ids: list[str]) -> set[str]:
    """Return PLUG rule IDs raised when loading the given plugin IDs from root."""
    return {v.rule_id for v in pl.load_plugins(root, ids).violations}


def _hook(event: str, entry: str = "scripts/h.py:run", priority: int = 10) -> dict[str, object]:
    return {"event": event, "entrypoint": entry, "priority": priority, "timeout_ms": 5000}


def test_registry_lists_12_core_schemas_valid_draft_2020_12() -> None:
    """AADR-09:AC-01: 12 Core schemas indexed in registry.json, each a closed Draft 2020-12 schema."""
    registry = json.loads((CORE_SCHEMAS / "registry.json").read_text(encoding="utf-8"))
    entries = registry["schemas"]
    assert [e["id"] for e in entries] == list(CORE_IDS)
    for entry in entries:
        schema = json.loads((CORE_SCHEMAS / entry["path"]).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema", entry["id"]
        assert schema.get("additionalProperties") is False or "oneOf" in schema, entry["id"]


def test_enabled_verifiers_plugin_is_valid_and_registers_13_schemas() -> None:
    """AADR-09:AC-01 / AADR-07:AC-01: verifiers manifest passes plugin.v1.json; 12 Core + 1 plugin schemas."""
    plugins = pl.load_enabled_plugins(REPO_ROOT)
    verifiers = next(p for p in plugins if p.plugin_id == "verifiers")
    manifest = verifiers.manifest
    assert manifest["kind"] == "verifier" and manifest["requires_stage2"] is False
    assert [v["id"] for v in manifest["verifiers"]] == ["tla_tlc", "cedar_policy", "z3_smt"]
    assert all(v["enabled"] for v in manifest["verifiers"])
    schemas = pl.registered_schemas(REPO_ROOT, [verifiers])
    assert len(schemas) == 13 and all(p.is_file() for p in schemas)
    result_schema = json.loads(schemas[-1].read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(result_schema)
    ok = {"schema_version": 1, "task_id": "T-1", "plugin_id": "tla_tlc", "status": "PROVED", "exit_code": 0, "active_goal": None}
    assert not list(Draft202012Validator(result_schema).iter_errors(ok))
    long_goal = {**ok, "status": "FAIL", "exit_code": 1, "active_goal": "x" * 901}
    assert list(Draft202012Validator(result_schema).iter_errors(long_goal))


def test_plug001_manifest_and_path_violations(tmp_path: Path) -> None:
    """PLUG-001: invalid manifest, missing timeout, escaping/missing entrypoint, bad globs, missing declared paths."""
    _write_plugin(tmp_path, VALID_PLUGIN)
    assert _rules(tmp_path, ["alpha"]) == set()
    _write_plugin(tmp_path, {**VALID_PLUGIN, "id": "bad1", "unknown_field": 1})
    no_timeout = {"event": "EndOfTask", "entrypoint": "scripts/h.py:run", "priority": 10}
    _write_plugin(tmp_path, {**VALID_PLUGIN, "id": "bad2", "hook_handlers": [no_timeout]}, ("scripts/h.py",))
    _write_plugin(tmp_path, {**VALID_PLUGIN, "id": "bad3", "hook_handlers": [_hook("EndOfTask", "../x.py:run")]})
    _write_plugin(tmp_path, {**VALID_PLUGIN, "id": "bad4", "hook_handlers": [_hook("EndOfTask")]})
    _write_plugin(tmp_path, {**VALID_PLUGIN, "id": "bad5", "run_feedback_globs": ["../x.json"]})
    _write_plugin(tmp_path, {**VALID_PLUGIN, "id": "bad6", "run_feedback_globs": ["fsm_trace.jsonl"]})
    _write_plugin(tmp_path, {**VALID_PLUGIN, "id": "bad7", "skills": ["skills/missing/SKILL.md"]})
    for bad in ("bad1", "bad2", "bad3", "bad4", "bad5", "bad6", "bad7"):
        assert _rules(tmp_path, [bad]) == {"PLUG-001"}, bad


def test_plug001_cross_plugin_registration_rules(tmp_path: Path) -> None:
    """PLUG-001: >1 AADR-07/08, AADR-08 without ReleaseValidate, duplicate CLI/approve targets, core collisions, ordering."""
    files = ("scripts/h.py",)
    for pid in ("p1", "p2"):
        _write_plugin(tmp_path, {**VALID_PLUGIN, "id": pid, "hook_handlers": [_hook("AADR-07")]}, files)
    assert _rules(tmp_path, ["p1", "p2"]) == {"PLUG-001"}
    _write_plugin(tmp_path, {**VALID_PLUGIN, "id": "rel", "hook_handlers": [_hook("AADR-08")]}, files)
    assert _rules(tmp_path, ["rel"]) == {"PLUG-001"}
    ok = {**VALID_PLUGIN, "id": "rel2", "hook_handlers": [_hook("AADR-08"), _hook("ReleaseValidate")]}
    _write_plugin(tmp_path, ok, files)
    assert _rules(tmp_path, ["rel2"]) == set()
    cli = {"subcommand": "dup", "entrypoint": "scripts/h.py:run", "description": "d"}
    for pid in ("c1", "c2"):
        _write_plugin(tmp_path, {**VALID_PLUGIN, "id": pid, "cli_commands": [cli]}, files)
    assert _rules(tmp_path, ["c1", "c2"]) == {"PLUG-001"}
    result = pl.load_plugins(tmp_path, ["c1"], core_commands=frozenset({"dup"}))
    assert {v.rule_id for v in result.violations} == {"PLUG-001"}
    approve = {"target": "design", "entrypoint": "scripts/h.py:run", "description": "d"}
    for pid in ("a1", "a2"):
        _write_plugin(tmp_path, {**VALID_PLUGIN, "id": pid, "approve_targets": [approve]}, files)
    assert _rules(tmp_path, ["a1", "a2"]) == {"PLUG-001"}
    _write_plugin(tmp_path, {**VALID_PLUGIN, "id": "core_t", "approve_targets": [{**approve, "target": "spec"}]}, files)
    assert _rules(tmp_path, ["core_t"]) == {"PLUG-001"}


def test_plug001_dependent_must_not_sort_ahead_of_dependency(tmp_path: Path) -> None:
    """PLUG-001: depends_on target must sort first under (priority, plugin_id) on a shared event."""
    files = ("scripts/h.py",)
    _write_plugin(tmp_path, {**VALID_PLUGIN, "id": "base", "hook_handlers": [_hook("EndOfTask", priority=20)]}, files)
    ahead = {**VALID_PLUGIN, "id": "dep", "depends_on": ["base"], "hook_handlers": [_hook("EndOfTask", priority=10)]}
    _write_plugin(tmp_path, ahead, files)
    assert _rules(tmp_path, ["base", "dep"]) == {"PLUG-001"}
    behind = {**ahead, "hook_handlers": [_hook("EndOfTask", priority=30)]}
    _write_plugin(tmp_path, behind, files)
    assert _rules(tmp_path, ["base", "dep"]) == set()
    handlers = pl.ordered_handlers(pl.load_plugins(tmp_path, ["base", "dep"]).plugins, "EndOfTask")
    assert [h.plugin_id for h in handlers] == ["base", "dep"]


def test_plug002_cycles_and_forbidden_imports(tmp_path: Path) -> None:
    """PLUG-002: circular depends_on, cross-plugin imports, and Core/hook imports of plugins or odoo."""
    _write_plugin(tmp_path, {**VALID_PLUGIN, "id": "cyc-x", "depends_on": ["cyc-y"]})
    _write_plugin(tmp_path, {**VALID_PLUGIN, "id": "cyc-y", "depends_on": ["cyc-x"]})
    assert "PLUG-002" in _rules(tmp_path, ["cyc-x", "cyc-y"])
    x_dir = _write_plugin(tmp_path, {**VALID_PLUGIN, "id": "imp"})
    (x_dir / "mod.py").write_text("from harness.plugins.other import thing\n", encoding="utf-8")
    assert "PLUG-002" in _rules(tmp_path, ["imp"])
    fake_repo = tmp_path / "repo"
    (fake_repo / "harness" / "core").mkdir(parents=True)
    (fake_repo / "harness" / "hooks").mkdir(parents=True)
    (fake_repo / "harness" / "core" / "a.py").write_text("import odoo.models\n", encoding="utf-8")
    (fake_repo / "harness" / "hooks" / "b.py").write_text("from harness.plugins.verifiers import x\n", encoding="utf-8")
    (fake_repo / "harness" / "core" / "ok.py").write_text("import json\n", encoding="utf-8")
    found = pl.scan_core_imports(fake_repo)
    assert {v.rule_id for v in found} == {"PLUG-002"} and len(found) == 2


def test_real_core_and_hooks_have_zero_stack_imports() -> None:
    """PLUG-002 on the real tree: harness/core and harness/hooks import no harness.plugins or odoo."""
    assert pl.scan_core_imports(REPO_ROOT) == []
    for py in (REPO_ROOT / "harness" / "core").rglob("*.py"):
        for node in ast.walk(ast.parse(py.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            names += [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            assert not any(n == "odoo" or n.startswith(("odoo.", "harness.plugins")) for n in names), py


def test_contracts_yaml_validates_and_states_match_fsm_diagram() -> None:
    """AADR-07:AC-11 (T-000 slice): contracts YAML passes its schema; state names match 03_orchestrator_fsm.mmd."""
    contracts = yaml.safe_load((REPO_ROOT / "harness" / "aadr_pipeline_contracts.yaml").read_text(encoding="utf-8"))
    schema = json.loads((CORE_SCHEMAS / "aadr_pipeline_contracts.v1.json").read_text(encoding="utf-8"))
    assert not list(Draft202012Validator(schema).iter_errors(contracts))
    mmd = (REPO_ROOT / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd").read_text(encoding="utf-8")
    pattern = r"\b(INIT|AADR0\d_[A-Z_0-9]+|CIRCUIT_OPEN|TAMPER_ABORT|DONE|ABORTED)\b"
    diagram_states = set(re.findall(pattern, mmd)) - {"ACTIVE_PIPELINE", "RESUME_ROUTER"}
    assert set(contracts["states"]) == diagram_states and len(contracts["states"]) == 14
    bad = {**contracts, "states": [*contracts["states"], "BOGUS"]}
    assert list(Draft202012Validator(schema).iter_errors(bad))


def test_task_next_json_is_deterministic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """AADR-09:AC-03: `task next --json` emits sort_keys JSON with in_progress and ready lists."""
    (tmp_path / "harness").mkdir()
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    tasks_dir = tmp_path / "docs" / "06_project"
    tasks_dir.mkdir(parents=True)
    rows = [
        {"id": "T-002", "title": "b", "status": "todo", "blocked_by": ["T-001"], "module": None, "ac_ids": []},
        {"id": "T-001", "title": "a", "status": "done", "blocked_by": [], "module": None, "ac_ids": []},
        {"id": "T-003", "title": "c", "status": "todo", "blocked_by": ["T-001"], "module": None, "ac_ids": []},
        {"id": "T-004", "title": "d", "status": "in_progress", "blocked_by": [], "module": None, "ac_ids": []},
    ]
    (tasks_dir / "tasks.json").write_text(json.dumps({"tasks": rows}), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    outputs = []
    for _ in range(2):
        assert cli_main(["task", "next", "--json"]) == 0
        outputs.append(capsys.readouterr().out)
    assert outputs[0] == outputs[1]
    payload = json.loads(outputs[0])
    assert [t["id"] for t in payload["ready"]] == ["T-002", "T-003"]
    assert [t["id"] for t in payload["in_progress"]] == ["T-004"]
    assert outputs[0].strip() == json.dumps(payload, indent=2, sort_keys=True)


def test_dynamic_plugin_cli_mounting_and_invocation(tmp_path: Path) -> None:
    """AADR-09: mount_cli_commands registers plugin cli_commands[] and invokes contained entrypoints."""
    manifest = {
        **VALID_PLUGIN,
        "id": "demo-cli",
        "cli_commands": [{"subcommand": "hello", "entrypoint": "scripts/cmd.py:cli_main", "description": "Demo CLI"}],
    }
    pdir = _write_plugin(tmp_path, manifest)
    (pdir / "scripts").mkdir(parents=True, exist_ok=True)
    (pdir / "scripts" / "cmd.py").write_text(
        "def cli_main(argv):\n    return 7 if argv == ['--name', 'world'] else 1\n",
        encoding="utf-8",
    )
    loaded = pl.load_plugins(tmp_path, ["demo-cli"])
    assert loaded.violations == []
    parser = argparse.ArgumentParser(prog="odoo-harness")
    sub = parser.add_subparsers(dest="cmd", required=True)
    assert pl.mount_cli_commands(sub, loaded.plugins) == ["hello"]
    args, extras = parser.parse_known_args(["hello", "--name", "world"])
    args.plugin_args = extras
    assert args.func(args) == 7
