"""T1.3 & LOCK: Deterministic harness write-lock and SHA-256 integrity verifier."""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

from harness.checks.odoo19_structural import Violation

FROZEN_PREFIXES = (
    "harness/",
    "docs/02_specs/templates/",
    "specs/templates/",
    ".paseo-slp/",
)
FROZEN_FILES = (
    ".pylintrc",
    ".pylintrc-mandatory",
    ".ruff.toml",
    "pyproject.toml",
    "package.json",
    "eslint.config.cjs",
    "prettier.config.cjs",
    ".pre-commit-config.yaml",
    ".agents/hooks.json",
    "HARNESS_LOCK.sha256",
)
SHA256_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+(.+)$")


def normalize_rel_posix(raw_path: str) -> str:
    """Normalize a relative POSIX path without stripping leading dots from dotfiles."""
    norm = raw_path.strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


def is_frozen_harness_path(rel_posix: str) -> bool:
    """Return True if a repo-relative POSIX path belongs to frozen harness assets."""
    normalized = normalize_rel_posix(rel_posix)
    if normalized in FROZEN_FILES:
        return True
    return any(normalized.startswith(prefix) for prefix in FROZEN_PREFIXES)


def _git_lines(repo_root: Path, args: list[str]) -> list[str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return [line.strip().replace("\\", "/") for line in proc.stdout.splitlines() if line.strip()]


def check_harness_write_lock(repo_root: Path) -> list[Violation]:
    """Fail if git diff / untracked files touch any frozen harness asset."""
    root = repo_root.resolve()
    violations: list[Violation] = []
    changed: set[str] = set()
    try:
        changed.update(_git_lines(root, ["diff", "--name-only", "HEAD"]))
        changed.update(_git_lines(root, ["diff", "--cached", "--name-only"]))
        changed.update(_git_lines(root, ["ls-files", "--others", "--exclude-standard"]))
    except RuntimeError as exc:
        return [
            Violation(
                rule_id="FREEZE-LOCK-001",
                severity="ERROR",
                path=".git",
                line=1,
                message=f"Unable to inspect git diff for harness write-lock: {exc}",
            )
        ]

    for rel_path in sorted(changed):
        if is_frozen_harness_path(rel_path):
            violations.append(
                Violation(
                    rule_id="FREEZE-LOCK-001",
                    severity="ERROR",
                    path=rel_path,
                    line=1,
                    message=(
                        f"Unauthorized modification to frozen harness asset {rel_path!r}. "
                        "Revert changes inside frozen harness assets or open a dedicated Harness-Update PR."
                    ),
                )
            )
    return violations


def sha256_file_normalized(path: Path) -> str:
    """Compute SHA-256 over LF-normalized bytes for text files, raw bytes for binaries."""
    raw = path.read_bytes()
    if b"\x00" not in raw:
        raw = raw.replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest().lower()


def verify_harness_lock_file(
    repo_root: Path,
    lock_path: Path | None = None,
) -> list[Violation]:
    """Verify every SHA-256 entry in HARNESS_LOCK.sha256 with zero tolerance."""
    root = repo_root.resolve()
    lock_file = lock_path or (root / "HARNESS_LOCK.sha256")
    lock_rel = "HARNESS_LOCK.sha256"

    if not lock_file.is_file():
        return [
            Violation(
                rule_id="FREEZE-HASH-001",
                severity="ERROR",
                path=lock_rel,
                line=1,
                message=(
                    "HARNESS_LOCK.sha256 is missing; Human Reviewer must generate it "
                    "after T1-T5 sign-off."
                ),
            )
        ]

    violations: list[Violation] = []
    raw_lines = lock_file.read_text(encoding="utf-8", errors="replace").splitlines()
    entries = 0
    for lineno, raw in enumerate(raw_lines, start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = SHA256_LINE_RE.match(stripped)
        if not match:
            violations.append(
                Violation(
                    rule_id="FREEZE-HASH-001",
                    severity="ERROR",
                    path=lock_rel,
                    line=lineno,
                    message="Invalid sha256sum line format; expected '<64-hex>  <relative_path>'.",
                )
            )
            continue
        entries += 1
        expected_hash = match.group(1).lower()
        target_rel = normalize_rel_posix(match.group(2))
        target_file = root / target_rel
        if not target_file.is_file():
            violations.append(
                Violation(
                    rule_id="FREEZE-HASH-001",
                    severity="ERROR",
                    path=target_rel,
                    line=1,
                    message=(
                        f"Frozen file {target_rel!r} listed in HARNESS_LOCK.sha256 is missing; "
                        "restore via git checkout or re-verify freeze lock."
                    ),
                )
            )
            continue
        actual_hash = sha256_file_normalized(target_file)
        if actual_hash != expected_hash:
            violations.append(
                Violation(
                    rule_id="FREEZE-HASH-001",
                    severity="ERROR",
                    path=target_rel,
                    line=1,
                    message=(
                        f"SHA-256 mismatch for frozen file {target_rel!r} "
                        f"(expected {expected_hash[:12]}..., got {actual_hash[:12]}...); "
                        "revert unauthorized changes immediately."
                    ),
                )
            )

    if entries == 0:
        violations.append(
            Violation(
                rule_id="FREEZE-HASH-001",
                severity="ERROR",
                path=lock_rel,
                line=1,
                message="HARNESS_LOCK.sha256 contains no checksum entries.",
            )
        )
    return violations


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for standalone pre-flight freeze guard."""
    parser = argparse.ArgumentParser(prog="freeze-lock")
    parser.add_argument("--repo-root", default=None)
    parser.add_argument("--strict-lock", action="store_true")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    root = Path(args.repo_root).resolve() if args.repo_root else Path.cwd().resolve()
    violations = check_harness_write_lock(root)
    if args.strict_lock or (root / "HARNESS_LOCK.sha256").is_file():
        violations.extend(verify_harness_lock_file(root))

    for item in violations:
        print(item.format_line())
    return 1 if any(v.severity == "ERROR" for v in violations) else 0


if __name__ == "__main__":
    raise SystemExit(main())
