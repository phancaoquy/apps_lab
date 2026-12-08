"""Deterministic diff & feature LOC budget checker with anti-gaming rules."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from harness.checks.code_org import count_js_sloc, count_python_sloc
from harness.checks.freeze_lock import normalize_rel_posix
from harness.config import load_harness_config

LOCK_FILENAMES = {
    "uv.lock",
    "package-lock.json",
    "skills-lock.json",
    "poetry.lock",
    "yarn.lock",
    "pnpm-lock.yaml",
    "approved.lock",
    "harness_lock.sha256",
}
TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:tests|static/tests|tests_harness|"
    r"verification/formal|verification/property-tests)(?:/|$)"
)
TEST_FILE_RE = re.compile(r"\.(?:test|spec)\.[^.]+$|(?:^|/)test_[^/]+\.py$")
GENERATED_PATH_RE = re.compile(
    r"(?:^|/)(?:migrations|static/lib|static/src/lib|harness/data|"
    r"\.harness|\.audit|node_modules)(?:/|$)"
)
GENERATED_EXT_RE = re.compile(r"\.(?:snap|po|pot|min\.js|pyc)$")
LOC_EXCEPTION_RE = re.compile(r"\[loc-exception\s*:", re.IGNORECASE)


@dataclass(frozen=True)
class LocBudgetResult:
    """Structured LOC budget outcome for commit, PR, or feature checks."""

    mode: str
    ok: bool
    status: str
    auto_merge: bool
    exception_applied: bool
    added_loc: int
    deleted_loc: int
    soft_limit: int
    hard_limit: int
    files_counted: list[str]
    files_excluded: dict[str, int]
    test_sloc: int = 0
    test_ratio: float | None = None
    message: str = ""

    def to_dict(self) -> dict[str, object]:
        """Serialize LOC check result to a JSON-friendly dictionary."""
        return asdict(self)


def _classify_diff_path(rel_path: str, source_exts: set[str]) -> str:
    norm = normalize_rel_posix(rel_path)
    name_lower = Path(norm).name.lower()
    if TEST_PATH_RE.search(norm) or TEST_FILE_RE.search(norm):
        return "test_or_formal"
    if (
        name_lower in LOCK_FILENAMES
        or GENERATED_PATH_RE.search(norm)
        or GENERATED_EXT_RE.search(norm)
    ):
        return "generated_or_lock"
    if Path(norm).suffix.lower() not in source_exts:
        return "non_source"
    return "source"


def parse_unified_diff_loc(
    diff_text: str,
    *,
    source_exts: set[str] | None = None,
) -> tuple[int, int, list[str], dict[str, int]]:
    """Parse git diff -U0 applying deletion asymmetry and exclusions."""
    exts = source_exts or {".py", ".js"}
    added = 0
    deleted = 0
    counted_files: set[str] = set()
    excluded: dict[str, int] = {
        "test_or_formal": 0,
        "generated_or_lock": 0,
        "non_source": 0,
    }
    current_kind = "non_source"
    current_path = ""

    for raw in diff_text.splitlines():
        if raw.startswith("+++ "):
            target = raw[4:].strip()
            current_path = "" if target == "/dev/null" else target.removeprefix("b/")
            current_kind = (
                _classify_diff_path(current_path, exts)
                if current_path
                else "non_source"
            )
            if current_path and current_kind != "source":
                excluded[current_kind] += 1
        elif current_path and current_kind == "source":
            if raw.startswith("+") and not raw.startswith("+++") and raw[1:].strip():
                added += 1
                counted_files.add(current_path)
            elif raw.startswith("-") and not raw.startswith("---") and raw[1:].strip():
                deleted += 1

    return added, deleted, sorted(counted_files), excluded


def _run_git_diff(repo_root: Path, args: list[str]) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"git {' '.join(args)} failed")
    return proc.stdout


def _latest_commit_message(repo_root: Path) -> str:
    proc = subprocess.run(
        ["git", "log", "-1", "--pretty=%B"],
        cwd=str(repo_root),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )
    return proc.stdout if proc.returncode == 0 else ""


def _resolve_diff_text(
    repo_root: Path,
    mode: str,
    base_ref: str | None,
    staged: bool,
) -> str:
    if mode == "pr":
        ref = base_ref or "origin/main"
        try:
            return _run_git_diff(repo_root, ["diff", "-U0", f"{ref}...HEAD"])
        except RuntimeError:
            return _run_git_diff(repo_root, ["diff", "-U0", "HEAD~1..HEAD"])
    if staged:
        return _run_git_diff(repo_root, ["diff", "-U0", "--cached"])
    if base_ref:
        return _run_git_diff(repo_root, ["diff", "-U0", base_ref])
    return _run_git_diff(repo_root, ["diff", "-U0", "HEAD"])


def _has_exception_flag(*, allow_exception: bool, reason_text: str) -> bool:
    if allow_exception:
        return True
    if os.environ.get("HARNESS_LOC_EXCEPTION", "").strip() == "1":
        return True
    return bool(reason_text and LOC_EXCEPTION_RE.search(reason_text))


@dataclass(frozen=True)
class DiffCheckOptions:
    """Optional parameters controlling diff LOC evaluation."""

    base_ref: str | None = None
    staged: bool = False
    allow_exception: bool = False
    diff_text: str | None = None
    reason_text: str = ""


def check_diff_loc(
    repo_root: Path,
    *,
    mode: str = "commit",
    options: DiffCheckOptions | None = None,
) -> LocBudgetResult:
    """Evaluate commit or PR diff against soft/hard LOC limits (additions + edits)."""
    opts = options or DiffCheckOptions()
    cfg = load_harness_config(repo_root)
    loc_cfg = cfg.get("loc_limits", {})
    exts = {str(e).lower() for e in loc_cfg.get("source_extensions", [".py", ".js"])}
    soft = int(loc_cfg.get("pr_soft_loc" if mode == "pr" else "commit_soft_loc", 250))
    hard = int(loc_cfg.get("pr_hard_loc" if mode == "pr" else "commit_hard_loc", 500))

    raw_diff = (
        opts.diff_text
        if opts.diff_text is not None
        else _resolve_diff_text(repo_root, mode, opts.base_ref, opts.staged)
    )
    added, deleted, counted, excluded = parse_unified_diff_loc(
        raw_diff,
        source_exts=exts,
    )
    exc_text = opts.reason_text or (
        _latest_commit_message(repo_root) if mode == "commit" else ""
    )
    exc_active = _has_exception_flag(
        allow_exception=opts.allow_exception,
        reason_text=exc_text,
    )

    if added > hard:
        return LocBudgetResult(
            mode=mode,
            ok=exc_active,
            status="WARN_EXCEPTION" if exc_active else "FAIL",
            auto_merge=False,
            exception_applied=exc_active,
            added_loc=added,
            deleted_loc=deleted,
            soft_limit=soft,
            hard_limit=hard,
            files_counted=counted,
            files_excluded=excluded,
            message=(
                f"{mode.upper()} net additions={added} exceed hard limit {hard}"
                + (
                    "; exception active -> auto_merge disabled (manual review)."
                    if exc_active
                    else ". [AGENT-FIX] Split into smaller atomic commits/PRs."
                )
            ),
        )

    status = "WARN" if added > soft else "PASS"
    return LocBudgetResult(
        mode=mode,
        ok=True,
        status=status,
        auto_merge=True,
        exception_applied=False,
        added_loc=added,
        deleted_loc=deleted,
        soft_limit=soft,
        hard_limit=hard,
        files_counted=counted,
        files_excluded=excluded,
        message=f"{mode.upper()} net additions={added} (soft {soft}, hard {hard}).",
    )


def _measure_addon_sloc(
    addon_dir: Path,
    source_exts: set[str],
) -> tuple[int, int, list[str], dict[str, int]]:
    source_sloc = 0
    test_sloc = 0
    counted_files: list[str] = []
    excluded: dict[str, int] = {
        "test_or_formal": 0,
        "generated_or_lock": 0,
        "non_source": 0,
    }
    for file_path in sorted(addon_dir.rglob("*")):
        if not file_path.is_file():
            continue
        rel = file_path.relative_to(addon_dir).as_posix()
        suffix = file_path.suffix.lower()
        if suffix not in source_exts:
            excluded["non_source"] += 1
            continue
        if (
            rel.startswith(("migrations/", "static/lib/", "static/src/lib/"))
            or rel.endswith(".min.js")
            or rel == "__manifest__.py"
            or Path(rel).name == "__init__.py"
        ):
            excluded["generated_or_lock"] += 1
            continue
        text = file_path.read_text(encoding="utf-8", errors="replace")
        sloc = count_python_sloc(text) if suffix == ".py" else count_js_sloc(text)
        if rel.startswith(("tests/", "static/tests/")) or rel.endswith(
            (".test.js", ".spec.js")
        ):
            test_sloc += sloc
            excluded["test_or_formal"] += 1
            continue
        source_sloc += sloc
        counted_files.append(rel)
    return source_sloc, test_sloc, counted_files, excluded


def check_feature_loc(
    addon_dir: Path,
    repo_root: Path,
    *,
    allow_exception: bool = False,
) -> LocBudgetResult:
    """Evaluate total addon SLOC and enforce Test SLOC / Source SLOC >= 0.8."""
    cfg = load_harness_config(repo_root)
    loc_cfg: dict[str, Any] = cfg.get("loc_limits", {})
    exts = {str(e).lower() for e in loc_cfg.get("source_extensions", [".py", ".js"])}
    soft = int(loc_cfg.get("feature_soft_sloc", 2500))
    hard = int(loc_cfg.get("feature_hard_sloc", 4000))
    min_ratio = float(loc_cfg.get("min_test_to_source_ratio", 0.8))
    min_src = int(loc_cfg.get("min_source_sloc_for_ratio", 50))

    src_sloc, test_sloc, counted, excluded = _measure_addon_sloc(addon_dir, exts)
    ratio = round(test_sloc / src_sloc, 3) if src_sloc > 0 else None
    exc_active = _has_exception_flag(allow_exception=allow_exception, reason_text="")

    if ratio is not None and src_sloc >= min_src and ratio < min_ratio:
        return LocBudgetResult(
            mode="feature",
            ok=False,
            status="FAIL",
            auto_merge=False,
            exception_applied=False,
            added_loc=src_sloc,
            deleted_loc=0,
            soft_limit=soft,
            hard_limit=hard,
            files_counted=counted,
            files_excluded=excluded,
            test_sloc=test_sloc,
            test_ratio=ratio,
            message=(
                f"Feature {addon_dir.name!r} test/source SLOC ratio {ratio} "
                f"({test_sloc}/{src_sloc}) is below {min_ratio}. "
                "[AGENT-FIX] Add unit/integration tests."
            ),
        )

    if src_sloc > hard:
        return LocBudgetResult(
            mode="feature",
            ok=exc_active,
            status="WARN_EXCEPTION" if exc_active else "FAIL",
            auto_merge=False,
            exception_applied=exc_active,
            added_loc=src_sloc,
            deleted_loc=0,
            soft_limit=soft,
            hard_limit=hard,
            files_counted=counted,
            files_excluded=excluded,
            test_sloc=test_sloc,
            test_ratio=ratio,
            message=(
                f"Feature {addon_dir.name!r} source SLOC {src_sloc} exceeds "
                f"hard limit {hard}."
                + (
                    " Exception active."
                    if exc_active
                    else " [AGENT-FIX] Split feature."
                )
            ),
        )

    status = "WARN" if src_sloc > soft else "PASS"
    return LocBudgetResult(
        mode="feature",
        ok=True,
        status=status,
        auto_merge=True,
        exception_applied=False,
        added_loc=src_sloc,
        deleted_loc=0,
        soft_limit=soft,
        hard_limit=hard,
        files_counted=counted,
        files_excluded=excluded,
        test_sloc=test_sloc,
        test_ratio=ratio,
        message=f"Feature {addon_dir.name!r} source SLOC={src_sloc} (limit {hard}).",
    )
