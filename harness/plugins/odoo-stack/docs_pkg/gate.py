"""AADR-08 deterministic DOCS-001..007, 009 rules and VerifyFast/EndOfTask hooks."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def _pkg() -> Any:
    pkg_name = "_aadr08_docs_pkg"
    if pkg_name not in sys.modules:
        init_path = Path(__file__).resolve().parent / "__init__.py"
        spec = importlib.util.spec_from_file_location(pkg_name, init_path, submodule_search_locations=[str(init_path.parent)])
        if spec is None or spec.loader is None:
            raise ImportError("Cannot load _aadr08_docs_pkg")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[pkg_name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[pkg_name]


@dataclass(frozen=True)
class _GraceState:
    in_grace: bool
    prior_releases: int
    main_commits: int | None


def _count_ledger_releases(repo_root: Path, unit: str) -> int:
    ledger = repo_root / "docs" / "06_project" / "module_releases.jsonl"
    if not ledger.is_file():
        return 0
    count = 0
    for line in ledger.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("event") == "release" and row.get("target_unit") == unit:
            count += 1
    return count


def compute_grace_state(repo_root: Path, addon_dir: Path, unit: str) -> _GraceState:
    """Evaluate Module Initiate Grace strictly against config.git.default_branch + ledger."""
    pkg = _pkg()
    prior = _count_ledger_releases(repo_root, unit)
    cfg = pkg.load_odoo_docs_config(repo_root)
    base_branch = cfg["default_branch"]
    rc_git, _ = pkg.git_out(repo_root, "rev-parse", "--is-inside-work-tree")
    if rc_git != 0:
        return _GraceState(in_grace=False, prior_releases=prior, main_commits=None)
    rc_head, _ = pkg.git_out(repo_root, "show-ref", "--verify", f"refs/heads/{base_branch}")
    if rc_head == 0:
        main_ref = base_branch
    else:
        rc_rem, _ = pkg.git_out(repo_root, "show-ref", "--verify", f"refs/remotes/origin/{base_branch}")
        if rc_rem != 0:
            return _GraceState(in_grace=False, prior_releases=prior, main_commits=None)
        main_ref = f"origin/{base_branch}"
    try:
        rel_addon = addon_dir.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return _GraceState(in_grace=True, prior_releases=prior, main_commits=0)
    rc_cnt, cnt_str = pkg.git_out(repo_root, "rev-list", "--count", main_ref, "--", rel_addon)
    main_commits = int(cnt_str) if rc_cnt == 0 and cnt_str.isdigit() else 0
    return _GraceState(in_grace=(main_commits == 0 and prior == 0), prior_releases=prior, main_commits=main_commits)


def _v(rule_id: str, severity: str, rel: str, msg: str) -> dict[str, Any]:
    return {"rule_id": rule_id, "severity": severity, "path": rel, "message": msg}


def _check_docs_001(addon_dir: Path, unit_rel: str, grace: _GraceState, end_of_task: bool) -> list[dict[str, Any]]:
    sev = "WARN" if (grace.in_grace and not end_of_task) else "ERROR"
    suffix = " (initiate-bypass)" if sev == "WARN" else ""
    out: list[dict[str, Any]] = []
    for fname in ("DESCRIPTION.md", "USAGE.md"):
        fpath = addon_dir / "readme" / fname
        if not fpath.is_file() or not fpath.read_text(encoding="utf-8").strip():
            out.append(_v("DOCS-001", sev, f"{unit_rel}/readme/{fname}", f"Missing or empty readme/{fname}{suffix}"))
    if grace.prior_releases >= 1:
        hpath = addon_dir / "readme" / "HISTORY.md"
        if not hpath.is_file() or not hpath.read_text(encoding="utf-8").strip():
            out.append(_v("DOCS-001", sev, f"{unit_rel}/readme/HISTORY.md", f"Missing or empty readme/HISTORY.md after first release{suffix}"))
    return out


def _check_released_diff_and_frags(
    repo_root: Path,
    addon_dir: Path,
    facts: dict[str, Any],
    opts: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    pkg = _pkg()
    diff_mod = pkg.load_sibling("diff")
    unit = str(facts["target_unit"])
    unit_rel = str(opts["unit_rel"])
    grace: _GraceState = opts["grace"]
    snap_path = pkg.latest_snapshot_path(repo_root, unit)
    if snap_path is None:
        return [], None
    snap = json.loads(snap_path.read_text(encoding="utf-8"))
    out: list[dict[str, Any]] = []
    if facts["manifest"]["version"] != snap["manifest"]["version"]:
        out.append(_v("DOCS-003", "ERROR", f"{unit_rel}/__manifest__.py", f"Manifest version {facts['manifest']['version']} differs from released {snap['manifest']['version']}"))
    diff = diff_mod.diff_facts(snap, facts, addon_dir=addon_dir)
    if opts["fast_only"] and (opts.get("edited_path") is not None or opts.get("stage") == "AADR04_DEBUG_GATE"):
        return out, snap
    sev = "WARN" if (grace.in_grace and not opts["end_of_task"]) else "ERROR"
    frags, frag_errs = pkg.parse_newsfragments(addon_dir)
    for err in frag_errs:
        out.append(_v("DOCS-005", sev, f"{unit_rel}/readme/newsfragments", err))
    if diff["source_changed"] and not frags and not frag_errs:
        out.append(_v("DOCS-004", sev, f"{unit_rel}/readme/newsfragments", "Source changed since latest release without newsfragment"))
    cats = {f["category"] for f in frags}
    if diff["required_bump"] == "minor" and not cats.intersection({"feature", "breaking", "removal"}):
        out.append(_v("DOCS-005", sev, f"{unit_rel}/readme/newsfragments", "required_bump=minor requires at least one feature fragment"))
    elif diff["required_bump"] == "major" and not cats.intersection({"breaking", "removal"}):
        out.append(_v("DOCS-005", sev, f"{unit_rel}/readme/newsfragments", "required_bump=major requires at least one breaking or removal fragment"))
    return out, snap


def _valid_migrations_in_range(addon_dir: Path, base_ver: str | None, new_ver: str) -> bool:
    pkg = _pkg()
    mig_root = addon_dir / "migrations"
    if not mig_root.is_dir():
        return False
    b_key = pkg.version_key(base_ver) if base_ver else ()
    n_key = pkg.version_key(new_ver)
    found_latest = False
    found_in_range = False
    for vdir in sorted(p for p in mig_root.iterdir() if p.is_dir()):
        vkey = pkg.version_key(vdir.name)
        if not vkey:
            continue
        has_script = any(
            (vdir / sname).is_file() and "def migrate(" in (vdir / sname).read_text(encoding="utf-8")
            for sname in ("pre-migrate.py", "post-migrate.py")
        )
        if not has_script:
            continue
        if vkey == n_key:
            found_latest = True
        if b_key < vkey <= n_key:
            found_in_range = True
    return found_in_range and (found_latest or base_ver is None)


def _check_docs_006(repo_root: Path, addon_dir: Path, facts: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
    pkg = _pkg()
    diff_mod = pkg.load_sibling("diff")
    unit_rel = str(ctx["unit_rel"])
    unit = str(facts["target_unit"])
    snap = ctx.get("snap")
    base_tag = ctx.get("deployed_baseline")
    out: list[dict[str, Any]] = []
    if base_tag in {"none", "initial_uninstalled"} or snap is None:
        return out
    base_snap = snap
    if base_tag:
        cand = repo_root / "docs" / "06_project" / "modules" / unit / "releases" / f"{base_tag}.facts.json"
        if not cand.is_file():
            cand = repo_root / "docs" / "06_project" / "modules" / unit / "releases" / f"{base_tag.removeprefix(unit + '-')}.facts.json"
        if cand.is_file():
            base_snap = json.loads(cand.read_text(encoding="utf-8"))
    elif not ctx.get("target_env"):
        out.append(_v("DOCS-006", "WARN", unit_rel, "baseline_fallback: using latest snapshot without --deployed-baseline or target_env"))
    diff = diff_mod.diff_facts(base_snap, facts, addon_dir=addon_dir)
    schema_breaking = [b for b in diff["breaking_changes"] if b.startswith(("Removed model", "Removed field", "Added required field", "Changed field"))]
    if not schema_breaking:
        return out
    new_ver = diff["next_version"]
    if not _valid_migrations_in_range(addon_dir, base_snap["manifest"]["version"], new_ver):
        out.append(_v("DOCS-006", "ERROR", f"{unit_rel}/migrations/{new_ver}", f"Major schema break requires non-empty pre/post-migrate.py for ({base_snap['manifest']['version']}, {new_ver}]"))
    if not (addon_dir / "tests" / "ac" / "pre_upgrade_seed.json").is_file():
        out.append(_v("DOCS-006", "ERROR", f"{unit_rel}/tests/ac/pre_upgrade_seed.json", "Major schema break requires tests/ac/pre_upgrade_seed.json"))
    return out


def _check_docs_002_and_007(repo_root: Path, addon_dir: Path, facts: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
    pkg = _pkg()
    render_mod = pkg.load_sibling("render")
    unit_rel = str(ctx["unit_rel"])
    snap = ctx.get("snap")
    grace: _GraceState = ctx["grace"]
    out: list[dict[str, Any]] = []
    sev2 = "WARN" if (grace.in_grace and not ctx["end_of_task"]) else "ERROR"
    dry_root = ctx.get("dry_run_root") or Path(tempfile.mkdtemp(prefix="docs002_"))
    cleanup = ctx.get("dry_run_root") is None
    try:
        expected = render_mod.render_readme(addon_dir, repo_root, series=facts["series"], dry_run_dir=dry_root)
    finally:
        if cleanup and dry_root.exists():
            shutil.rmtree(dry_root, ignore_errors=True)
    readme_p = addon_dir / "README.rst"
    actual = readme_p.read_text(encoding="utf-8").replace("\r\n", "\n") if readme_p.is_file() else ""
    if not actual or (expected and actual != expected):
        out.append(_v("DOCS-002", sev2, f"{unit_rel}/README.rst", "README.rst missing or drifts from oca-gen-addon-readme render"))
    if snap is not None:
        ref_p = repo_root / "docs" / "06_project" / "modules" / str(facts["target_unit"]) / "REFERENCE.md"
        if ref_p.is_file() and ref_p.read_text(encoding="utf-8").replace("\r\n", "\n") != render_mod.render_reference_md(snap):
            out.append(_v("DOCS-007", "ERROR", str(ref_p), "REFERENCE.md differs from latest release snapshot render"))
    return out


def check_docs(repo_root: Path, target_unit: str, options: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
    """Run deterministic DOCS-001..007, 009 checks returning structured report + exit code."""
    opts = {**(options or {}), **kwargs}
    fast_only = bool(opts.get("fast_only", False))
    end_of_task = bool(opts.get("end_of_task", False))
    pkg = _pkg()
    facts_mod = pkg.load_sibling("facts")
    root = repo_root.resolve()
    raw_udir = opts.get("unit_dir")
    if raw_udir and Path(str(raw_udir)).is_dir():
        addon_dir = Path(str(raw_udir)).resolve()
    else:
        _, addon_dir = pkg.resolve_addon_dir(root, target_unit)
    try:
        unit_rel = addon_dir.resolve().relative_to(root).as_posix()
    except ValueError:
        unit_rel = addon_dir.name
    grace = compute_grace_state(root, addon_dir, target_unit)
    try:
        facts = facts_mod.extract_facts(addon_dir, target_unit=target_unit, repo_root=root)
    except pkg.DocsParseError as exc:
        return {"passed": False, "exit_code": 2, "in_grace": grace.in_grace, "violations": [_v("DOCS-009", "ERROR", unit_rel, str(exc))]}

    series = facts["series"]
    violations = _check_docs_001(addon_dir, unit_rel, grace, end_of_task)
    ver = facts["manifest"]["version"]
    if not ver.startswith(f"{series}."):
        violations.append(_v("DOCS-003", "ERROR", f"{unit_rel}/__manifest__.py", f"Manifest version {ver} must begin with series {series}."))
    if grace.prior_releases == 0:
        if ver != f"{series}.1.0.0":
            violations.append(_v("DOCS-003", "ERROR", f"{unit_rel}/__manifest__.py", f"Pre-first-release version must equal {series}.1.0.0 (got {ver})"))
        snap = None
    else:
        rel_viols, snap = _check_released_diff_and_frags(
            root, addon_dir, facts, {"unit_rel": unit_rel, "grace": grace, "fast_only": fast_only, "edited_path": opts.get("edited_path"), "stage": opts.get("stage"), "end_of_task": end_of_task}
        )
        violations.extend(rel_viols)
    if not fast_only:
        ctx = {"unit_rel": unit_rel, "grace": grace, "end_of_task": end_of_task, "dry_run_root": opts.get("dry_run_root"), "snap": snap, "deployed_baseline": opts.get("deployed_baseline"), "target_env": opts.get("target_env")}
        violations.extend(_check_docs_002_and_007(root, addon_dir, facts, ctx))
        violations.extend(_check_docs_006(root, addon_dir, facts, ctx))
    has_err = any(v["severity"] == "ERROR" for v in violations)
    return {"passed": not has_err, "exit_code": 1 if has_err else 0, "in_grace": grace.in_grace, "violations": violations}


def run_verify_fast(context: dict[str, Any]) -> dict[str, Any]:
    """VerifyFast hook entrypoint (DOCS-001, 003, 004, 005; single-file & debug-gate aware)."""
    res = check_docs(
        Path(str(context["repo_root"])),
        str(context["target_unit"]),
        unit_dir=context.get("unit_dir"),
        edited_path=context.get("edited_path"),
        stage=context.get("stage"),
        fast_only=True,
    )
    return {"status": "PASS" if res["passed"] else "FAIL", "exit_code": res["exit_code"], "violations": res["violations"]}


def run_end_of_task(context: dict[str, Any]) -> dict[str, Any]:
    """EndOfTask hook entrypoint (DOCS-001..007 incl. DOCS-002 in .harness/tmp/<tid>/ and DOCS-006)."""
    root = Path(str(context["repo_root"])).resolve()
    tid = str(context.get("task_id") or "tmp")
    res = check_docs(
        root,
        str(context["target_unit"]),
        deployed_baseline=context.get("deployed_baseline"),
        target_env=context.get("target_env"),
        dry_run_root=root / ".harness" / "tmp" / tid / "docs_check",
        end_of_task=True,
    )
    return {"status": "PASS" if res["passed"] else "FAIL", "exit_code": res["exit_code"], "violations": res["violations"]}
