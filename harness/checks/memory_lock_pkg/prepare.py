"""Per-artifact-type approval preparation (files, content hash, bundle hash, extras)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from harness.checks.ac_lint import check_ac_quality
from harness.checks.ba_diagram_gate import (
    check_ba_gate,
    check_open_questions,
    collect_lock_targets,
    detect_spec_kind,
)
from harness.checks.freeze_lock import collect_frozen_hashes
from harness.checks.memory_lock_pkg.common import (
    _adr_body_hash,
    _normalized_text_hash,
    _rel_posix,
    _sha256_file,
)
from harness.config import get_specs_dir
from harness.state import (
    ADR_FILE_RE,
    ADR_STATUSES,
    adr_dir,
    canonical_sha256,
    features_path,
    load_features,
    load_tasks,
    tasks_path,
)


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
    return collect_frozen_hashes(root)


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
