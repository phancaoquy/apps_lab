"""Approval ledger hash-chain verification, target checks, and dedup guards."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from harness.checks.check_types import Violation
from harness.checks.memory_lock_pkg._compat import ml
from harness.checks.memory_lock_pkg.common import (
    _adr_body_hash,
    _latest_by_key,
    _normalized_text_hash,
    _rel_posix,
    _sha256_file,
)
from harness.config import get_specs_dir, load_harness_config
from harness.state import (
    adr_dir,
    approvals_path,
    compute_task_snapshot_hash,
    compute_timeline_entry_hash,
    features_path,
    load_features,
    load_tasks,
    tasks_path,
)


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
        except (json.JSONDecodeError, ValueError, TypeError) as exc:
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


def check_memory_integrity(repo_root: Path | None = None) -> list[Violation]:
    """Verify approval ledger hash chain, target hashes, immutability, and dedup."""
    root = (repo_root or Path.cwd()).resolve()
    cfg = load_harness_config(root)
    violations, records = ml()._check_approvals_ledger(root)
    violations.extend(_check_latest_approval_targets(root, records))
    violations.extend(_check_done_tasks_and_duplicates(root, cfg))
    return violations
