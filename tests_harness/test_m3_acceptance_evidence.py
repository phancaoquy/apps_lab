"""M3 seal requires the eight-plugin profile, 18 schemas, and formal proofs."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness.checks import memory_lock

M3_PLUGINS = (
    "verifiers",
    "dev-pipeline",
    "ba-pipeline",
    "odoo-stack",
    "deploy-harden",
    "doc-pipeline",
    "desk-ui",
    "final-review",
)


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_m3_evidence_binds_eight_plugins_eighteen_schemas_and_verifiers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugins = [SimpleNamespace(plugin_id=pid) for pid in M3_PLUGINS]
    monkeypatch.setattr(
        "harness.core.plugin_loader.load_enabled_plugins",
        lambda _root: plugins,
    )
    monkeypatch.setattr(
        "harness.core.validate_contract.load_schema_registry",
        lambda _root, _plugins: {str(i): {} for i in range(18)},
    )
    monkeypatch.setattr(
        memory_lock,
        "_m2_arch_inputs",
        lambda _root, _plugins: {"input": "sha256:current"},
    )
    monkeypatch.setattr(
        memory_lock,
        "_m2_schema_hashes",
        lambda _root, _plugins: {"schema.json": "sha256:schema"},
    )
    run = tmp_path / ".harness/runs/M3"
    run.mkdir(parents=True)
    arch_inputs = memory_lock._m3_arch_inputs(tmp_path, plugins)
    fingerprint = memory_lock.canonical_sha256(arch_inputs)
    verifiers = []
    for pid in ("tla_tlc", "cedar_policy", "z3_smt"):
        result = run / f"{pid}.json"
        _write(
            result,
            {
                "plugin_id": pid,
                "status": "PROVED",
                "exit_code": 0,
                "arch_inputs_sha256": fingerprint,
            },
        )
        verifiers.append(
            {
                "plugin_id": pid,
                "path": result.relative_to(tmp_path).as_posix(),
                "status": "PROVED",
                "exit_code": 0,
                "sha256": memory_lock._sha256_file(result),
            }
        )
    bundle = {
        "schema_version": 1,
        "milestone": "M3",
        "formal_mode": "arch",
        "active_plugins": sorted(M3_PLUGINS),
        "schema_inventory": {
            "ids": sorted(str(i) for i in range(18)),
            "files": {"schema.json": "sha256:schema"},
        },
        "arch_inputs": arch_inputs,
        "arch_inputs_sha256": fingerprint,
        "verifiers": verifiers,
    }
    path = run / "m3_evidence.json"
    _write(path, bundle)

    validated = memory_lock.validate_m3_acceptance_evidence(tmp_path, path)
    assert validated["path"] == path.relative_to(tmp_path).as_posix()
    monkeypatch.setattr(
        memory_lock,
        "_m2_arch_inputs",
        lambda _root, _plugins: {"input": "sha256:changed"},
    )
    with pytest.raises(ValueError, match="formal input hashes"):
        memory_lock.validate_m3_acceptance_evidence(tmp_path, path)
    monkeypatch.setattr(
        memory_lock,
        "_m2_arch_inputs",
        lambda _root, _plugins: {"input": "sha256:current"},
    )
    bundle["active_plugins"] = sorted(M3_PLUGINS[:-1])
    _write(path, bundle)
    with pytest.raises(ValueError, match="eight-plugin"):
        memory_lock.validate_m3_acceptance_evidence(tmp_path, path)
    bundle["active_plugins"] = sorted(M3_PLUGINS)
    bundle["schema_inventory"]["ids"] = sorted(str(i) for i in range(17))
    _write(path, bundle)
    with pytest.raises(ValueError, match="18-schema"):
        memory_lock.validate_m3_acceptance_evidence(tmp_path, path)
    bundle["schema_inventory"]["ids"] = sorted(str(i) for i in range(18))
    bundle["verifiers"][0]["sha256"] = "0" * 64
    _write(path, bundle)
    with pytest.raises(ValueError, match="formal result mismatch"):
        memory_lock.validate_m3_acceptance_evidence(tmp_path, path)


def test_m3_rejects_missing_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugins = [SimpleNamespace(plugin_id=pid) for pid in M3_PLUGINS]
    monkeypatch.setattr(
        "harness.core.plugin_loader.load_enabled_plugins",
        lambda _root: plugins,
    )
    with pytest.raises(ValueError, match="requires validated --m3-evidence"):
        memory_lock.approve_artifact(tmp_path, "harness", approved_by="fixture")
    assert not (tmp_path / "HARNESS_LOCK.sha256").exists()


def test_m3_seal_requires_current_adr_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adr = tmp_path / "docs/03_adr/ADR-0013-t019-per-peer-oci-and-s3-plugins.md"
    adr.parent.mkdir(parents=True)
    adr.write_text("approved text\n", encoding="utf-8")
    rel = adr.relative_to(tmp_path).as_posix()
    record = {
        "artifact_type": "adr",
        "artifact_id": adr.stem,
        "files": {rel: memory_lock._sha256_file(adr)},
    }
    monkeypatch.setattr(
        memory_lock, "_check_approvals_ledger", lambda _root: ([], [record])
    )
    memory_lock._require_current_m3_adr(tmp_path)
    adr.write_text("changed text\n", encoding="utf-8")
    with pytest.raises(ValueError, match="current ADR-0013 approval"):
        memory_lock._require_current_m3_adr(tmp_path)
