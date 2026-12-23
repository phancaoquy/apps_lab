"""Stack-agnostic LOC budget checks for diffs, features, and worktrees."""

from __future__ import annotations

import ast
import os
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from harness.config import load_harness_config

LOCK_FILENAMES = {
    "uv.lock", "package-lock.json", "skills-lock.json", "poetry.lock",
    "yarn.lock", "pnpm-lock.yaml", "approved.lock", "approval_lock.json",
    "approval_lock.json.sig", "design_contract.json", "design_contract.json.sig",
    "harness_lock.sha256",
}
TEST_PATH_RE = re.compile(r"(?:^|/)(?:tests|static/tests|tests_harness|verification/formal|verification/property-tests)(?:/|$)")
TEST_FILE_RE = re.compile(r"\.(?:test|spec)\.[^.]+$|(?:^|/)test_[^/]+\.py$")
GENERATED_PATH_RE = re.compile(r"(?:^|/)(?:migrations|static/lib|static/src/lib|harness/data|\.harness|\.audit|node_modules)(?:/|$)")
GENERATED_EXT_RE = re.compile(r"\.(?:snap|po|pot|min\.js|pyc)$")
LOC_EXCEPTION_RE = re.compile(r"\[loc-exception\s*:", re.IGNORECASE)
LIMITS_BY_LIFECYCLE = {"update": 1000, "new": 4000}


@dataclass(frozen=True)
class LocBudgetResult:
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
        return asdict(self)


@dataclass(frozen=True)
class DiffCheckOptions:
    base_ref: str | None = None
    staged: bool = False
    allow_exception: bool = False
    diff_text: str | None = None
    reason_text: str = ""


def _normalize_path(path: str) -> str:
    norm = path.strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


def _classify_diff_path(rel_path: str, source_exts: set[str]) -> str:
    norm = _normalize_path(rel_path)
    name = Path(norm).name.lower()
    if TEST_PATH_RE.search(norm) or TEST_FILE_RE.search(norm):
        return "test_or_formal"
    if name in LOCK_FILENAMES or GENERATED_PATH_RE.search(norm) or GENERATED_EXT_RE.search(norm):
        return "generated_or_lock"
    return "source" if Path(norm).suffix.lower() in source_exts else "non_source"


def parse_unified_diff_loc(diff_text: str, *, source_exts: set[str] | None = None) -> tuple[int, int, list[str], dict[str, int]]:
    exts = source_exts or {".py", ".js"}
    added = deleted = 0
    files: set[str] = set()
    excluded = {"test_or_formal": 0, "generated_or_lock": 0, "non_source": 0}
    current_path, current_kind = "", "non_source"
    for raw in diff_text.splitlines():
        if raw.startswith("+++ "):
            target = raw[4:].strip()
            current_path = "" if target == "/dev/null" else target.removeprefix("b/")
            current_kind = _classify_diff_path(current_path, exts) if current_path else "non_source"
            if current_path and current_kind != "source":
                excluded[current_kind] += 1
        elif current_path and current_kind == "source":
            if raw.startswith("+") and not raw.startswith("+++") and raw[1:].strip():
                added += 1
                files.add(current_path)
            elif raw.startswith("-") and not raw.startswith("---") and raw[1:].strip():
                deleted += 1
    return added, deleted, sorted(files), excluded


def _count_python_sloc(source: str) -> int:
    lines = source.splitlines()
    doc_lines: set[int] = set()
    try:
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                body = getattr(node, "body", [])
                if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                    doc_lines.update(range(body[0].lineno, body[0].end_lineno + 1))
    except SyntaxError:
        pass
    return sum(1 for n, line in enumerate(lines, 1) if n not in doc_lines and line.strip() and not line.strip().startswith("#"))


def _count_js_sloc(source: str) -> int:
    out: list[str] = []
    i = 0
    while i < len(source):
        if source.startswith("//", i):
            end = source.find("\n", i)
            i = len(source) if end < 0 else end
        elif source.startswith("/*", i):
            end = source.find("*/", i + 2)
            chunk = source[i:] if end < 0 else source[i:end + 2]
            out.extend("\n" if c == "\n" else " " for c in chunk)
            i += len(chunk)
        elif source[i] in "'\"`":
            quote = source[i]
            out.append(quote)
            i += 1
            while i < len(source):
                c = source[i]
                out.append(c)
                i += 1
                if c == "\\" and i < len(source):
                    out.append(source[i])
                    i += 1
                elif c == quote:
                    break
        else:
            out.append(source[i])
            i += 1
    return sum(1 for line in "".join(out).splitlines() if line.strip())


def _run_git_diff(repo_root: Path, args: list[str]) -> str:
    proc = subprocess.run(["git", *args], cwd=str(repo_root), check=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or f"git {' '.join(args)} failed")
    return proc.stdout


def _resolve_diff_text(root: Path, mode: str, base: str | None, staged: bool) -> str:
    if mode == "pr":
        try:
            return _run_git_diff(root, ["diff", "-U0", f"{base or 'origin/main'}...HEAD"])
        except RuntimeError:
            return _run_git_diff(root, ["diff", "-U0", "HEAD~1..HEAD"])
    if staged:
        return _run_git_diff(root, ["diff", "-U0", "--cached"])
    return _run_git_diff(root, ["diff", "-U0", base or "HEAD"])


def _has_exception_flag(allow_exception: bool, reason_text: str) -> bool:
    return allow_exception or os.environ.get("HARNESS_LOC_EXCEPTION", "").strip() == "1" or bool(reason_text and LOC_EXCEPTION_RE.search(reason_text))


def check_diff_loc(repo_root: Path, *, mode: str = "commit", options: DiffCheckOptions | None = None) -> LocBudgetResult:
    opts = options or DiffCheckOptions()
    loc = load_harness_config(repo_root).get("loc_limits", {})
    exts = {str(e).lower() for e in loc.get("source_extensions", [".py", ".js"])}
    soft = int(loc.get("pr_soft_loc" if mode == "pr" else "commit_soft_loc", 250))
    hard = int(loc.get("pr_hard_loc" if mode == "pr" else "commit_hard_loc", 500))
    raw = opts.diff_text if opts.diff_text is not None else _resolve_diff_text(repo_root, mode, opts.base_ref, opts.staged)
    added, deleted, counted, excluded = parse_unified_diff_loc(raw, source_exts=exts)
    reason = opts.reason_text
    if not reason and mode == "commit":
        proc = subprocess.run(["git", "log", "-1", "--pretty=%B"], check=False, cwd=str(repo_root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        reason = proc.stdout if proc.returncode == 0 else ""
    exc = _has_exception_flag(opts.allow_exception, reason)
    if added > hard:
        return LocBudgetResult(mode, exc, "WARN_EXCEPTION" if exc else "FAIL", False, exc, added, deleted, soft, hard, counted, excluded, message=f"{mode.upper()} net additions={added} exceed hard limit {hard}" + ("; exception active -> auto_merge disabled (manual review)." if exc else ". [AGENT-FIX] Split into smaller atomic commits/PRs."))
    status = "WARN" if added > soft else "PASS"
    return LocBudgetResult(mode, True, status, True, False, added, deleted, soft, hard, counted, excluded, message=f"{mode.upper()} net additions={added} (soft {soft}, hard {hard}).")


def _measure_addon_sloc(addon_dir: Path, source_exts: set[str]) -> tuple[int, int, list[str], dict[str, int]]:
    source_sloc = test_sloc = 0
    counted: list[str] = []
    excluded = {"test_or_formal": 0, "generated_or_lock": 0, "non_source": 0}
    for path in sorted(addon_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(addon_dir).as_posix()
        suffix = path.suffix.lower()
        if suffix not in source_exts:
            excluded["non_source"] += 1
        elif rel.startswith(("migrations/", "static/lib/", "static/src/lib/")) or rel.endswith(".min.js") or rel == "__manifest__.py" or path.name == "__init__.py":
            excluded["generated_or_lock"] += 1
        else:
            text = path.read_text(encoding="utf-8", errors="replace")
            sloc = _count_python_sloc(text) if suffix == ".py" else _count_js_sloc(text)
            if rel.startswith(("tests/", "static/tests/")) or rel.endswith((".test.js", ".spec.js")):
                test_sloc += sloc
                excluded["test_or_formal"] += 1
            else:
                source_sloc += sloc
                counted.append(rel)
    return source_sloc, test_sloc, counted, excluded


def check_feature_loc(addon_dir: Path, repo_root: Path, *, allow_exception: bool = False) -> LocBudgetResult:
    loc: dict[str, Any] = load_harness_config(repo_root).get("loc_limits", {})
    exts = {str(e).lower() for e in loc.get("source_extensions", [".py", ".js"])}
    soft, hard = int(loc.get("feature_soft_sloc", 2500)), int(loc.get("feature_hard_sloc", 4000))
    min_ratio, min_src = float(loc.get("min_test_to_source_ratio", .8)), int(loc.get("min_source_sloc_for_ratio", 50))
    src, tests, counted, excluded = _measure_addon_sloc(addon_dir, exts)
    ratio = round(tests / src, 3) if src else None
    exc = _has_exception_flag(allow_exception, "")
    if ratio is not None and src >= min_src and ratio < min_ratio:
        return LocBudgetResult("feature", False, "FAIL", False, False, src, 0, soft, hard, counted, excluded, tests, ratio, f"Feature {addon_dir.name!r} test/source SLOC ratio {ratio} ({tests}/{src}) is below {min_ratio}. [AGENT-FIX] Add unit/integration tests.")
    if src > hard:
        return LocBudgetResult("feature", exc, "WARN_EXCEPTION" if exc else "FAIL", False, exc, src, 0, soft, hard, counted, excluded, tests, ratio, f"Feature {addon_dir.name!r} source SLOC {src} exceeds hard limit {hard}." + (" Exception active." if exc else " [AGENT-FIX] Split feature."))
    return LocBudgetResult("feature", True, "WARN" if src > soft else "PASS", True, False, src, 0, soft, hard, counted, excluded, tests, ratio, f"Feature {addon_dir.name!r} source SLOC={src} (limit {hard}).")


def _count_full_tree_sloc(root: Path, unit_rel: str) -> tuple[int, list[str], dict[str, int]]:
    total, files = 0, []
    excluded = {"test_or_formal": 0, "generated_or_lock": 0, "non_source": 0}
    unit = root / unit_rel
    for path in sorted(unit.rglob("*")) if unit.is_dir() else []:
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        kind = _classify_diff_path(rel, {".py", ".js"})
        if kind != "source":
            excluded[kind] += 1
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        total += _count_python_sloc(text) if path.suffix == ".py" else _count_js_sloc(text)
        files.append(rel)
    return total, files, excluded


def check_worktree_loc_budget(repo_root: Path, target_unit_path: str, *, base_sha: str | None = None, lifecycle_mode: str = "update") -> dict[str, Any]:
    root = repo_root.resolve()
    unit_rel = target_unit_path.strip("/").replace("\\", "/")
    hard = LIMITS_BY_LIFECYCLE.get(lifecycle_mode, 1000)
    if base_sha:
        proc = subprocess.run(["git", "diff", "-U0", base_sha, "--", unit_rel], cwd=str(root), check=False, capture_output=True, text=True, encoding="utf-8", errors="replace")
        added, deleted, files, excluded = parse_unified_diff_loc(proc.stdout)
        status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all", "--", unit_rel], cwd=str(root), check=False, capture_output=True, text=True, encoding="utf-8", errors="replace")
        for line in status.stdout.splitlines():
            if not line.startswith("?? "):
                continue
            rel = line[3:].strip().strip('"').replace("\\", "/")
            if _classify_diff_path(rel, {".py", ".js"}) != "source":
                continue
            path = root / rel
            if path.is_file():
                text = path.read_text(encoding="utf-8", errors="replace")
                added += _count_python_sloc(text) if path.suffix == ".py" else _count_js_sloc(text)
                files.append(rel)
    else:
        deleted = 0
        added, files, excluded = _count_full_tree_sloc(root, unit_rel)
    ok = added <= hard
    return {"lifecycle_mode": lifecycle_mode, "status": "PASS" if ok else "FAIL", "exit_code": 0 if ok else 1, "added_loc": added, "deleted_loc": deleted, "hard_limit": hard, "files_counted": sorted(set(files)), "files_excluded": excluded}
