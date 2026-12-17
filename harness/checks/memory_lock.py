"""Long-Term Memory Integrity, Deduplication, and Human Approval Ledger."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from harness.checks.ac_lint import check_ac_quality
from harness.checks.ba_diagram_gate import (
    LOCK_FILENAME,
    check_ba_gate,
    check_open_questions,
    collect_lock_targets,
    detect_spec_kind,
)
from harness.checks.freeze_lock import (
    FROZEN_FILES,
    FROZEN_PREFIXES,
    sha256_file_normalized,
)
from harness.checks.odoo19_structural import Violation
from harness.config import get_specs_dir, load_harness_config
from harness.state import (
    ADR_FILE_RE,
    ADR_STATUSES,
    adr_dir,
    append_timeline,
    approvals_path,
    canonical_sha256,
    compute_task_snapshot_hash,
    compute_timeline_entry_hash,
    features_path,
    load_features,
    load_tasks,
    tasks_path,
)

VALID_ARTIFACT_TYPES = (
    "spec",
    "architecture",
    "design",
    "adr",
    "feature",
    "task",
    "harness",
)
ADR_TITLE_RE = re.compile(r"^#\s+ADR-\d+:\s*.*$", re.MULTILINE)
ADR_STATUS_LINE_RE = re.compile(r"^##\s+Status\s*\n+([^\n]+)", re.MULTILINE)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _rel_posix(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix().replace("\\", "/")


def _sha256_file(path: Path) -> str:
    return sha256_file_normalized(path)


def _normalized_text_hash(text: str) -> str:
    collapsed = " ".join(text.lower().split())
    return hashlib.sha256(collapsed.encode("utf-8")).hexdigest().lower()


def _adr_body_hash(text: str) -> str:
    cleaned = ADR_TITLE_RE.sub("", text)
    cleaned = ADR_STATUS_LINE_RE.sub("## Status\n", cleaned)
    return _normalized_text_hash(cleaned)


def resolve_github_actor(
    explicit_by: str | None = None,
    repo_root: Path | None = None,
) -> str:
    """Resolve interacting human's GitHub username (explicit -> GITHUB_ACTOR -> gh -> git)."""
    if explicit_by and explicit_by.strip():
        return explicit_by.strip().lstrip("@")

    env_actor = os.environ.get("GITHUB_ACTOR", "").strip()
    if env_actor:
        return env_actor.lstrip("@")

    cwd = str((repo_root or Path.cwd()).resolve())
    try:
        proc = subprocess.run(
            ["gh", "api", "user", "--jq", ".login"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip().lstrip("@")
    except Exception:
        pass

    try:
        proc = subprocess.run(
            ["git", "config", "user.name"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except Exception:
        pass

    raise ValueError(
        "Unable to determine GitHub actor. Pass `--by <github_username>`, "
        "set GITHUB_ACTOR, or authenticate with `gh auth login`."
    )


def load_approvals(repo_root: Path) -> list[dict[str, Any]]:
    """Load all hash-chained approval records from project/approvals.jsonl."""
    path = approvals_path(repo_root)
    if not path.is_file():
        return []
    records: list[dict[str, Any]] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if line:
            records.append(json.loads(line))
    return records


def _latest_by_key(records: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for rec in records:
        key = (str(rec.get("artifact_type", "")), str(rec.get("artifact_id", "")))
        latest[key] = rec
    return latest


def _write_lock_file(
    path: Path,
    *,
    header_meta: dict[str, Any],
    entries: list[tuple[str, str]],
) -> None:
    lines = [
        f"# approved_by: {header_meta['approved_by']}",
        f"# approved_at_utc: {header_meta['approved_at_utc']}",
    ]
    for key in ("kind", "version", "bundle_sha256"):
        if key in header_meta and header_meta[key] is not None:
            lines.append(f"# {key}: {header_meta[key]}")
    for digest, rel_key in sorted(entries, key=lambda item: item[1]):
        lines.append(f"{digest}  {rel_key}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _locate_adr_file(root: Path, target_id: str) -> Path:
    folder = adr_dir(root)
    folder_rel = _rel_posix(folder, root)
    if not folder.is_dir():
        raise ValueError(f"No {folder_rel}/ directory found.")
    clean = target_id.strip()
    candidates = [
        p
        for p in sorted(folder.glob("ADR-*.md"))
        if p.name == clean or p.stem == clean or p.name.startswith(f"{clean}-")
    ]
    if not candidates:
        raise ValueError(f"ADR matching {target_id!r} not found under {folder_rel}/.")
    if len(candidates) > 1:
        names = ", ".join(p.name for p in candidates)
        raise ValueError(f"Ambiguous ADR target {target_id!r}; matches: {names}")
    return candidates[0]


def _extract_adr_status(text: str) -> str:
    lines = text.splitlines()
    for idx, line in enumerate(lines):
        if line.strip() == "## Status":
            for following in lines[idx + 1 : idx + 6]:
                stripped = following.strip()
                if stripped:
                    for st in ADR_STATUSES:
                        if st in stripped:
                            return st
                    return stripped
    raise ValueError("ADR is missing a valid status under '## Status'.")


def _collect_frozen_harness_files(root: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    for rel in FROZEN_FILES:
        if rel == "HARNESS_LOCK.sha256":
            continue
        candidate = root / rel
        if candidate.is_file():
            files[rel] = _sha256_file(candidate)

    for prefix in FROZEN_PREFIXES:
        prefix_dir = root / prefix.rstrip("/")
        if not prefix_dir.is_dir():
            continue
        for item in sorted(prefix_dir.rglob("*")):
            if not item.is_file():
                continue
            if "__pycache__" in item.parts or item.suffix == ".pyc":
                continue
            files[_rel_posix(item, root)] = _sha256_file(item)
    return files


def _prepare_spec_approval(
    root: Path,
    target_id: str | None,
    kind: str | None,
) -> tuple[str, dict[str, str], str, str, dict[str, Any]]:
    if not target_id or not target_id.strip():
        raise ValueError("`approve spec` requires <module_name>.")
    module_name = target_id.strip()
    effective_kind = detect_spec_kind(module_name, root, explicit_kind=kind)

    gate_errors = [
        v
        for v in [
            *check_open_questions(module_name, root),
            *check_ba_gate(module_name, root, require_lock=False, kind=effective_kind),
        ]
        if v.severity == "ERROR"
    ]
    if gate_errors:
        raise ValueError(
            "Spec/BA gate failed:\n" + "\n".join(v.format_line() for v in gate_errors)
        )

    spec_md = get_specs_dir(root) / f"{module_name}.md"
    if spec_md.is_file():
        ac_report = check_ac_quality(module_name, root)
        ac_errors = [v for v in ac_report.violations if v.severity == "ERROR"]
        if ac_errors:
            raise ValueError(
                "AC quality lint failed:\n" + "\n".join(v.format_line() for v in ac_errors)
            )

    targets = collect_lock_targets(module_name, root, kind=effective_kind)
    if not targets:
        raise ValueError(f"No spec or diagram files found for module {module_name!r}.")

    files = {rel_key: _sha256_file(fpath) for rel_key, fpath in targets}
    content_sha = (
        _normalized_text_hash(spec_md.read_text(encoding="utf-8", errors="replace"))
        if spec_md.is_file()
        else canonical_sha256(files)
    )
    bundle_sha = canonical_sha256(files)
    return module_name, files, content_sha, bundle_sha, {"work_kind": effective_kind}


def _prepare_arch_design_approval(
    root: Path,
    artifact_type: str,
    target_id: str | None,
) -> tuple[str, dict[str, str], str, str, dict[str, Any]]:
    if not target_id or not target_id.strip():
        raise ValueError(f"`approve {artifact_type}` requires <module_name>.")
    module_name = target_id.strip()
    specs_root = get_specs_dir(root)
    spec_dir = specs_root / module_name
    doc_path = spec_dir / f"{artifact_type}.md"
    doc_rel = _rel_posix(doc_path, root)
    if not doc_path.is_file():
        raise ValueError(f"Missing {artifact_type} document: {doc_rel}")

    files: dict[str, str] = {doc_rel: _sha256_file(doc_path)}
    related = ["erd.mmd"] if artifact_type == "architecture" else ["flow.mmd", "state.mmd"]
    for fname in related:
        cand = spec_dir / fname
        if cand.is_file():
            files[_rel_posix(cand, root)] = _sha256_file(cand)

    content_sha = _normalized_text_hash(doc_path.read_text(encoding="utf-8", errors="replace"))
    bundle_sha = canonical_sha256(files)
    return module_name, files, content_sha, bundle_sha, {}


def _prepare_adr_approval(
    root: Path,
    target_id: str | None,
) -> tuple[str, dict[str, str], str, str, dict[str, Any]]:
    if not target_id or not target_id.strip():
        raise ValueError("`approve adr` requires an ADR id or filename (e.g. ADR-0001).")
    adr_path = _locate_adr_file(root, target_id)
    if not ADR_FILE_RE.match(adr_path.name):
        raise ValueError(f"Invalid ADR filename {adr_path.name!r}; expected ADR-XXXX-<slug>.md.")
    text = adr_path.read_text(encoding="utf-8", errors="replace")
    adr_status = _extract_adr_status(text)
    rel = _rel_posix(adr_path, root)
    files = {rel: _sha256_file(adr_path)}
    content_sha = _adr_body_hash(text)
    bundle_sha = canonical_sha256({"files": files, "adr_status": adr_status})
    return adr_path.stem, files, content_sha, bundle_sha, {"adr_status": adr_status}


def _prepare_feature_approval(
    root: Path,
    target_id: str | None,
) -> tuple[str, dict[str, str], str, str, dict[str, Any]]:
    if not target_id or not target_id.strip():
        raise ValueError("`approve feature` requires <module_name>.")
    module_name = target_id.strip()
    f_rel = _rel_posix(features_path(root), root)
    features = load_features(root).get("features", [])
    feat = next((f for f in features if f.get("module") == module_name), None)
    if feat is None:
        raise ValueError(f"Feature {module_name!r} not found in {f_rel}.")
    files: dict[str, str] = {}
    spec_md = get_specs_dir(root) / f"{module_name}.md"
    if spec_md.is_file():
        files[_rel_posix(spec_md, root)] = _sha256_file(spec_md)
    snapshot = {
        "module": feat["module"],
        "tier": feat["tier"],
        "spec": feat.get("spec"),
        "ac_ids": sorted(str(a) for a in feat.get("ac_ids", [])),
    }
    content_sha = canonical_sha256(snapshot)
    bundle_sha = canonical_sha256({"feature": snapshot, "files": files})
    return module_name, files, content_sha, bundle_sha, {"feature_snapshot": snapshot}


def _prepare_task_approval(
    root: Path,
    target_id: str | None,
) -> tuple[str, dict[str, str], str, str, dict[str, Any]]:
    if not target_id or not target_id.strip():
        raise ValueError("`approve task` requires <task_id> (e.g. T-001).")
    task_id = target_id.strip()
    t_rel = _rel_posix(tasks_path(root), root)
    tasks = load_tasks(root).get("tasks", [])
    task = next((t for t in tasks if t.get("id") == task_id), None)
    if task is None:
        raise ValueError(f"Task {task_id!r} not found in {t_rel}.")
    snapshot = {
        "id": task["id"],
        "module": task.get("module"),
        "title": str(task.get("title", "")).strip(),
        "ac_ids": sorted(str(a) for a in task.get("ac_ids", [])),
        "status": task.get("status"),
    }
    content_sha = canonical_sha256(
        {
            "module": snapshot["module"],
            "title": " ".join(snapshot["title"].lower().split()),
        }
    )
    bundle_sha = canonical_sha256(snapshot)
    return task_id, {}, content_sha, bundle_sha, {"task_snapshot": snapshot}


def validate_m2_acceptance_evidence(repo_root: Path, evidence_path: Path) -> dict[str, Any]:
    """Validate formal verifier and complete trace evidence before an M2 human seal."""
    from harness.core.plugin_loader import load_enabled_plugins
    from harness.core.validate_contract import load_schema_registry

    root = repo_root.resolve()
    path = evidence_path if evidence_path.is_absolute() else root / evidence_path
    path = _m2_evidence_file(root, str(path))
    payload = json.loads(path.read_text(encoding="utf-8"))
    required_verifiers = {"tla_tlc", "cedar_policy", "z3_smt"}
    if not isinstance(payload, dict) or payload.get("schema_version") != 1 or payload.get("milestone") != "M2":
        raise ValueError("M2 evidence must use schema_version 1 and milestone M2.")
    if payload.get("formal_mode") != "arch" or payload.get("trace_mode") != "complete":
        raise ValueError("M2 evidence must record formal_mode=arch and trace_mode=complete.")
    plugins = load_enabled_plugins(root)
    active = {plugin.plugin_id for plugin in plugins}
    if payload.get("active_plugins") != sorted(active):
        raise ValueError("M2 evidence active_plugins does not match enabled plugin manifests.")
    schemas = load_schema_registry(root, plugins)
    if len(schemas) != 17:
        raise ValueError("M2 acceptance requires exactly 17 active schemas.")
    schema_hashes = _m2_schema_hashes(root, plugins)
    if payload.get("schema_inventory") != {"ids": sorted(schemas), "files": schema_hashes}:
        raise ValueError("M2 evidence schema inventory does not match current schema files.")
    arch_inputs = _m2_arch_inputs(root, plugins)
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
    trace = m2_public_trace_record(root, payload.get("trace_task_id"), arch_inputs_sha)
    if payload.get("traces") != [trace]:
        raise ValueError("Lifecycle trace or public CLI provenance digest mismatch.")
    return {
        "schema_version": 1,
        "bundle_sha256": _sha256_file(path),
        "arch_inputs_sha256": arch_inputs_sha,
        "schema_inventory_sha256": canonical_sha256(payload["schema_inventory"]),
        "path": path.relative_to(root).as_posix(),
    }


M3_PLUGIN_IDS = frozenset({
    "verifiers", "dev-pipeline", "ba-pipeline", "odoo-stack",
    "deploy-harden", "paseo-slp", "doc-pipeline",
})
M3_MANIFEST = ".paseo-slp/s3-image-manifest.json"
M3_SOCKET_RECEIPT = ".harness/evidence/t019_ro_socket_probe.json"
M3_PEER_RECEIPT = ".harness/evidence/t019_live_edited_peer_ro_socket.json"
M3_BASE_DIGEST = "node@sha256:7d44e1134e45410e9d513b5b0ca605e0d5b2140eee40fcf77e85f3dded87e4ce"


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
    from harness.core.plugin_loader import load_enabled_plugins
    from harness.core.validate_contract import load_schema_registry

    root = repo_root.resolve()
    path = evidence_path if evidence_path.is_absolute() else root / evidence_path
    path = _m2_evidence_file(root, str(path))
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("schema_version") != 1 or payload.get("milestone") != "M3":
        raise ValueError("M3 evidence must use schema_version 1 and milestone M3.")
    if payload.get("formal_mode") != "arch":
        raise ValueError("M3 evidence must record formal_mode=arch.")
    plugins = load_enabled_plugins(root)
    active = {plugin.plugin_id for plugin in plugins}
    if active != M3_PLUGIN_IDS or payload.get("active_plugins") != sorted(active):
        raise ValueError("M3 evidence requires the exact seven-plugin S3 profile.")
    schemas = load_schema_registry(root, plugins)
    if len(schemas) != 18 or payload.get("schema_inventory") != {"ids": sorted(schemas), "files": _m2_schema_hashes(root, plugins)}:
        raise ValueError("M3 evidence requires the exact 18-schema inventory.")
    arch_inputs = _m3_arch_inputs(root, plugins)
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
    if payload.get("runtime_receipts") != _m3_runtime_receipts(root):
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
    inputs = _m2_arch_inputs(root, plugins)
    dockerfile = root / "harness/plugins/paseo-slp/worker/Dockerfile"
    if not dockerfile.is_file():
        raise ValueError("M3 worker Dockerfile is missing")
    inputs[_rel_posix(dockerfile, root)] = _sha256_file(dockerfile)
    return dict(sorted(inputs.items()))


def _require_current_m3_adr(root: Path) -> None:
    """Do not seal the S3 profile against an outdated ADR approval."""
    violations, records = _check_approvals_ledger(root)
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
    for scope in ("core", "checks", "hooks"):
        files.update((code_root / scope).rglob("*.py"))
    for plugin in plugins:
        files.update(plugin.plugin_dir.rglob("*.py"))
        for field in ("schemas", "policies", "cedar_schemas", "arch_constraints"):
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


def approve_artifact(
    repo_root: Path,
    artifact_type: str,
    target_id: str | None = None,
    *,
    approved_by: str | None = None,
    kind: str | None = None,
    note: str | None = None,
    force: bool = False,
    task_id: str | None = None,
    m2_evidence_path: Path | None = None,
    m3_evidence_path: Path | None = None,
) -> dict[str, Any]:
    """Record human approval, write lock files, and append hash-chained ledger entry."""
    root = repo_root.resolve()
    atype = artifact_type.strip().lower()
    if atype not in VALID_ARTIFACT_TYPES:
        raise ValueError(
            f"Unsupported artifact_type {artifact_type!r}; expected one of {VALID_ARTIFACT_TYPES}."
        )

    actor = resolve_github_actor(approved_by, root)
    m2_evidence: dict[str, Any] | None = None
    m3_evidence: dict[str, Any] | None = None
    if m2_evidence_path is not None and m3_evidence_path is not None:
        raise ValueError("Choose either --m2-evidence or --m3-evidence, not both.")
    if atype == "harness" and m2_evidence_path is None and m3_evidence_path is None:
        from harness.core.plugin_loader import load_enabled_plugins

        ids = {plugin.plugin_id for plugin in load_enabled_plugins(root)}
        if {"paseo-slp", "doc-pipeline"} <= ids:
            raise ValueError("M3 Harness approval requires validated --m3-evidence.")
        previously_bound = any(
            record.get("m2_acceptance") for record in load_approvals(root)
            if record.get("artifact_type") == "harness"
        )
        if previously_bound or {"verifiers", "dev-pipeline", "ba-pipeline", "odoo-stack", "deploy-harden"} <= ids:
            raise ValueError("M2 Harness approval requires validated --m2-evidence.")
    if m2_evidence_path is not None:
        if atype != "harness":
            raise ValueError("--m2-evidence applies only to approve harness.")
        m2_evidence = validate_m2_acceptance_evidence(root, m2_evidence_path)
    if m3_evidence_path is not None:
        if atype != "harness":
            raise ValueError("--m3-evidence applies only to approve harness.")
        _require_current_m3_adr(root)
        m3_evidence = validate_m3_acceptance_evidence(root, m3_evidence_path)
    if atype == "spec" and target_id:
        from harness.core.fsm.store import StateStore

        unit = target_id.strip()
        store = StateStore.from_repo(root)
        task = store.get_task(task_id) if task_id else store.find_task_for_unit(unit)
        if task_id and (task is None or task["target_unit"] != unit):
            raise ValueError("The requested task does not target this spec")
        effective_root = (root / str(task["worktree_path"])).resolve() if task and task.get("worktree_path") else root
        ac_contract = get_specs_dir(effective_root) / unit / "ac_contract.json"
        if task and not ac_contract.is_file():
            raise ValueError("The active task has no AC contract in its worktree")
        if ac_contract.is_file():
            import importlib.util

            from harness.core.plugin_loader import load_enabled_plugins, ordered_handlers
            plugins = load_enabled_plugins(effective_root)
            plugin_map = {plugin.plugin_id: plugin for plugin in plugins}
            context = {
                "repo_root": str(effective_root),
                "unit": target_id.strip(),
                "target_unit": target_id.strip(),
                "active_task_id": str(task["task_id"]) if task else None,
                "task_id": str(task["task_id"]) if task else None,
                "require_lock": False,
            }
            gate_errors: list[str] = []
            for handler in ordered_handlers(plugins, "AADR-01"):
                rel_file, function_name = handler.entrypoint.split(":", 1)
                gate_spec = importlib.util.spec_from_file_location(
                    f"ba_gate_lock_{handler.plugin_id}", (plugin_map[handler.plugin_id].plugin_dir / rel_file).resolve()
                )
                assert gate_spec and gate_spec.loader
                gate_module = importlib.util.module_from_spec(gate_spec)
                gate_spec.loader.exec_module(gate_module)
                gate_res = getattr(gate_module, function_name)(context)
                if not gate_res.get("passed"):
                    gate_errors.extend(v["message"] for v in gate_res.get("violations", []))
            if gate_errors:
                raise ValueError("; ".join(gate_errors))
            l_spec = importlib.util.spec_from_file_location(
                "approval_lock_mod", effective_root / "harness" / "plugins" / "ba-pipeline" / "scripts" / "approval_lock.py"
            )
            assert l_spec and l_spec.loader
            l_mod = importlib.util.module_from_spec(l_spec)
            l_spec.loader.exec_module(l_mod)
            lock_rec = l_mod.write_approval_lock(target_id.strip(), effective_root, approved_by=actor)
            return {
                "artifact_type": "spec",
                "artifact_id": target_id.strip(),
                "version": 1,
                "approved_by": actor,
                "bundle_sha256": lock_rec["ac_contract_sha256"].replace("sha256:", ""),
                **lock_rec,
            }
    if atype == "spec":
        aid, files, content_sha, bundle_sha, extra = _prepare_spec_approval(root, target_id, kind)
    elif atype in {"architecture", "design"}:
        aid, files, content_sha, bundle_sha, extra = _prepare_arch_design_approval(
            root, atype, target_id
        )
    elif atype == "adr":
        aid, files, content_sha, bundle_sha, extra = _prepare_adr_approval(root, target_id)
    elif atype == "feature":
        aid, files, content_sha, bundle_sha, extra = _prepare_feature_approval(root, target_id)
    elif atype == "task":
        aid, files, content_sha, bundle_sha, extra = _prepare_task_approval(root, target_id)
    else:
        files = _collect_frozen_harness_files(root)
        if not files:
            raise ValueError("No frozen harness files found to lock.")
        aid = "harness"
        content_sha = canonical_sha256(files)
        bundle_sha = content_sha
        extra = {"status": "SEALED"}
        if m2_evidence is not None:
            extra["m2_acceptance"] = m2_evidence
        if m3_evidence is not None:
            extra["m3_acceptance"] = m3_evidence

    existing = load_approvals(root)
    latest_map = _latest_by_key(existing)
    prev_same = latest_map.get((atype, aid))

    if prev_same and prev_same.get("bundle_sha256") == bundle_sha and not force:
        raise ValueError(
            f"Artifact ({atype}, {aid}) is already approved with identical hash "
            f"{bundle_sha[:12]}... (pass --force to record re-approval)."
        )

    cfg = load_harness_config(root)
    if bool(cfg.get("memory_integrity", {}).get("enforce_content_dedup", True)) and not force:
        for (other_type, other_id), rec in latest_map.items():
            if other_type == atype and other_id != aid and rec.get("content_sha256") == content_sha:
                raise ValueError(
                    f"Duplicate content detected: ({atype}, {aid}) matches existing approved "
                    f"({other_type}, {other_id}) content_sha256={content_sha[:12]}..."
                )

    version = (int(prev_same.get("version", 0)) + 1) if prev_same else 1
    supersedes = prev_same.get("bundle_sha256") if prev_same else None
    now = _utc_now_iso()

    specs_root = get_specs_dir(root)
    if atype == "spec":
        lock_file = specs_root / aid / LOCK_FILENAME
        _write_lock_file(
            lock_file,
            header_meta={
                "approved_by": actor,
                "approved_at_utc": now,
                "kind": extra.get("work_kind"),
                "version": version,
                "bundle_sha256": bundle_sha,
            },
            entries=[(digest, rel) for rel, digest in files.items()],
        )
    elif atype in {"architecture", "design"}:
        spec_lock = specs_root / aid / LOCK_FILENAME
        if spec_lock.is_file():
            all_targets = collect_lock_targets(aid, root)
            _write_lock_file(
                spec_lock,
                header_meta={
                    "approved_by": actor,
                    "approved_at_utc": now,
                    "kind": detect_spec_kind(aid, root),
                    "version": version,
                    "bundle_sha256": canonical_sha256(
                        {rk: _sha256_file(fp) for rk, fp in all_targets}
                    ),
                },
                entries=[(_sha256_file(fp), rk) for rk, fp in all_targets],
            )
    elif atype == "harness":
        _write_lock_file(
            root / "HARNESS_LOCK.sha256",
            header_meta={
                "approved_by": actor,
                "approved_at_utc": now,
                "version": version,
                "bundle_sha256": bundle_sha,
            },
            entries=[(digest, rel) for rel, digest in files.items()],
        )

    prev_hash = str(existing[-1]["entry_hash"]) if existing else "GENESIS"
    record: dict[str, Any] = {
        "seq": len(existing) + 1,
        "timestamp_utc": now,
        "artifact_type": atype,
        "artifact_id": aid,
        "version": version,
        "approved_by": actor,
        "bundle_sha256": bundle_sha,
        "content_sha256": content_sha,
        "supersedes": supersedes,
        "files": files,
        "note": note.strip() if isinstance(note, str) and note.strip() else None,
        **extra,
    }
    record["prev_hash"] = prev_hash
    record["entry_hash"] = compute_timeline_entry_hash(record, prev_hash)

    ledger_path = approvals_path(root)
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record) + "\n")

    append_timeline(
        root,
        event="approval",
        module=aid if atype in {"spec", "architecture", "design", "feature"} else None,
        task_id=aid if atype == "task" else None,
        timestamp_utc=now,
        summary=f"Approved {atype}:{aid} v{version} by @{actor} ({bundle_sha[:12]})",
    )
    return record


def _check_approvals_ledger(root: Path) -> tuple[list[Violation], list[dict[str, Any]]]:
    path = approvals_path(root)
    rel = _rel_posix(path, root)
    if not path.is_file():
        return [], []

    violations: list[Violation] = []
    records: list[dict[str, Any]] = []
    expected_prev = "GENESIS"
    for lineno, raw in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception as exc:
            violations.append(
                Violation("MEM-CHAIN-001", "ERROR", rel, lineno, f"Invalid JSONL in approvals: {exc}")
            )
            continue
        if not isinstance(rec, dict):
            violations.append(
                Violation("MEM-CHAIN-001", "ERROR", rel, lineno, "Approval entry must be a JSON object.")
            )
            continue
        if rec.get("prev_hash") != expected_prev:
            violations.append(
                Violation(
                    "MEM-CHAIN-001",
                    "ERROR",
                    rel,
                    lineno,
                    f"Approval chain prev_hash mismatch at seq={rec.get('seq')}.",
                )
            )
        expected_hash = compute_timeline_entry_hash(rec, str(rec.get("prev_hash", "")))
        if rec.get("entry_hash") != expected_hash:
            violations.append(
                Violation(
                    "MEM-CHAIN-001",
                    "ERROR",
                    rel,
                    lineno,
                    f"Approval entry_hash tamper detected at seq={rec.get('seq')}.",
                )
            )
        expected_prev = str(rec.get("entry_hash", expected_hash))
        records.append(rec)
    return violations, records


def _check_latest_approval_targets(
    root: Path,
    records: list[dict[str, Any]],
) -> list[Violation]:
    violations: list[Violation] = []
    f_rel = _rel_posix(features_path(root), root)
    t_rel = _rel_posix(tasks_path(root), root)
    features_by_mod = {
        f.get("module"): f for f in load_features(root).get("features", []) if isinstance(f, dict)
    }
    tasks_by_id = {
        t.get("id"): t for t in load_tasks(root).get("tasks", []) if isinstance(t, dict)
    }

    latest_file_seq: dict[str, int] = {}
    for rec in records:
        seq = int(rec.get("seq", 0))
        files_map = rec.get("files") if isinstance(rec.get("files"), dict) else {}
        for rel_path in files_map:
            if seq >= latest_file_seq.get(rel_path, 0):
                latest_file_seq[rel_path] = seq

    for (atype, aid), rec in sorted(_latest_by_key(records).items()):
        if atype == "harness" and rec.get("status") == "UNSEALED":
            continue
        rec_seq = int(rec.get("seq", 0))
        files_map = rec.get("files") if isinstance(rec.get("files"), dict) else {}
        is_accepted_adr = atype == "adr" and rec.get("adr_status") == "Accepted"

        for rel_path, expected_sha in sorted(files_map.items()):
            # A newer approval record (e.g. architecture/design v2) supersedes older bundle entry.
            if not is_accepted_adr and latest_file_seq.get(rel_path, 0) > rec_seq:
                continue
            target = root / rel_path
            rule = "MEM-HIST-001" if is_accepted_adr else "MEM-HASH-001"
            if not target.is_file():
                violations.append(
                    Violation(
                        rule,
                        "ERROR",
                        rel_path,
                        1,
                        f"Approved {atype}:{aid} file {rel_path!r} is missing.",
                    )
                )
                continue
            actual_sha = _sha256_file(target)
            if actual_sha != str(expected_sha).lower():
                msg = (
                    f"Accepted ADR {rel_path!r} was modified after approval without superseding approval."
                    if is_accepted_adr
                    else f"Approved {atype}:{aid} file {rel_path!r} checksum mismatch "
                    f"(expected {str(expected_sha)[:12]}..., got {actual_sha[:12]}...)."
                )
                violations.append(Violation(rule, "ERROR", rel_path, 1, msg))

        if atype == "feature":
            snap = rec.get("feature_snapshot")
            feat = features_by_mod.get(aid)
            if feat is None:
                violations.append(
                    Violation(
                        "MEM-HASH-001",
                        "ERROR",
                        f_rel,
                        1,
                        f"Approved feature {aid!r} was removed from {f_rel}.",
                    )
                )
            elif isinstance(snap, dict):
                if feat.get("tier") != snap.get("tier") or feat.get("spec") != snap.get("spec"):
                    violations.append(
                        Violation(
                            "MEM-HASH-001",
                            "ERROR",
                            f_rel,
                            1,
                            f"Approved feature {aid!r} tier/spec drifted from approval snapshot.",
                        )
                    )

        if atype == "task":
            snap = rec.get("task_snapshot")
            task = tasks_by_id.get(aid)
            if task is None:
                rule = (
                    "MEM-HIST-002"
                    if isinstance(snap, dict) and snap.get("status") == "done"
                    else "MEM-HASH-001"
                )
                violations.append(
                    Violation(
                        rule,
                        "ERROR",
                        t_rel,
                        1,
                        f"Approved task {aid!r} was removed from {t_rel}.",
                    )
                )
            elif isinstance(snap, dict):
                if snap.get("status") == "done" and task.get("status") != "done":
                    violations.append(
                        Violation(
                            "MEM-HIST-002",
                            "ERROR",
                            t_rel,
                            1,
                            f"Approved done task {aid!r} status was reverted to {task.get('status')!r}.",
                        )
                    )
                if (
                    task.get("module") != snap.get("module")
                    or str(task.get("title", "")).strip() != snap.get("title")
                    or sorted(str(a) for a in task.get("ac_ids", [])) != snap.get("ac_ids")
                ):
                    violations.append(
                        Violation(
                            "MEM-HIST-002",
                            "ERROR",
                            t_rel,
                            1,
                            f"Approved task {aid!r} drifted from recorded approval snapshot.",
                        )
                    )

    return violations


def _check_done_tasks_and_duplicates(root: Path, cfg: dict[str, Any]) -> list[Violation]:
    violations: list[Violation] = []
    mem_cfg = cfg.get("memory_integrity", {})

    t_rel = _rel_posix(tasks_path(root), root)
    tasks = load_tasks(root).get("tasks", [])
    seen_task_titles: dict[tuple[Any, str], str] = {}
    for task in tasks:
        if not isinstance(task, dict):
            continue
        t_id = str(task.get("id", ""))
        if bool(mem_cfg.get("enforce_done_task_immutability", True)):
            if task.get("status") == "done" and task.get("done_snapshot_hash"):
                expected = compute_task_snapshot_hash(task)
                if task.get("done_snapshot_hash") != expected:
                    violations.append(
                        Violation(
                            "MEM-HIST-002",
                            "ERROR",
                            t_rel,
                            1,
                            f"Done task {t_id} mutated after completion (snapshot hash mismatch).",
                        )
                    )
        if bool(mem_cfg.get("enforce_content_dedup", True)):
            key = (task.get("module"), " ".join(str(task.get("title", "")).lower().split()))
            if key[1]:
                if key in seen_task_titles:
                    violations.append(
                        Violation(
                            "MEM-DUP-001",
                            "ERROR",
                            t_rel,
                            1,
                            f"Duplicate task {t_id} matches {seen_task_titles[key]} "
                            f"(module={key[0]!r}, title={task.get('title')!r}).",
                        )
                    )
                else:
                    seen_task_titles[key] = t_id

    if bool(mem_cfg.get("enforce_content_dedup", True)):
        adr_folder = adr_dir(root)
        if adr_folder.is_dir():
            seen_adrs: dict[str, str] = {}
            for path in sorted(adr_folder.glob("ADR-*.md")):
                h = _adr_body_hash(path.read_text(encoding="utf-8", errors="replace"))
                rel = _rel_posix(path, root)
                if h in seen_adrs:
                    violations.append(
                        Violation(
                            "MEM-DUP-001",
                            "ERROR",
                            rel,
                            1,
                            f"Duplicate ADR body content matches {seen_adrs[h]}.",
                        )
                    )
                else:
                    seen_adrs[h] = rel

        specs_dir = get_specs_dir(root, cfg)
        if specs_dir.is_dir():
            seen_specs: dict[str, str] = {}
            for path in sorted(specs_dir.glob("*.md")):
                if path.name == "README.md":
                    continue
                h = _normalized_text_hash(path.read_text(encoding="utf-8", errors="replace"))
                rel = _rel_posix(path, root)
                if h in seen_specs:
                    violations.append(
                        Violation(
                            "MEM-DUP-001",
                            "ERROR",
                            rel,
                            1,
                            f"Duplicate spec content matches {seen_specs[h]}.",
                        )
                    )
                else:
                    seen_specs[h] = rel

    return violations


def is_harness_unsealed(repo_root: Path | None = None) -> bool:
    """Return True when the latest harness:harness approval ledger entry is UNSEALED."""
    root = (repo_root or Path.cwd()).resolve()
    path = approvals_path(root)
    if not path.is_file():
        return False
    rec = _latest_by_key(load_approvals(root)).get(("harness", "harness"))
    return isinstance(rec, dict) and rec.get("status") == "UNSEALED"


def unseal_harness(
    repo_root: Path,
    *,
    approved_by: str | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    """Open an explicit human UNSEALED harness build window (removes HARNESS_LOCK.sha256)."""
    root = repo_root.resolve()
    actor = resolve_github_actor(approved_by)
    existing = load_approvals(root)
    prev = _latest_by_key(existing).get(("harness", "harness"))
    version = (int(prev.get("version", 0)) + 1) if prev else 1
    supersedes = prev.get("bundle_sha256") if prev else None
    now = _utc_now_iso()

    lock_file = root / "HARNESS_LOCK.sha256"
    if lock_file.is_file():
        lock_file.unlink()

    note_clean = reason.strip() if isinstance(reason, str) and reason.strip() else "UNSEALED for harness development"
    bundle_sha = canonical_sha256({"status": "UNSEALED", "reason": note_clean, "version": str(version)})
    prev_hash = str(existing[-1]["entry_hash"]) if existing else "GENESIS"
    record: dict[str, Any] = {
        "seq": len(existing) + 1,
        "timestamp_utc": now,
        "artifact_type": "harness",
        "artifact_id": "harness",
        "version": version,
        "approved_by": actor,
        "bundle_sha256": bundle_sha,
        "content_sha256": bundle_sha,
        "supersedes": supersedes,
        "files": {},
        "note": note_clean,
        "status": "UNSEALED",
        "prev_hash": prev_hash,
    }
    record["entry_hash"] = compute_timeline_entry_hash(record, prev_hash)

    ledger_path = approvals_path(root)
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record) + "\n")

    append_timeline(
        root,
        event="decision",
        timestamp_utc=now,
        summary=f"Unsealed harness v{version} by @{actor}: {note_clean}",
    )
    return record


def check_memory_integrity(repo_root: Path | None = None) -> list[Violation]:
    """Verify approval ledger hash chain, target hashes, immutability, and dedup."""
    root = (repo_root or Path.cwd()).resolve()
    cfg = load_harness_config(root)
    violations, records = _check_approvals_ledger(root)
    violations.extend(_check_latest_approval_targets(root, records))
    violations.extend(_check_done_tasks_and_duplicates(root, cfg))
    return violations
