"""M3 seal requires the S3 profile, formal proofs, and live OCI receipts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness.checks import memory_lock

M3_PLUGINS = (
    "verifiers", "dev-pipeline", "ba-pipeline", "odoo-stack",
    "deploy-harden", "paseo-slp", "doc-pipeline",
)
IMAGE_ID = "sha256:" + "a" * 64


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _runtime_files(root: Path) -> dict[str, str]:
    dockerfile = root / "harness/plugins/paseo-slp/worker/Dockerfile"
    dockerfile.parent.mkdir(parents=True, exist_ok=True)
    dockerfile.write_text("FROM node@sha256:fixture\n", encoding="utf-8")
    manifest = root / ".paseo-slp/s3-image-manifest.json"
    socket = root / ".harness/evidence/t019_ro_socket_probe.json"
    accepted = root / ".harness/evidence/t019_live_edited_peer_ro_socket.json"
    source = root / ".harness/evidence/t019_accepted_gm_account_ro_socket/02_modules/custom/gm_account/a.py"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("x = 1\n", encoding="utf-8")
    _write(manifest, {"schema_version": 1, "base_repo_digest": memory_lock.M3_BASE_DIGEST, "worker_image_id": IMAGE_ID, "worker_cli_spec": "@openai/codex@0.155.1"})
    _write(socket, {"image_id": IMAGE_ID, "socket_bind_rw": False, "llm.sock_reply": "ok", "kernel.sock_reply": "ok", "llm.sock_unlink_errno": 30, "kernel.sock_unlink_errno": 30})
    _write(accepted, {"status": "ACCEPTED", "task_id": "T-019", "target_unit": "gm_account", "worker_image_id": IMAGE_ID, "trusted_scoped_verify": "PASS", "credentials_mounted": False, "changed_files": ["02_modules/custom/gm_account/a.py"], "source_path": source.relative_to(root).as_posix(), "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest()})
    return {p.relative_to(root).as_posix(): memory_lock._sha256_file(p) for p in (manifest, socket, accepted)}


def test_m3_evidence_binds_seven_plugins_eighteen_schemas_and_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    plugins = [SimpleNamespace(plugin_id=pid) for pid in M3_PLUGINS]
    monkeypatch.setattr("harness.core.plugin_loader.load_enabled_plugins", lambda _root: plugins)
    monkeypatch.setattr("harness.core.validate_contract.load_schema_registry", lambda _root, _plugins: {str(i): {} for i in range(18)})
    monkeypatch.setattr(memory_lock, "_m2_arch_inputs", lambda _root, _plugins: {"input": "sha256:current"})
    monkeypatch.setattr(memory_lock, "_m2_schema_hashes", lambda _root, _plugins: {"schema.json": "sha256:schema"})
    runtime = _runtime_files(tmp_path)
    run = tmp_path / ".harness/runs/M3"
    run.mkdir(parents=True)
    arch_inputs = memory_lock._m3_arch_inputs(tmp_path, plugins)
    fingerprint = memory_lock.canonical_sha256(arch_inputs)
    verifiers = []
    for pid in ("tla_tlc", "cedar_policy", "z3_smt"):
        result = run / f"{pid}.json"
        _write(result, {"plugin_id": pid, "status": "PROVED", "exit_code": 0, "arch_inputs_sha256": fingerprint})
        verifiers.append({"plugin_id": pid, "path": result.relative_to(tmp_path).as_posix(), "status": "PROVED", "exit_code": 0, "sha256": memory_lock._sha256_file(result)})
    bundle = {"schema_version": 1, "milestone": "M3", "formal_mode": "arch", "active_plugins": sorted(M3_PLUGINS), "schema_inventory": {"ids": sorted(str(i) for i in range(18)), "files": {"schema.json": "sha256:schema"}}, "arch_inputs": arch_inputs, "arch_inputs_sha256": fingerprint, "verifiers": verifiers, "runtime_receipts": runtime}
    path = run / "m3_evidence.json"
    _write(path, bundle)

    assert memory_lock.validate_m3_acceptance_evidence(tmp_path, path)["path"] == path.relative_to(tmp_path).as_posix()
    dockerfile = tmp_path / "harness/plugins/paseo-slp/worker/Dockerfile"
    dockerfile.write_text("FROM changed\n", encoding="utf-8")
    with pytest.raises(ValueError, match="formal input hashes"):
        memory_lock.validate_m3_acceptance_evidence(tmp_path, path)
    dockerfile.write_text("FROM node@sha256:fixture\n", encoding="utf-8")
    bundle["runtime_receipts"] = {**runtime, ".harness/evidence/t019_ro_socket_probe.json": "0" * 64}
    _write(path, bundle)
    with pytest.raises(ValueError, match="runtime receipts"):
        memory_lock.validate_m3_acceptance_evidence(tmp_path, path)
    bundle["runtime_receipts"] = runtime
    bundle["active_plugins"] = sorted(M3_PLUGINS[:-1])
    _write(path, bundle)
    with pytest.raises(ValueError, match="seven-plugin"):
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


def test_m3_rejects_replayed_worker_image_and_missing_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    plugins = [SimpleNamespace(plugin_id=pid) for pid in M3_PLUGINS]
    monkeypatch.setattr("harness.core.plugin_loader.load_enabled_plugins", lambda _root: plugins)
    with pytest.raises(ValueError, match="requires validated --m3-evidence"):
        memory_lock.approve_artifact(tmp_path, "harness", approved_by="fixture")
    assert not (tmp_path / "HARNESS_LOCK.sha256").exists()
    _runtime_files(tmp_path)
    socket = tmp_path / ".harness/evidence/t019_ro_socket_probe.json"
    data = json.loads(socket.read_text(encoding="utf-8"))
    data["image_id"] = "sha256:" + "b" * 64
    _write(socket, data)
    with pytest.raises(ValueError, match="worker image"):
        memory_lock._m3_runtime_receipts(tmp_path)
    _runtime_files(tmp_path)
    data = json.loads(socket.read_text(encoding="utf-8"))
    data["llm.sock_unlink_errno"] = 0
    _write(socket, data)
    with pytest.raises(ValueError, match="read-only listeners"):
        memory_lock._m3_runtime_receipts(tmp_path)
    _runtime_files(tmp_path)
    unrelated = tmp_path / ".harness/evidence/unrelated.py"
    unrelated.write_text("x = 1\n", encoding="utf-8")
    accepted = tmp_path / ".harness/evidence/t019_live_edited_peer_ro_socket.json"
    data = json.loads(accepted.read_text(encoding="utf-8"))
    data["source_path"] = unrelated.relative_to(tmp_path).as_posix()
    _write(accepted, data)
    with pytest.raises(ValueError, match="accepted source"):
        memory_lock._m3_runtime_receipts(tmp_path)


def test_m3_seal_requires_current_adr_approval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    adr = tmp_path / "docs/03_adr/ADR-0013-t019-per-peer-oci-and-s3-plugins.md"
    adr.parent.mkdir(parents=True)
    adr.write_text("approved text\n", encoding="utf-8")
    rel = adr.relative_to(tmp_path).as_posix()
    record = {"artifact_type": "adr", "artifact_id": adr.stem, "files": {rel: memory_lock._sha256_file(adr)}}
    monkeypatch.setattr(memory_lock, "_check_approvals_ledger", lambda _root: ([], [record]))
    memory_lock._require_current_m3_adr(tmp_path)
    adr.write_text("changed text\n", encoding="utf-8")
    with pytest.raises(ValueError, match="current ADR-0013 approval"):
        memory_lock._require_current_m3_adr(tmp_path)
