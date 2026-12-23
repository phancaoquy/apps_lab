"""M2 and M3 formal/runtime acceptance evidence validation and trace binding."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from harness.checks.memory_lock_pkg._compat import ml
from harness.checks.memory_lock_pkg.common import (
    _latest_by_key,
    _rel_posix,
    _sha256_file,
)
from harness.state import canonical_sha256

M3_PLUGIN_IDS = frozenset({
    "verifiers",
    "dev-pipeline",
    "ba-pipeline",
    "odoo-stack",
    "deploy-harden",
    "paseo-slp",
    "doc-pipeline",
})
M3_MANIFEST = ".paseo-slp/s3-image-manifest.json"
M3_SOCKET_RECEIPT = ".harness/evidence/t019_ro_socket_probe.json"
M3_PEER_RECEIPT = ".harness/evidence/t019_live_edited_peer_ro_socket.json"
M3_BASE_DIGEST = "node@sha256:7d44e1134e45410e9d513b5b0ca605e0d5b2140eee40fcf77e85f3dded87e4ce"


def validate_m2_acceptance_evidence(repo_root: Path, evidence_path: Path) -> dict[str, Any]:
    """Validate formal verifier and complete trace evidence before an M2 human seal."""
    from harness.core import plugin_loader
    from harness.core.validate_contract import load_schema_registry

    facade = ml()
    root = repo_root.resolve()
    path = evidence_path if evidence_path.is_absolute() else root / evidence_path
    path = _m2_evidence_file(root, str(path))
    payload = json.loads(path.read_text(encoding="utf-8"))
    required_verifiers = {"tla_tlc", "cedar_policy", "z3_smt"}
    if not isinstance(payload, dict) or payload.get("schema_version") != 1 or payload.get("milestone") != "M2":
        raise ValueError("M2 evidence must use schema_version 1 and milestone M2.")
    if payload.get("formal_mode") != "arch" or payload.get("trace_mode") != "complete":
        raise ValueError("M2 evidence must record formal_mode=arch and trace_mode=complete.")
    plugins = plugin_loader.load_enabled_plugins(root)
    active = {plugin.plugin_id for plugin in plugins}
    if payload.get("active_plugins") != sorted(active):
        raise ValueError("M2 evidence active_plugins does not match enabled plugin manifests.")
    schemas = load_schema_registry(root, plugins)
    if len(schemas) != 17:
        raise ValueError("M2 acceptance requires exactly 17 active schemas.")
    schema_hashes = facade._m2_schema_hashes(root, plugins)
    if payload.get("schema_inventory") != {"ids": sorted(schemas), "files": schema_hashes}:
        raise ValueError("M2 evidence schema inventory does not match current schema files.")
    arch_inputs = facade._m2_arch_inputs(root, plugins)
    arch_inputs_sha = canonical_sha256(arch_inputs)
    if payload.get("arch_inputs") != arch_inputs or payload.get("arch_inputs_sha256") != arch_inputs_sha:
        raise ValueError("M2 formal input hashes do not match the current architecture inputs.")
    verifier_rows = payload.get("verifiers")
    if (
        not isinstance(verifier_rows, list)
        or len(verifier_rows) != len(required_verifiers)
        or {row.get("plugin_id") for row in verifier_rows if isinstance(row, dict)} != required_verifiers
    ):
        raise ValueError("M2 evidence must name each required formal verifier exactly once.")
    for row in verifier_rows:
        if not isinstance(row, dict) or row.get("status") != "PROVED" or row.get("exit_code") != 0:
            raise ValueError("M2 evidence contains a verifier result without PROVED exit 0.")
        result_path = _m2_evidence_file(root, row.get("path"))
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if result.get("plugin_id") != row["plugin_id"] or result.get("status") != "PROVED" or result.get("exit_code") != 0:
            raise ValueError(f"Invalid formal result for {row['plugin_id']}.")
        if result.get("arch_inputs_sha256") != arch_inputs_sha:
            raise ValueError(f"Formal input fingerprint mismatch for {row['plugin_id']}.")
        if _sha256_file(result_path) != row.get("sha256"):
            raise ValueError(f"Formal result digest mismatch for {row['plugin_id']}.")
    trace = facade.m2_public_trace_record(root, payload.get("trace_task_id"), arch_inputs_sha)
    if payload.get("traces") != [trace]:
        raise ValueError("Lifecycle trace or public CLI provenance digest mismatch.")
    return {
        "schema_version": 1,
        "bundle_sha256": _sha256_file(path),
        "arch_inputs_sha256": arch_inputs_sha,
        "schema_inventory_sha256": canonical_sha256(payload["schema_inventory"]),
        "path": path.relative_to(root).as_posix(),
    }


def _m3_runtime_receipts(root: Path) -> dict[str, str]:
    """Recheck the pinned worker and the two exact local S3 proof files."""
    paths = {rel: (root / rel).resolve() for rel in (M3_MANIFEST, M3_SOCKET_RECEIPT, M3_PEER_RECEIPT)}
    for rel, path in paths.items():
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError(f"M3 runtime receipt is missing or escapes the repo: {rel}")
    manifest = json.loads(paths[M3_MANIFEST].read_text(encoding="utf-8"))
    socket = json.loads(paths[M3_SOCKET_RECEIPT].read_text(encoding="utf-8"))
    peer = json.loads(paths[M3_PEER_RECEIPT].read_text(encoding="utf-8"))
    image_id = manifest.get("worker_image_id")
    if (
        not isinstance(image_id, str)
        or not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id)
        or manifest.get("base_repo_digest") != M3_BASE_DIGEST
        or manifest.get("worker_cli_spec") != "@openai/codex@0.155.1"
        or socket.get("image_id") != image_id
        or peer.get("worker_image_id") != image_id
    ):
        raise ValueError("M3 runtime receipts do not match the pinned worker image")
    if (
        socket.get("socket_bind_rw") is not False
        or any(socket.get(f"{name}_reply") != "ok" for name in ("llm.sock", "kernel.sock"))
        or any(socket.get(f"{name}_unlink_errno") != 30 for name in ("llm.sock", "kernel.sock"))
    ):
        raise ValueError("M3 socket receipt does not prove read-only listeners")
    unit = peer.get("target_unit")
    changed = peer.get("changed_files")
    if (
        peer.get("status") != "ACCEPTED"
        or peer.get("trusted_scoped_verify") != "PASS"
        or peer.get("credentials_mounted") is not False
        or not isinstance(unit, str)
        or not re.fullmatch(r"[a-z][a-z0-9_]*", unit)
        or not isinstance(changed, list)
        or len(changed) != 1
        or any(not isinstance(item, str) or not item.startswith(f"02_modules/custom/{unit}/") for item in changed)
    ):
        raise ValueError("M3 peer receipt does not prove scoped acceptance")
    source_raw = peer.get("source_path")
    if not isinstance(source_raw, str):
        raise ValueError("M3 accepted source path is missing")
    source = (root / source_raw).resolve()
    evidence_root = (root / ".harness/evidence").resolve()
    if (
        not source.is_relative_to(evidence_root)
        or not source.is_file()
        or not source.relative_to(root).as_posix().endswith("/" + changed[0])
    ):
        raise ValueError("M3 accepted source is outside evidence")
    if hashlib.sha256(source.read_bytes()).hexdigest() != peer.get("source_sha256"):
        raise ValueError("M3 accepted source hash changed")
    return {rel: _sha256_file(path) for rel, path in paths.items()}


def validate_m3_acceptance_evidence(repo_root: Path, evidence_path: Path) -> dict[str, Any]:
    """Validate seven-plugin formal proof and local OCI acceptance for an M3 human seal."""
    from harness.core import plugin_loader
    from harness.core.validate_contract import load_schema_registry

    facade = ml()
    root = repo_root.resolve()
    path = evidence_path if evidence_path.is_absolute() else root / evidence_path
    path = _m2_evidence_file(root, str(path))
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("schema_version") != 1 or payload.get("milestone") != "M3":
        raise ValueError("M3 evidence must use schema_version 1 and milestone M3.")
    if payload.get("formal_mode") != "arch":
        raise ValueError("M3 evidence must record formal_mode=arch.")
    plugins = plugin_loader.load_enabled_plugins(root)
    active = {plugin.plugin_id for plugin in plugins}
    if active != M3_PLUGIN_IDS or payload.get("active_plugins") != sorted(active):
        raise ValueError("M3 evidence requires the exact seven-plugin S3 profile.")
    schemas = load_schema_registry(root, plugins)
    if len(schemas) != 18 or payload.get("schema_inventory") != {"ids": sorted(schemas), "files": facade._m2_schema_hashes(root, plugins)}:
        raise ValueError("M3 evidence requires the exact 18-schema inventory.")
    arch_inputs = facade._m3_arch_inputs(root, plugins)
    fingerprint = canonical_sha256(arch_inputs)
    if payload.get("arch_inputs") != arch_inputs or payload.get("arch_inputs_sha256") != fingerprint:
        raise ValueError("M3 formal input hashes do not match current code")
    rows = payload.get("verifiers")
    required = {"tla_tlc", "cedar_policy", "z3_smt"}
    if not isinstance(rows, list) or len(rows) != 3 or {row.get("plugin_id") for row in rows if isinstance(row, dict)} != required:
        raise ValueError("M3 evidence must name all three formal verifiers")
    for row in rows:
        if not isinstance(row, dict) or row.get("status") != "PROVED" or row.get("exit_code") != 0:
            raise ValueError("M3 evidence contains a verifier without PROVED exit 0")
        result_path = _m2_evidence_file(root, row.get("path"))
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if (
            result.get("plugin_id") != row["plugin_id"]
            or result.get("status") != "PROVED"
            or result.get("exit_code") != 0
            or result.get("arch_inputs_sha256") != fingerprint
            or _sha256_file(result_path) != row.get("sha256")
        ):
            raise ValueError(f"M3 formal result mismatch for {row['plugin_id']}")
    if payload.get("runtime_receipts") != facade._m3_runtime_receipts(root):
        raise ValueError("M3 runtime receipts do not match current proof files")
    return {
        "schema_version": 1,
        "bundle_sha256": _sha256_file(path),
        "arch_inputs_sha256": fingerprint,
        "schema_inventory_sha256": canonical_sha256(payload["schema_inventory"]),
        "runtime_receipts_sha256": canonical_sha256(payload["runtime_receipts"]),
        "path": path.relative_to(root).as_posix(),
    }


def _m3_arch_inputs(root: Path, plugins: list[Any]) -> dict[str, str]:
    """Bind the OCI image recipe in addition to the M2 architecture sources."""
    inputs = ml()._m2_arch_inputs(root, plugins)
    dockerfile = root / "harness/plugins/paseo-slp/worker/Dockerfile"
    if not dockerfile.is_file():
        raise ValueError("M3 worker Dockerfile is missing")
    inputs[_rel_posix(dockerfile, root)] = _sha256_file(dockerfile)
    return dict(sorted(inputs.items()))


def _require_current_m3_adr(root: Path) -> None:
    """Do not seal the S3 profile against an outdated ADR approval."""
    violations, records = ml()._check_approvals_ledger(root)
    if violations:
        raise ValueError("M3 seal requires an intact approval ledger")
    adr = root / "docs/03_adr/ADR-0013-t019-per-peer-oci-and-s3-plugins.md"
    rel = _rel_posix(adr, root)
    record = _latest_by_key(records).get(("adr", adr.stem))
    if not adr.is_file() or record is None or record.get("files", {}).get(rel) != _sha256_file(adr):
        raise ValueError("M3 seal requires current ADR-0013 approval")


def m2_trace_checkpoint(root: Path, task_id: str) -> tuple[Path, dict[str, Any] | None]:
    """Get the optional public CLI checkpoint for a task in the shared state store."""
    from harness.core.fsm.store import resolve_harness_dir

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", task_id):
        raise ValueError("Invalid public CLI task ID.")
    runs_root = (resolve_harness_dir(root) / "runs").resolve()
    path = runs_root / task_id / "public_cli_trace.json"
    if path.resolve() != path:
        raise ValueError("Public CLI checkpoint must live directly in its task run directory.")
    checkpoint = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    if checkpoint is not None and not isinstance(checkpoint, dict):
        raise ValueError("Public CLI checkpoint must be a JSON object.")
    return path, checkpoint


def m2_public_trace_record(root: Path, task_id: Any, arch_inputs_sha: str) -> dict[str, str]:
    """Bind the selected task's complete trace to its CLI checkpoints and SQLite transitions."""
    from harness.core.fsm.store import StateStore, resolve_harness_dir
    from harness.plugins.verifiers.tla_tlc.trace_validator import validate_trace

    if not isinstance(task_id, str):
        raise ValueError("M2 evidence must name a public CLI trace task.")
    checkpoint_path, checkpoint = m2_trace_checkpoint(root, task_id)
    if (
        not checkpoint
        or checkpoint.get("task_id") != task_id
        or checkpoint.get("arch_inputs_sha256") != arch_inputs_sha
    ):
        raise ValueError("Missing public CLI trace provenance for the current candidate.")
    if not (resolve_harness_dir(root) / "fsm_state.sqlite3").is_file():
        raise ValueError("The public CLI trace's SQLite state store is missing.")
    store = StateStore.from_repo(root)
    task = store.get_task(task_id)
    if not task or task["state"] != "DONE":
        raise ValueError("M2 evidence requires a completed public CLI task.")
    trace_path = checkpoint_path.with_name("fsm_trace.jsonl")
    if trace_path.resolve() != trace_path:
        raise ValueError("Public CLI trace must live directly in its task run directory.")
    errors = validate_trace(trace_path, root, complete=True)
    if errors:
        raise ValueError("Invalid complete lifecycle trace: " + "; ".join(errors))
    transitions = store.list_transitions(task_id)
    expected = [
        {
            "task_id": row["task_id"],
            "from_state": row["from_state"],
            "to_state": row["to_state"],
            "exit_code": row["exit_code"],
            "guard_snapshot": json.loads(row["guard_snapshot_json"]),
        }
        for row in transitions
    ]
    actual = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if actual != expected or checkpoint.get("transition_count") != len(expected):
        raise ValueError("Lifecycle trace does not match witnessed public CLI transitions.")
    return {
        "path": _rel_posix(trace_path, root),
        "sha256": _sha256_file(trace_path),
        "cli_checkpoint_sha256": _sha256_file(checkpoint_path),
    }


def _m2_schema_hashes(root: Path, plugins: list[Any]) -> dict[str, str]:
    files: dict[str, str] = {}
    for plugin in plugins:
        for raw in plugin.manifest.get("schemas", []):
            path = (plugin.plugin_dir / str(raw)).resolve()
            files[_rel_posix(path, root)] = _sha256_file(path)
    core = root / "harness" / "core" / "schemas"
    for path in sorted(core.glob("*.json")):
        files[_rel_posix(path, root)] = _sha256_file(path)
    return dict(sorted(files.items()))


def _m2_arch_inputs(root: Path, plugins: list[Any]) -> dict[str, str]:
    files: set[Path] = {
        root / "harness" / "config.yaml",
        root / "harness" / "aadr_pipeline_contracts.yaml",
        root / ".agents" / "hooks.json",
        root / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd",
    }
    for path in (root / "harness" / "core" / "policies").rglob("*"):
        if path.is_file():
            files.add(path)
    code_root = root / "harness"
    files.update(code_root.glob("*.py"))
    for scope in ("cli_pkg", "core", "checks", "hooks"):
        files.update((code_root / scope).rglob("*.py"))
    for plugin in plugins:
        files.update(plugin.plugin_dir.rglob("*.py"))
        for field in ("schemas", "policies", "cedar_schemas", "cedar_vectors", "arch_constraints"):
            for raw in plugin.manifest.get(field, []):
                path = (plugin.plugin_dir / str(raw)).resolve()
                if path.is_file():
                    files.add(path)
        files.add(plugin.plugin_dir / "plugin.json")
        for verifier in plugin.manifest.get("verifiers", []):
            for raw in verifier.get("arch_inputs", []) if isinstance(verifier, dict) else []:
                path = root / str(raw)
                if path.is_file():
                    files.add(path)
        if plugin.plugin_id == "verifiers":
            files.update(path for path in plugin.plugin_dir.rglob("*") if path.is_file() and path.suffix in {".py", ".tla", ".cfg"})
    return {
        _rel_posix(path, root): _sha256_file(path)
        for path in sorted(files)
        if path.is_file()
    }


def _m2_evidence_file(root: Path, raw_path: Any) -> Path:
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError("M2 evidence file path is missing.")
    path = (root / raw_path).resolve()
    from harness.core.fsm.store import resolve_harness_dir

    runs_root = (resolve_harness_dir(root) / "runs").resolve()
    if not path.is_relative_to(runs_root) or not path.is_file():
        raise ValueError("M2 evidence files must exist under .harness/runs/.")
    return path
