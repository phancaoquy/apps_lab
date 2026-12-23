"""Trusted Lead validation of a peer's reported work and scoped proof."""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Callable
from pathlib import Path, PurePosixPath

FIELDS = frozenset(
    {
        "schema_version",
        "task_id",
        "target_unit",
        "base_commit",
        "status",
        "changed_files",
        "artifact_refs",
    }
)
MAX_PEER_FILES = 1_000
MAX_PEER_BYTES = 64 * 1024 * 1024


def _is_protected_unit_path(rel_posix: str, unit: str) -> bool:
    unit_prefix = unit.rstrip("/").casefold() + "/"
    low = rel_posix.casefold()
    if not low.startswith(unit_prefix):
        return False
    parts = PurePosixPath(low[len(unit_prefix) :]).parts
    protected_names = {
        "approved.lock",
        "approval_lock.json",
        "approval_lock.json.sig",
        "design_contract.json",
        "design_contract.json.sig",
        "decisions.jsonl",
    }
    return bool(parts and parts[-1] in protected_names) or any(
        (parts[index], parts[index + 1]) in {("tests", "golden"), ("tests", "ac")}
        for index in range(len(parts) - 1)
    )


def _hash_regular_file(path: Path) -> tuple[str, int]:
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("scope: special peer file")
        digest = hashlib.sha256()
        size = 0
        while chunk := os.read(descriptor, 1024 * 1024):
            size += len(chunk)
            if size > MAX_PEER_BYTES:
                raise ValueError("scope: peer byte cap exceeded")
            digest.update(chunk)
        return digest.hexdigest(), size
    finally:
        os.close(descriptor)


def _safe_path(raw: str, unit: str) -> bool:
    if not isinstance(raw, str):
        return False
    path = PurePosixPath(raw)
    parts = path.parts
    return (
        raw == path.as_posix()
        and not path.is_absolute()
        and not any(part in {"", ".", ".."} for part in parts)
        and ":" not in raw
        and "\\" not in raw
        and (raw == unit or raw.startswith(unit + "/"))
        and not _is_protected_unit_path(raw, unit)
    )


def _current_files(peer_root: Path, unit: str) -> dict[str, str]:
    if not peer_root.is_dir() or peer_root.is_symlink():
        raise ValueError("scope: invalid peer root")
    current: dict[str, str] = {}
    total_bytes = 0
    for path in peer_root.rglob("*"):
        if path.is_symlink():
            raise ValueError("scope: symlink in peer tree")
        rel = path.relative_to(peer_root).as_posix()
        if path.is_dir():
            if _is_protected_unit_path(rel, unit):
                raise ValueError(f"scope: protected peer directory {rel}")
            if not (
                unit.startswith(rel + "/") or rel == unit or rel.startswith(unit + "/")
            ):
                raise ValueError(f"scope: unexpected peer directory {rel}")
            continue
        if not path.is_file():
            raise ValueError(f"scope: special peer file {rel}")
        if not _safe_path(rel, unit):
            raise ValueError(f"scope: unexpected peer file {rel}")
        digest, size = _hash_regular_file(path)
        total_bytes += size
        if len(current) >= MAX_PEER_FILES or total_bytes > MAX_PEER_BYTES:
            raise ValueError("scope: peer tree exceeds file or byte cap")
        current[rel] = digest
    return current


def _reported_paths(handback: dict, unit_path: str) -> tuple[list[str], list[str]]:
    reported = handback["changed_files"]
    artifacts = handback["artifact_refs"]
    if not isinstance(reported, list) or not isinstance(artifacts, list):
        raise TypeError("handback fields must be arrays")
    if not all(_safe_path(p, unit_path) for p in reported):
        raise ValueError("scope: invalid reported path")
    if len(reported) != len(set(reported)):
        raise ValueError("scope: duplicate reported path")
    if not all(_safe_path(p, unit_path) for p in artifacts):
        raise ValueError("scope: invalid artifact reference")
    return reported, artifacts


def accept_handback(
    peer_root: Path,
    handback: dict,
    expected: dict,
    trusted_verify: Callable[[str], tuple[int, dict]],
) -> str:
    """Accept only an exact scoped diff followed by trusted host verification."""
    if set(handback) != FIELDS or handback.get("schema_version") != 1:
        raise ValueError("handback fields do not match the contract")
    task_id = expected["task_id"]
    target_unit = expected["target_unit"]
    base_commit = expected["base_commit"]
    unit_path = expected["unit_path"]
    baseline = expected["files"]
    identity = (task_id, target_unit, base_commit, "PASS")
    received = tuple(
        handback[key] for key in ("task_id", "target_unit", "base_commit", "status")
    )
    if received != identity:
        raise ValueError("stale, wrong task, wrong unit, or failed handback")
    reported, artifacts = _reported_paths(handback, unit_path)
    current = _current_files(peer_root, unit_path)
    changed = {
        path
        for path in baseline.keys() | current.keys()
        if baseline.get(path) != current.get(path)
    }
    if set(reported) != changed:
        raise ValueError("scope: handback diff does not match actual files")
    if any(not (peer_root / path).is_file() for path in artifacts):
        raise ValueError("handback artifact missing")
    exit_code, proof = trusted_verify(target_unit)
    if exit_code or proof.get("status") != "PASS" or proof.get("remaining_goals") != 0:
        raise ValueError("trusted scoped verify failed")
    if proof.get("scope") != target_unit:
        raise ValueError("trusted scoped verify omitted target unit")
    return "ACCEPTED"
