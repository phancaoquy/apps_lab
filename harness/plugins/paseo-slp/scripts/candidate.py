"""Verify peer edits in a disposable trusted checkout at the pinned commit."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath

VerifyTree = Callable[[Path, str], tuple[int, dict]]
UNIT_RE = re.compile(r"02_modules/(apps|custom)/[A-Za-z0-9_]+\Z")
COMMIT_RE = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?\Z")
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


def _read_peer_file(path: Path) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("scope: peer file is not regular")
        content = b""
        while len(content) <= MAX_PEER_BYTES:
            chunk = os.read(
                descriptor, min(1024 * 1024, MAX_PEER_BYTES + 1 - len(content))
            )
            if not chunk:
                return content
            content += chunk
        raise ValueError("scope: peer file exceeds byte cap")
    finally:
        os.close(descriptor)


def _git(repo: Path, *args: str) -> bytes:
    result = subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True
    )
    return result.stdout


def _files(root: Path, unit: str) -> dict[str, bytes]:
    if not root.is_dir() or root.is_symlink():
        raise ValueError("scope: invalid peer root")
    files: dict[str, bytes] = {}
    total_bytes = 0
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError("scope: linked file in peer tree")
        relative = path.relative_to(root).as_posix()
        if _is_protected_unit_path(relative, unit):
            raise ValueError("scope: protected fixture in peer tree")
        if path.is_dir():
            if not (
                unit.startswith(relative + "/")
                or relative == unit
                or relative.startswith(unit + "/")
            ):
                raise ValueError("scope: unexpected directory in peer tree")
        elif path.is_file():
            if not relative.startswith(unit + "/"):
                raise ValueError("scope: unexpected file in peer tree")
            content = _read_peer_file(path)
            total_bytes += len(content)
            if len(files) >= MAX_PEER_FILES or total_bytes > MAX_PEER_BYTES:
                raise ValueError("scope: peer tree exceeds file or byte cap")
            files[relative] = content
        else:
            raise ValueError("scope: special file in peer tree")
    return files


def run_scoped_verify(
    candidate: Path, target_unit: str, *, tool_root: Path | None = None
) -> tuple[int, dict]:
    """Run the trusted Harness CLI in the disposable candidate checkout."""
    if not re.fullmatch(r"[A-Za-z0-9_]+", target_unit):
        raise ValueError("invalid target unit")
    env = None
    if tool_root is not None:
        trusted = tool_root.resolve(strict=True)
        node_modules = trusted / "node_modules"
        node_bin = node_modules / ".bin"
        prettier = node_bin / ("prettier.cmd" if os.name == "nt" else "prettier")
        if not node_bin.is_dir() or not prettier.is_file():
            raise ValueError("trusted Node toolchain missing")
        env = dict(os.environ)
        env["PATH"] = str(node_bin) + os.pathsep + env.get("PATH", "")
        env["NODE_PATH"] = str(node_modules)
    result = subprocess.run(
        [
            "uv",
            "run",
            "--offline",
            "odoo-harness",
            "verify",
            target_unit,
            "--scoped",
            "--fail-fast",
            "--format",
            "goal",
        ],
        cwd=candidate,
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=300,
    )
    try:
        proof = json.loads(result.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError) as exc:
        raise ValueError("trusted verify did not return goal JSON") from exc
    if not isinstance(proof, dict):
        raise TypeError("trusted verify returned invalid goal JSON")
    return result.returncode, proof


def _validate_private_clone(candidate: Path) -> None:
    git_dir = candidate / ".git"
    if git_dir.is_symlink() or not git_dir.is_dir():
        raise ValueError("candidate Git directory is unsafe")
    common = Path(
        _git(candidate, "rev-parse", "--path-format=absolute", "--git-common-dir")
        .decode()
        .strip()
    )
    if (
        common.resolve() != git_dir.resolve()
        or (git_dir / "objects/info/alternates").exists()
    ):
        raise ValueError("candidate Git common-dir escape")


def _candidate_tmp_dir() -> str | None:
    raw = os.environ.get("S3_CANDIDATE_TMPDIR", "").strip()
    if not raw:
        return None
    path = Path(raw)
    if path.is_symlink() or not path.is_dir():
        raise ValueError("invalid candidate temp directory")
    return str(path.resolve())


def verify_candidate(
    repo_root: Path,
    peer_root: Path,
    receipt: dict,
    verify_tree: VerifyTree,
) -> tuple[int, dict]:
    """Apply only the peer unit to an isolated checkout, then verify there."""
    unit = receipt.get("unit_path")
    commit = receipt.get("base_commit")
    baseline = receipt.get("files")
    target_unit = receipt.get("target_unit")
    if (
        not isinstance(unit, str)
        or not UNIT_RE.fullmatch(unit)
        or target_unit != unit.rsplit("/", 1)[-1]
        or not isinstance(commit, str)
        or not COMMIT_RE.fullmatch(commit)
        or not isinstance(baseline, dict)
        or not baseline
    ):
        raise ValueError("invalid candidate receipt")
    peer_files = _files(peer_root, unit)
    with tempfile.TemporaryDirectory(
        prefix="t019-candidate-",
        dir=_candidate_tmp_dir(),
    ) as scratch:
        candidate = Path(scratch) / "checkout"
        subprocess.run(
            [
                "git",
                "clone",
                "--local",
                "--no-hardlinks",
                "--no-checkout",
                "--",
                str(repo_root),
                str(candidate),
            ],
            check=True,
            capture_output=True,
        )
        _validate_private_clone(candidate)
        _git(candidate, "checkout", "--detach", commit)
        if _git(candidate, "rev-parse", "HEAD").decode().strip() != commit:
            raise ValueError("candidate commit mismatch")
        tracked = {}
        for record in filter(
            None,
            _git(candidate, "ls-tree", "-r", "-z", commit, "--", unit).split(b"\0"),
        ):
            metadata, raw_name = record.split(b"\t", 1)
            mode, kind, blob = metadata.split(b" ")
            name = raw_name.decode("utf-8")
            if _is_protected_unit_path(name, unit):
                continue
            if (
                mode not in {b"100644", b"100755"}
                or kind != b"blob"
                or not name.startswith(unit + "/")
            ):
                raise ValueError("candidate baseline has unsafe file")
            tracked[name] = hashlib.sha256(
                _git(candidate, "cat-file", "blob", blob.decode())
            ).hexdigest()
        if tracked != baseline:
            raise ValueError("candidate baseline differs from stage receipt")
        for name in baseline.keys() - peer_files.keys():
            (candidate / name).unlink()
        for name, content in peer_files.items():
            destination = candidate / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)
            if (
                hashlib.sha256(destination.read_bytes()).digest()
                != hashlib.sha256(content).digest()
            ):
                raise ValueError("candidate copy mismatch")
        return verify_tree(candidate, target_unit)
