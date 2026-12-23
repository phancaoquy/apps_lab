"""Human approval recording and harness unseal lifecycle operations."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from harness.checks.ba_diagram_gate import (
    LOCK_FILENAME,
    collect_lock_targets,
    detect_spec_kind,
)
from harness.checks.memory_lock_pkg._compat import ml
from harness.checks.memory_lock_pkg.common import (
    VALID_ARTIFACT_TYPES,
    _latest_by_key,
    _sha256_file,
    _utc_now_iso,
    _write_lock_file,
)
from harness.config import get_specs_dir, load_harness_config
from harness.state import (
    append_timeline,
    approvals_path,
    canonical_sha256,
    compute_timeline_entry_hash,
)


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
    facade = ml()
    facade._reject_agent_env("approve_artifact")
    root = repo_root.resolve()
    atype = artifact_type.strip().lower()
    if atype not in VALID_ARTIFACT_TYPES:
        raise ValueError(
            f"Unsupported artifact_type {artifact_type!r}; expected one of {VALID_ARTIFACT_TYPES}."
        )

    actor = facade.resolve_github_actor(approved_by, root)
    m2_evidence: dict[str, Any] | None = None
    m3_evidence: dict[str, Any] | None = None
    if m2_evidence_path is not None and m3_evidence_path is not None:
        raise ValueError("Choose either --m2-evidence or --m3-evidence, not both.")
    if atype == "harness" and m2_evidence_path is None and m3_evidence_path is None:
        from harness.core import plugin_loader

        ids = {plugin.plugin_id for plugin in plugin_loader.load_enabled_plugins(root)}
        if {"paseo-slp", "doc-pipeline"} <= ids:
            raise ValueError("M3 Harness approval requires validated --m3-evidence.")
        previously_bound = any(
            record.get("m2_acceptance") for record in facade.load_approvals(root)
            if record.get("artifact_type") == "harness"
        )
        if previously_bound or {"verifiers", "dev-pipeline", "ba-pipeline", "odoo-stack", "deploy-harden"} <= ids:
            raise ValueError("M2 Harness approval requires validated --m2-evidence.")
    if m2_evidence_path is not None:
        if atype != "harness":
            raise ValueError("--m2-evidence applies only to approve harness.")
        m2_evidence = facade.validate_m2_acceptance_evidence(root, m2_evidence_path)
    if m3_evidence_path is not None:
        if atype != "harness":
            raise ValueError("--m3-evidence applies only to approve harness.")
        facade._require_current_m3_adr(root)
        m3_evidence = facade.validate_m3_acceptance_evidence(root, m3_evidence_path)
    if atype == "spec" and target_id:
        from harness.core import plugin_loader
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
            plugins = plugin_loader.load_enabled_plugins(effective_root)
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
            for handler in plugin_loader.ordered_handlers(plugins, "AADR-01"):
                gate_fn = plugin_loader.load_entrypoint_callable(
                    plugin_map[handler.plugin_id],
                    handler.entrypoint,
                    mod_name=f"ba_gate_lock_{handler.plugin_id}",
                )
                gate_res = gate_fn(context)
                if not gate_res.get("passed"):
                    gate_errors.extend(v["message"] for v in gate_res.get("violations", []))
            if gate_errors:
                raise ValueError("; ".join(gate_errors))
            ba_dir = effective_root / "harness" / "plugins" / "ba-pipeline"
            l_mod = plugin_loader.load_module_from_path(
                ba_dir / "scripts" / "approval_lock.py",
                mod_name="approval_lock_mod",
                contain_within=ba_dir,
            )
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
        aid, files, content_sha, bundle_sha, extra = facade._prepare_spec_approval(root, target_id, kind)
    elif atype in {"architecture", "design"}:
        aid, files, content_sha, bundle_sha, extra = facade._prepare_arch_design_approval(
            root, atype, target_id
        )
    elif atype == "adr":
        aid, files, content_sha, bundle_sha, extra = facade._prepare_adr_approval(root, target_id)
    elif atype == "feature":
        aid, files, content_sha, bundle_sha, extra = facade._prepare_feature_approval(root, target_id)
    elif atype == "task":
        aid, files, content_sha, bundle_sha, extra = facade._prepare_task_approval(root, target_id)
    else:
        files = facade._collect_frozen_harness_files(root)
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

    existing = facade.load_approvals(root)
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


def is_harness_unsealed(repo_root: Path | None = None) -> bool:
    """Return True when the latest harness:harness approval ledger entry is UNSEALED."""
    root = (repo_root or Path.cwd()).resolve()
    path = approvals_path(root)
    if not path.is_file():
        return False
    rec = _latest_by_key(ml().load_approvals(root)).get(("harness", "harness"))
    return isinstance(rec, dict) and rec.get("status") == "UNSEALED"


def unseal_harness(
    repo_root: Path,
    *,
    approved_by: str | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    """Open an explicit human UNSEALED harness build window (removes HARNESS_LOCK.sha256)."""
    facade = ml()
    facade._reject_agent_env("unseal_harness")
    root = repo_root.resolve()
    actor = facade.resolve_github_actor(approved_by)
    existing = facade.load_approvals(root)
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
