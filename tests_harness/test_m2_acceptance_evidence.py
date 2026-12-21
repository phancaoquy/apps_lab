"""M2 acceptance binds formal results, schema inventory, and complete trace evidence."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness.checks import memory_lock
from harness.core.fsm.store import StateStore, Transition


def test_m2_evidence_revalidates_formal_hashes_and_complete_trace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / ".harness" / "runs" / "M2"
    run_dir.mkdir(parents=True)
    plugin_ids = ["verifiers", "dev-pipeline", "ba-pipeline", "odoo-stack", "deploy-harden"]
    plugins = [SimpleNamespace(plugin_id=plugin_id) for plugin_id in plugin_ids]
    monkeypatch.setattr("harness.core.plugin_loader.load_enabled_plugins", lambda _root: plugins)
    monkeypatch.setattr("harness.core.validate_contract.load_schema_registry", lambda _root, _plugins: {str(i): {} for i in range(17)})
    monkeypatch.setattr("harness.checks.memory_lock._m2_arch_inputs", lambda _root, _plugins: {"input": "sha256:input"})
    monkeypatch.setattr("harness.checks.memory_lock._m2_schema_hashes", lambda _root, _plugins: {"schema.json": "sha256:schema"})
    monkeypatch.setattr(
        "harness.plugins.verifiers.tla_tlc.trace_validator.validate_trace",
        lambda _path, _root, *, complete: [] if complete else ["complete required"],
    )

    verifiers = []
    for plugin_id in ("tla_tlc", "cedar_policy", "z3_smt"):
        result_path = run_dir / f"{plugin_id}.json"
        result_path.write_text(json.dumps({
            "plugin_id": plugin_id,
            "status": "PROVED",
            "exit_code": 0,
            "arch_inputs_sha256": memory_lock.canonical_sha256({"input": "sha256:input"}),
        }), encoding="utf-8")
        verifiers.append({
            "plugin_id": plugin_id,
            "path": result_path.relative_to(tmp_path).as_posix(),
            "status": "PROVED",
            "exit_code": 0,
            "sha256": memory_lock._sha256_file(result_path),
        })
    trace_path = run_dir / "fsm_trace.jsonl"
    store = StateStore.from_repo(tmp_path)
    store.create_task(task_id="M2", target_unit="fixture")
    store.advance_task("M2", Transition("INIT", "DONE", 0))
    trace_row = {
        "task_id": "M2", "from_state": "INIT", "to_state": "DONE",
        "exit_code": 0, "guard_snapshot": {},
    }
    trace_path.write_text(json.dumps(trace_row) + "\n", encoding="utf-8")
    checkpoint = run_dir / "public_cli_trace.json"
    checkpoint.write_text(json.dumps({
        "task_id": "M2", "transition_count": 1,
        "arch_inputs_sha256": memory_lock.canonical_sha256({"input": "sha256:input"}),
    }), encoding="utf-8")
    bundle_path = run_dir / "m2_evidence.json"
    bundle = {
        "schema_version": 1,
        "milestone": "M2",
        "formal_mode": "arch",
        "trace_mode": "complete",
        "trace_task_id": "M2",
        "arch_inputs": {"input": "sha256:input"},
        "arch_inputs_sha256": memory_lock.canonical_sha256({"input": "sha256:input"}),
        "active_plugins": sorted(plugin_ids),
        "schema_inventory": {"ids": sorted(str(i) for i in range(17)), "files": {"schema.json": "sha256:schema"}},
        "verifiers": verifiers,
        "traces": [{
            "path": trace_path.relative_to(tmp_path).as_posix(),
            "sha256": memory_lock._sha256_file(trace_path),
            "cli_checkpoint_sha256": memory_lock._sha256_file(checkpoint),
        }],
    }
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")

    accepted = memory_lock.validate_m2_acceptance_evidence(tmp_path, bundle_path)
    assert accepted["schema_version"] == 1
    assert accepted["path"] == bundle_path.relative_to(tmp_path).as_posix()

    trace_path.write_text(json.dumps({**trace_row, "exit_code": 10}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="does not match witnessed"):
        memory_lock.validate_m2_acceptance_evidence(tmp_path, bundle_path)
    trace_path.write_text(json.dumps(trace_row) + "\n", encoding="utf-8")

    bundle["trace_task_id"] = "another-task"
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
    with pytest.raises(ValueError, match="Missing public CLI trace provenance"):
        memory_lock.validate_m2_acceptance_evidence(tmp_path, bundle_path)
    bundle["trace_task_id"] = "M2"
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")

    monkeypatch.setattr(
        "harness.checks.memory_lock._m2_arch_inputs",
        lambda _root, _plugins: {"input": "sha256:changed"},
    )
    with pytest.raises(ValueError, match="formal input hashes"):
        memory_lock.validate_m2_acceptance_evidence(tmp_path, bundle_path)
    monkeypatch.setattr(
        "harness.checks.memory_lock._m2_arch_inputs",
        lambda _root, _plugins: {"input": "sha256:input"},
    )

    bundle["trace_mode"] = "partial"
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
    with pytest.raises(ValueError, match="trace_mode=complete"):
        memory_lock.validate_m2_acceptance_evidence(tmp_path, bundle_path)


def test_m2_profile_requires_evidence_before_writing_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    plugin_ids = ("verifiers", "dev-pipeline", "ba-pipeline", "odoo-stack", "deploy-harden")
    monkeypatch.setattr(
        "harness.core.plugin_loader.load_enabled_plugins",
        lambda _root: [SimpleNamespace(plugin_id=plugin_id) for plugin_id in plugin_ids],
    )
    with pytest.raises(ValueError, match="requires validated --m2-evidence"):
        memory_lock.approve_artifact(tmp_path, "harness", approved_by="fixture")
    assert not (tmp_path / "HARNESS_LOCK.sha256").exists()
