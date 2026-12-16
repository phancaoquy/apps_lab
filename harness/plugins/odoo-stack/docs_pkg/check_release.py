"""AADR-08 DOCS-008 ReleaseValidate verifier (ledger, snapshot, git tag & Dual-SHA Bridge)."""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import sys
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


ZERO_HASH = "sha256:" + "0" * 64
RELEASE_TAG_RE = re.compile(r"^([a-z0-9_]+)-(\d+\.\d+\.\d+\.\d+\.\d+)$")


def _load_release_schema(repo_root: Path) -> dict[str, Any]:
    cand = repo_root / "harness" / "core" / "schemas" / "module_releases.v1.json"
    if not cand.is_file():
        cand = Path(__file__).resolve().parents[3] / "core" / "schemas" / "module_releases.v1.json"
    return json.loads(cand.read_text(encoding="utf-8"))


def _entry_hash(entry: dict[str, Any]) -> str:
    pkg = _pkg()
    return pkg.sha256_text(pkg.canonical_json({k: v for k, v in entry.items() if k != "entry_hash"}))


def _main_branch_ref(root: Path) -> str | None:
    pkg = _pkg()
    cfg = pkg.load_odoo_docs_config(root)
    base = cfg["default_branch"]
    if pkg.git_out(root, "show-ref", "--verify", f"refs/heads/{base}")[0] == 0:
        return base
    if pkg.git_out(root, "show-ref", "--verify", f"refs/remotes/origin/{base}")[0] == 0:
        return f"origin/{base}"
    return None


def _check_ledger_entry(root: Path, entry: dict[str, Any], idx: int, state: dict[str, Any]) -> list[str]:
    pkg = _pkg()
    validator: Draft202012Validator = state["validator"]
    errs = [f"DOCS-008: module_releases line {idx} schema: {e.message}" for e in validator.iter_errors(entry)]
    if errs:
        return errs
    expected_prev = state["prev_hash"]
    if idx == 1:
        if entry["prev_entry_hash"] not in {None, ZERO_HASH}:
            errs.append("DOCS-008: module_releases line 1 prev_entry_hash must be null or genesis zeros")
    elif entry["prev_entry_hash"] != expected_prev:
        errs.append(f"DOCS-008: module_releases line {idx} prev_entry_hash mismatch")
    if entry["entry_hash"] != _entry_hash(entry):
        errs.append(f"DOCS-008: module_releases line {idx} entry_hash mismatch")
    state["prev_hash"] = entry["entry_hash"]

    unit = str(entry["target_unit"])
    ver = str(entry["version"])
    vkey = pkg.version_key(ver)
    prev_ver = state["last_ver"].get(unit)
    if prev_ver is not None and vkey <= prev_ver:
        errs.append(f"DOCS-008: non-monotonic release version {ver} for {unit}")
    state["last_ver"][unit] = vkey

    snap_p = root / "docs" / "06_project" / "modules" / unit / "releases" / f"{ver}.facts.json"
    if not snap_p.is_file():
        errs.append(f"DOCS-008: missing release snapshot {snap_p.name}")
    elif pkg.sha256_text(snap_p.read_text(encoding="utf-8")) != entry["facts_sha256"]:
        errs.append(f"DOCS-008: facts_sha256 mismatch on {snap_p.name}")
    return errs


def _check_manifest_mr_diff(root: Path, entry: dict[str, Any], m_sha: str, r_sha: str) -> list[str]:
    pkg = _pkg()
    unit = str(entry["target_unit"])
    tier, _ = pkg.resolve_addon_dir(root, unit)
    m_rel = f"02_modules/{tier}/{unit}/__manifest__.py"
    rc_m, m_txt = pkg.git_out(root, "show", f"{m_sha}:{m_rel}")
    rc_r, r_txt = pkg.git_out(root, "show", f"{r_sha}:{m_rel}")
    if rc_m != 0 or rc_r != 0:
        return [f"DOCS-008: unable to read {m_rel} at M or R via git show"]
    m_dict = ast.literal_eval(m_txt)
    r_dict = ast.literal_eval(r_txt)
    if str(r_dict.get("version")) != entry["version"]:
        return [f"DOCS-008: tag tree __manifest__.py version {r_dict.get('version')!r} != {entry['version']!r}"]
    bump = ((entry.get("stack_extensions") or {}).get("odoo_stack") or {}).get("bump_level")
    if bump == "initial" and m_dict != r_dict:
        return [f"DOCS-008: initial release {entry['git_tag']} mutated __manifest__.py between M and R"]
    if {k: v for k, v in m_dict.items() if k != "version"} != {k: v for k, v in r_dict.items() if k != "version"}:
        return [f"DOCS-008: release commit M..R modified non-version keys in {m_rel}"]
    return []


def _check_git_tag(root: Path, entry: dict[str, Any], main_ref: str | None) -> list[str]:
    pkg = _pkg()
    tag = str(entry["git_tag"])
    rc_type, obj_type = pkg.git_out(root, "cat-file", "-t", f"refs/tags/{tag}")
    if rc_type != 0:
        return [f"DOCS-008: missing git release tag {tag}"]
    if obj_type != "tag":
        return [f"DOCS-008: release tag {tag} must be an annotated tag"]
    _, tag_body = pkg.git_out(root, "for-each-ref", f"refs/tags/{tag}", "--format=%(contents)")
    if f"entry_hash={entry['entry_hash']}" not in tag_body or f"facts_sha256={entry['facts_sha256']}" not in tag_body:
        return [f"DOCS-008: annotated tag {tag} missing matching entry_hash or facts_sha256"]
    rc_r, r_sha = pkg.git_out(root, "rev-parse", f"refs/tags/{tag}^{{commit}}")
    if rc_r != 0:
        return [f"DOCS-008: unable to resolve commit for tag {tag}"]
    errs: list[str] = []
    if main_ref and pkg.git_out(root, "merge-base", "--is-ancestor", r_sha, main_ref)[0] != 0:
        errs.append(f"DOCS-008: tag {tag} commit {r_sha[:8]} is not an ancestor of {main_ref}")
    _, r_parent = pkg.git_out(root, "rev-parse", f"{r_sha}^1")
    if r_parent != entry["merged_main_sha"]:
        errs.append(f"DOCS-008: tag {tag} parent(R)={r_parent[:8]} != merged_main_sha")
    errs.extend(_check_manifest_mr_diff(root, entry, str(entry["merged_main_sha"]), r_sha))
    return errs


def validate_releases(repo_root: Path, *, bridge: Any = None) -> list[str]:
    """Validate module_releases.jsonl, snapshots, and annotated git tags (DOCS-008)."""
    _ = bridge
    pkg = _pkg()
    root = repo_root.resolve()
    ledger = root / "docs" / "06_project" / "module_releases.jsonl"
    errors: list[str] = []
    expected_tags: set[str] = set()
    in_git = pkg.git_out(root, "rev-parse", "--is-inside-work-tree")[0] == 0
    main_ref = _main_branch_ref(root) if in_git else None

    if ledger.is_file():
        state: dict[str, Any] = {"prev_hash": None, "last_ver": {}, "validator": Draft202012Validator(_load_release_schema(root))}
        for idx, raw in enumerate(ledger.read_text(encoding="utf-8").splitlines(), 1):
            if not raw.strip():
                continue
            try:
                entry = json.loads(raw)
            except json.JSONDecodeError as exc:
                errors.append(f"DOCS-008: invalid JSON on module_releases line {idx}: {exc}")
                continue
            expected_tags.add(str(entry.get("git_tag") or ""))
            line_errs = _check_ledger_entry(root, entry, idx, state)
            errors.extend(line_errs)
            if in_git and not line_errs:
                errors.extend(_check_git_tag(root, entry, main_ref))

    if in_git:
        _, tag_out = pkg.git_out(root, "tag")
        for tag in tag_out.splitlines():
            if RELEASE_TAG_RE.match(tag.strip()) and tag.strip() not in expected_tags:
                errors.append(f"DOCS-008: orphan release tag outside ledger: {tag.strip()}")
    return errors


def run_release_validate(context: dict[str, Any]) -> list[str]:
    """ReleaseValidate hook entrypoint for bridge_validator and check_project_state."""
    root = Path(str(context["repo_root"])).resolve()
    return validate_releases(root, bridge=context.get("bridge"))
