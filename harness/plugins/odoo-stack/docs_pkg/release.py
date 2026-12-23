"""Atomic AADR-08 transactional module release engine and AADR-08 hook."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator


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


CATEGORY_TITLES = {
    "breaking": "Breaking Changes",
    "removal": "Removals",
    "feature": "Features",
    "bugfix": "Bugfixes",
    "doc": "Documentation",
    "misc": "Miscellaneous",
}
VER_LINE_RE = re.compile(r"""(["']version["']\s*:\s*["'])([^"']+)(["'])""")


def _rewrite_manifest_version(manifest_path: Path, new_ver: str) -> None:
    text = manifest_path.read_text(encoding="utf-8")
    updated, count = VER_LINE_RE.subn(rf"\g<1>{new_ver}\g<3>", text, count=1)
    if count != 1:
        raise ValueError(f"Could not locate single 'version' key in {manifest_path}")
    manifest_path.write_text(updated.replace("\r\n", "\n"), encoding="utf-8", newline="\n")


def _build_history_entry(ver: str, date_str: str, diff: dict[str, Any]) -> str:
    pkg = _pkg()
    lines = [f"## {ver} ({date_str})", ""]
    by_cat: dict[str, list[dict[str, str]]] = {}
    for frag in diff.get("fragments", []):
        by_cat.setdefault(frag["category"], []).append(frag)
    for cat in pkg.CATEGORY_ORDER:
        items = by_cat.get(cat)
        if items:
            lines.extend([f"**{CATEGORY_TITLES[cat]}**", ""])
            lines.extend(f"- {item['text']}" for item in items)
            lines.append("")
    delta = diff.get("delta_lines") or []
    lines.extend(["**Technical delta** (generated)", ""])
    if delta:
        lines.extend(f"- {ln}" for ln in delta)
    else:
        lines.append("- No semantic schema changes.")
    return "\n".join(lines).rstrip("\n") + "\n"


def _format_history_prettier(history_path: Path, repo_root: Path | None) -> None:
    if repo_root is None:
        return
    bin_name = "prettier.cmd" if sys.platform.startswith("win") else "prettier"
    prettier_exe = repo_root / "node_modules" / ".bin" / bin_name
    cfg_path = repo_root / "prettier.config.cjs"
    if not (prettier_exe.is_file() and cfg_path.is_file()):
        return
    subprocess.run(
        [str(prettier_exe), "--config", str(cfg_path), "--write", str(history_path)],
        cwd=str(repo_root),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    normalized = history_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    history_path.write_text(normalized, encoding="utf-8", newline="\n")


def _prepend_history(
    history_path: Path,
    entry_md: str,
    repo_root: Path | None = None,
) -> None:
    existing = (
        history_path.read_text(encoding="utf-8").replace("\r\n", "\n").strip("\n")
        if history_path.is_file()
        else ""
    )
    entry_clean = entry_md.replace("\r\n", "\n").strip("\n")
    combined = f"{entry_clean}\n\n{existing}\n" if existing else f"{entry_clean}\n"
    history_path.write_text(combined, encoding="utf-8", newline="\n")
    _format_history_prettier(history_path, repo_root)


def _entry_hash(entry: dict[str, Any]) -> str:
    pkg = _pkg()
    return pkg.sha256_text(pkg.canonical_json({k: v for k, v in entry.items() if k != "entry_hash"}))


def _prev_ledger_hash(ledger_path: Path) -> str | None:
    if not ledger_path.is_file():
        return None
    lines = [ln for ln in ledger_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not lines:
        return None
    return str(json.loads(lines[-1])["entry_hash"])


def _validate_ledger_entry(repo_root: Path, entry: dict[str, Any]) -> None:
    spath = repo_root / "harness" / "core" / "schemas" / "module_releases.v1.json"
    if not spath.is_file():
        spath = Path(__file__).resolve().parents[3] / "core" / "schemas" / "module_releases.v1.json"
    schema = json.loads(spath.read_text(encoding="utf-8"))
    errs = [e.message for e in Draft202012Validator(schema).iter_errors(entry)]
    if errs:
        raise ValueError(f"Ledger entry schema invalid: {'; '.join(errs)}")


def _rollback_tx(root: Path, pre_head: str, git_tag: str) -> None:
    pkg = _pkg()
    pkg.git_out(root, "tag", "-d", git_tag)
    subprocess.run(["git", "reset", "--hard", pre_head], cwd=str(root), check=False, capture_output=True)
    subprocess.run(["git", "clean", "-fd", "--", "docs/06_project/modules", "02_modules"], cwd=str(root), check=False, capture_output=True)


def _commit_and_tag(
    root: Path,
    unit: str,
    ver: str,
    tag_ctx: dict[str, Any],
) -> str:
    pkg = _pkg()
    subprocess.run(["git", "add", "--", "02_modules", "docs/06_project"], cwd=str(root), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", f"chore(release): {unit} {ver}"], cwd=str(root), check=True, capture_output=True)
    _, r_sha = pkg.git_out(root, "rev-parse", "HEAD")
    if tag_ctx.get("fail_after_stage") == "commit":
        raise RuntimeError("simulated_midflight: after commit R")
    tag_msg = f"release {tag_ctx['git_tag']}\nentry_hash={tag_ctx['entry_hash']}\nfacts_sha256={tag_ctx['facts_sha256']}"
    subprocess.run(["git", "tag", "-a", tag_ctx["git_tag"], "-m", tag_msg, r_sha], cwd=str(root), check=True, capture_output=True)
    if tag_ctx.get("fail_after_stage") == "tag":
        raise RuntimeError("simulated_midflight: after tag")
    return r_sha


def _execute_release_tx(root: Path, addon_dir: Path, tier: str, ctx: dict[str, Any]) -> str:
    pkg = _pkg()
    facts_mod = pkg.load_sibling("facts")
    render_mod = pkg.load_sibling("render")
    agg_mod = pkg.load_sibling("aggregate")
    unit = str(ctx["target_unit"])
    ver = str(ctx["version"])
    diff = ctx["diff"]
    if diff["required_bump"] != "initial":
        _rewrite_manifest_version(addon_dir / "__manifest__.py", ver)
    _prepend_history(
        addon_dir / "readme" / "HISTORY.md",
        _build_history_entry(ver, ctx["date_str"], diff),
        repo_root=root,
    )
    nf_dir = addon_dir / "readme" / "newsfragments"
    for frag_p in list(nf_dir.glob("*.md")) if nf_dir.is_dir() else []:
        if frag_p.is_file():
            frag_p.unlink()
    render_mod.render_readme(addon_dir, root, series=ctx["series"])
    post_facts = facts_mod.extract_facts(addon_dir, target_unit=unit, repo_root=root)
    snap_json = facts_mod.facts_to_json(post_facts)
    mod_docs = root / "docs" / "06_project" / "modules" / unit
    (mod_docs / "releases").mkdir(parents=True, exist_ok=True)
    (mod_docs / "releases" / f"{ver}.facts.json").write_text(snap_json, encoding="utf-8", newline="\n")
    (mod_docs / "REFERENCE.md").write_text(render_mod.render_reference_md(post_facts), encoding="utf-8", newline="\n")
    agg_mod.aggregate_docs(root, source="release", write=True)

    facts_sha = pkg.sha256_text(snap_json)
    ledger_p = root / "docs" / "06_project" / "module_releases.jsonl"
    ledger_p.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "schema_version": 1,
        "event": "release",
        "prev_entry_hash": _prev_ledger_hash(ledger_p),
        "task_id": ctx["task_id"],
        "target_unit": unit,
        "version": ver,
        "git_tag": ctx["git_tag"],
        "approved_worktree_sha": ctx["worktree_sha"],
        "merged_main_sha": ctx["merged_sha"],
        "facts_sha256": facts_sha,
        "stack_extensions": {
            "odoo_stack": {
                "tier": tier,
                "bump_level": diff["required_bump"],
                "prev_version": diff["prev_version"],
                "security_changed": diff["security_changed"],
                "source_sha256": post_facts["source_sha256"],
                "facts_sha256": facts_sha,
                "released_at": ctx["date_str"],
                "released_by": ctx["by"],
                "fragments": [f["filename"].removesuffix(".md") for f in diff["fragments"]],
            }
        },
    }
    entry["entry_hash"] = _entry_hash(entry)
    _validate_ledger_entry(root, entry)
    with ledger_p.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
    if ctx.get("fail_after_stage") == "files":
        raise RuntimeError("simulated_midflight: after file edits")
    return _commit_and_tag(root, unit, ver, {"git_tag": ctx["git_tag"], "entry_hash": entry["entry_hash"], "facts_sha256": facts_sha, "fail_after_stage": ctx.get("fail_after_stage")})


def release_module(repo_root: Path, target_unit: str, options: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
    """Validate DOCS-001..007 and atomically release + tag an Odoo addon (rolling back on error)."""
    opts = {**(options or {}), **kwargs}
    pkg = _pkg()
    facts_mod = pkg.load_sibling("facts")
    diff_mod = pkg.load_sibling("diff")
    gate_mod = pkg.load_sibling("gate")
    root = repo_root.resolve()
    tier, addon_dir = pkg.resolve_addon_dir(root, target_unit)
    dry_run = bool(opts.get("dry_run", False))
    by = opts.get("by")
    if not dry_run and not by:
        return {"status": "FAIL", "exit_code": 1, "violations": [{"rule_id": "DOCS-008", "severity": "ERROR", "path": target_unit, "message": "--by is required for non-dry-run release"}]}

    chk = gate_mod.check_docs(root, target_unit, deployed_baseline=opts.get("deployed_baseline"), target_env=opts.get("target_env"), end_of_task=True)
    if not chk["passed"]:
        return {"status": "FAIL", "exit_code": chk["exit_code"], "violations": chk["violations"]}
    working = facts_mod.extract_facts(addon_dir, target_unit=target_unit, repo_root=root)
    snap_p = pkg.latest_snapshot_path(root, target_unit)
    snap = json.loads(snap_p.read_text(encoding="utf-8")) if snap_p is not None else None
    diff = diff_mod.diff_facts(snap, working, addon_dir=addon_dir)
    if diff["required_bump"] == "none":
        return {"status": "FAIL", "exit_code": 1, "bump_level": "none", "violations": [{"rule_id": "DOCS-004", "severity": "ERROR", "path": target_unit, "message": "No source or fragment changes to release"}]}
    target_ver = diff["next_version"]
    expected_ver = opts.get("approved_target_version")
    if expected_ver is not None and expected_ver != target_ver:
        return {"status": "FAIL", "exit_code": 1, "violations": [{"rule_id": "DOCS-008", "severity": "ERROR", "path": target_unit, "message": f"computed version {target_ver} != approved_target_version {expected_ver}"}]}
    if dry_run:
        return {"status": "DRY_RUN", "exit_code": 0, "version": target_ver, "bump_level": diff["required_bump"], "security_changed": diff["security_changed"], "violations": []}

    rc_h, pre_head = pkg.git_out(root, "rev-parse", "HEAD")
    if rc_h != 0:
        raise RuntimeError("docs release requires a git repository")
    git_tag = f"{target_unit}-{target_ver}"
    ctx = {
        "target_unit": target_unit, "version": target_ver, "series": working["series"], "diff": diff,
        "git_tag": git_tag, "date_str": str(opts.get("date_str") or datetime.now(UTC).date().isoformat()),
        "by": str(by), "task_id": str(opts.get("task_id") or "T-MANUAL"),
        "worktree_sha": str(opts.get("approved_worktree_sha") or pre_head),
        "merged_sha": str(opts.get("merged_main_sha") or pre_head),
        "fail_after_stage": opts.get("fail_after_stage"),
    }
    try:
        r_sha = _execute_release_tx(root, addon_dir, tier, ctx)
    except (RuntimeError, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        _rollback_tx(root, pre_head, git_tag)
        raise
    return {"status": "PASS", "exit_code": 0, "version": target_ver, "bump_level": diff["required_bump"], "git_tag": git_tag, "release_commit_sha": r_sha, "artifacts": {"snapshot": f"docs/06_project/modules/{target_unit}/releases/{target_ver}.facts.json", "ledger": "docs/06_project/module_releases.jsonl"}}


def run_aadr08(context: dict[str, Any]) -> dict[str, Any]:
    """AADR-08 hook handler for Atomic Merge-Train (supports Branch A SKIP & Branch B release)."""
    pkg = _pkg()
    facts_mod = pkg.load_sibling("facts")
    diff_mod = pkg.load_sibling("diff")
    root = Path(str(context["repo_root"])).resolve()
    unit = str(context["target_unit"])
    _, addon_dir = pkg.resolve_addon_dir(root, unit)
    working = facts_mod.extract_facts(addon_dir, target_unit=unit, repo_root=root)
    snap_p = pkg.latest_snapshot_path(root, unit)
    snap = json.loads(snap_p.read_text(encoding="utf-8")) if snap_p is not None else None
    diff = diff_mod.diff_facts(snap, working, addon_dir=addon_dir)
    if diff["required_bump"] == "none" and context.get("approved_target_version") is None:
        return {"status": "SKIP", "exit_code": 0, "artifacts": {}}
    return release_module(root, unit, options=context)
