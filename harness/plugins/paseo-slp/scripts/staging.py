"""Stage a tracked, single-unit file tree for an unprivileged S3 peer."""

import hashlib
import re
import subprocess
import tempfile
from pathlib import Path, PurePosixPath

_COMMIT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?\Z")
_SECRET_NAMES = {
    ".env",
    "credentials.json",
    "id_dsa",
    "id_ed25519",
    "id_rsa",
    "known_hosts",
    "token.json",
}
_SECRET_SUFFIXES = {".key", ".p12", ".pem", ".pfx"}


def _git(repo: Path, *args: str) -> bytes:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=False,
        capture_output=True,
    )
    if result.returncode:
        raise ValueError(
            f"git {args[0]} failed: {result.stderr.decode(errors='replace').strip()}"
        )
    return result.stdout


def _unit_path(value: str) -> PurePosixPath:
    parts = value.split("/")
    if (
        len(parts) != 3
        or parts[:2] not in (["02_modules", "apps"], ["02_modules", "custom"])
        or any(part in {"", ".", ".."} for part in parts)
        or "\\" in value
    ):
        raise ValueError("unit path must be 02_modules/apps/<name> or custom/<name>")
    return PurePosixPath(value)


def _safe_file(name: str, unit: PurePosixPath) -> Path:
    relative = PurePosixPath(name)
    if (
        not relative.is_relative_to(unit)
        or any(part in {"", ".", "..", ".git", ".harness"} for part in relative.parts)
        or any(
            part.lower() in _SECRET_NAMES or part.lower().startswith(".env.")
            for part in relative.parts
        )
        or relative.suffix.lower() in _SECRET_SUFFIXES
    ):
        raise ValueError(f"secret or forbidden peer path: {name}")
    return Path(*relative.parts)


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


def _tracked_files(
    clone: Path,
    base_commit: str,
    unit: PurePosixPath,
) -> list[tuple[Path, str]]:
    output = _git(clone, "ls-tree", "-r", "-z", base_commit, "--", str(unit))
    files = []
    for record in filter(None, output.split(b"\0")):
        metadata, raw_name = record.split(b"\t", 1)
        mode, kind, blob = metadata.split(b" ")
        name = raw_name.decode("utf-8", errors="strict")
        if _is_protected_unit_path(name, str(unit)):
            continue
        if mode == b"120000":
            raise ValueError(f"symlink in peer unit: {name}")
        if mode == b"160000":
            raise ValueError(f"submodule in peer unit: {name}")
        if mode not in {b"100644", b"100755"}:
            raise ValueError(f"unsupported peer file mode: {name}")
        if kind != b"blob":
            raise ValueError(f"unsupported peer object: {name}")
        files.append((_safe_file(name, unit), blob.decode("ascii")))
    if not files:
        raise ValueError(f"no tracked files in assigned unit: {unit}")
    return files


def _validate_private_clone(clone: Path) -> None:
    git_dir = clone / ".git"
    if not git_dir.is_dir() or git_dir.is_symlink():
        raise ValueError(".git common-dir escape")
    common = Path(
        _git(clone, "rev-parse", "--path-format=absolute", "--git-common-dir")
        .decode()
        .strip()
    )
    if common.resolve() != git_dir.resolve():
        raise ValueError(".git common-dir escape")
    if (git_dir / "objects/info/alternates").exists():
        raise ValueError(".git object alternate escape")


def stage_peer(
    repo_root: Path,
    base_commit: str,
    unit_path: str,
    peer_dir: Path,
) -> dict:
    """Copy the assigned tracked unit from an isolated pinned clone.

    The returned hashes are trusted Lead data; never place them in the peer tree.
    """
    unit = _unit_path(unit_path)
    if not _COMMIT.fullmatch(base_commit):
        raise ValueError("invalid base commit")
    repo_root = Path(repo_root).resolve(strict=True)
    peer_dir = Path(peer_dir)
    if peer_dir.exists() or peer_dir.is_symlink():
        raise ValueError("peer destination already exists")
    peer_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="t019-stage-") as scratch:
        clone = Path(scratch) / "clone"
        result = subprocess.run(
            [
                "git",
                "clone",
                "--local",
                "--no-hardlinks",
                "--no-checkout",
                "--",
                str(repo_root),
                str(clone),
            ],
            check=False,
            capture_output=True,
        )
        if result.returncode:
            raise ValueError("git clone failed")
        _validate_private_clone(clone)
        try:
            kind = _git(clone, "cat-file", "-t", base_commit).decode().strip()
        except ValueError as exc:
            raise ValueError("unknown base commit") from exc
        if kind != "commit":
            raise ValueError("base commit is not a commit object")
        files = _tracked_files(clone, base_commit, unit)
        staged = Path(scratch) / "peer"
        hashes = {}
        for relative, blob in files:
            target = staged / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            content = _git(clone, "cat-file", "blob", blob)
            target.write_bytes(content)
            hashes[relative.as_posix()] = hashlib.sha256(content).hexdigest()
        staged.rename(peer_dir)
    return {"base_commit": base_commit, "unit_path": str(unit), "files": hashes}
