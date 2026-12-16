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


def approve_artifact(
    repo_root: Path,
    artifact_type: str,
    target_id: str | None = None,
    *,
    approved_by: str | None = None,
    kind: str | None = None,
    note: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Record human approval, write lock files, and append hash-chained ledger entry."""
    root = repo_root.resolve()
    atype = artifact_type.strip().lower()
    if atype not in VALID_ARTIFACT_TYPES:
        raise ValueError(
            f"Unsupported artifact_type {artifact_type!r}; expected one of {VALID_ARTIFACT_TYPES}."
        )

    actor = resolve_github_actor(approved_by, root)
    if atype == "spec" and target_id:
        ac_contract = get_specs_dir(root) / target_id.strip() / "ac_contract.json"
        if ac_contract.is_file():
            import importlib.util

            ba_dir = root / "harness" / "plugins" / "ba-pipeline" / "scripts"
            g_spec = importlib.util.spec_from_file_location("ba_gate_lock", ba_dir / "ba_gate.py")
            l_spec = importlib.util.spec_from_file_location("approval_lock_mod", ba_dir / "approval_lock.py")
            assert g_spec and g_spec.loader and l_spec and l_spec.loader
            g_mod, l_mod = importlib.util.module_from_spec(g_spec), importlib.util.module_from_spec(l_spec)
            g_spec.loader.exec_module(g_mod)
            l_spec.loader.exec_module(l_mod)
            gate_res = g_mod.run_aadr01({"repo_root": str(root), "unit": target_id.strip(), "require_lock": False})
            if not gate_res.get("passed"):
                raise ValueError("; ".join(v["message"] for v in gate_res.get("violations", [])))
            lock_rec = l_mod.write_approval_lock(target_id.strip(), root, approved_by=actor)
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
