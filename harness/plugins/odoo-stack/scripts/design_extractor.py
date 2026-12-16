"""AADR-02 Two-Layer Odoo Design Extractor and HITL-2 OpenDesign Sign-Off."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from harness.core.fsm.store import StateStore, resolve_harness_dir

SCSS_VAR_RE = re.compile(r"^\s*(\$o-[a-zA-Z0-9_-]+)\s*:\s*(.+?)\s*(?:!default)?\s*;\s*(?://.*)?$")
MAX_COLS_RE = re.compile(r"\bmaxCols\s*:\s*(\d+)")
VAR_REF_RE = re.compile(r"^\$o-[a-zA-Z0-9_-]+$")
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")
DIM_RE = re.compile(r"^-?\d+(?:\.\d+)?(?:px|rem|em|vh|ch|%)?$")

SCSS_REL_PATHS = (
    "addons/web/static/src/scss/pre_variables.scss",
    "addons/web/static/src/scss/primary_variables.scss",
    "addons/web/static/src/scss/secondary_variables.scss",
)
FORM_GROUP_REL = "addons/web/static/src/views/form/form_group/form_group.js"
BRAND_KEYS = {"$o-brand-odoo", "$o-brand-primary", "$o-brand-secondary", "$o-brand-lightsecondary", "$o-community-color", "$o-enterprise-color", "$o-enterprise-action-color", "$o-action"}
SEMANTIC_KEYS = {"$o-success", "$o-info", "$o-warning", "$o-danger"}
SSH_NAMESPACE = "odoo-harness-design"


def _canon(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _sha256_bytes(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def _source_digest(files: list[tuple[str, bytes]]) -> str:
    hasher = hashlib.sha256()
    for rel, raw in sorted(files, key=lambda item: item[0]):
        norm = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        hasher.update(rel.encode("utf-8") + b"\x00" + norm + b"\x00")
    return "sha256:" + hasher.hexdigest()


def _detect_series(base_dir: Path) -> str:
    release_py = base_dir / "odoo" / "release.py"
    if release_py.is_file():
        m = re.search(r"version_info\s*=\s*\(\s*(\d+)\s*,\s*(\d+)", release_py.read_text(encoding="utf-8", errors="replace"))
        if m:
            return f"{m.group(1)}.{m.group(2)}"
    return "19.0"


def _strip_comment(line: str) -> str:
    in_s = False
    in_d = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == "/" and not in_s and not in_d and line[idx : idx + 2] == "//":
            return line[:idx]
    return line


def _parse_scss_vars(text: str, rel: str) -> dict[str, dict[str, str | None]]:
    parsed: dict[str, dict[str, str | None]] = {}
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        m = SCSS_VAR_RE.match(_strip_comment(raw_line).strip())
        if not m:
            continue
        val = m.group(2).strip().removesuffix("!default").strip()
        parsed[m.group(1)] = {"raw": val, "resolved": None, "source": f"{rel}:{lineno}"}
    return parsed


def _resolve_aliases(tokens: dict[str, dict[str, str | None]]) -> None:
    for name, meta in tokens.items():
        cur = meta["raw"]
        seen: set[str] = {name}
        while cur and VAR_REF_RE.match(cur) and cur in tokens and cur not in seen:
            seen.add(cur)
            cur = tokens[cur]["raw"]
        if cur and not VAR_REF_RE.match(cur) and (HEX_COLOR_RE.match(cur) or DIM_RE.match(cur)):
            meta["resolved"] = cur


def _classify_token(name: str, raw: str) -> str:
    if name in BRAND_KEYS:
        return "brand"
    if name in SEMANTIC_KEYS:
        return "semantic"
    if any(k in name for k in ("gray", "white", "black", "neutral", "color", "bg")) or HEX_COLOR_RE.match(raw):
        return "neutral"
    if "font" in name or "line-height" in name:
        return "typography"
    if any(k in name for k in ("padding", "spacer", "spacing", "margin")):
        return "spacing"
    if "radius" in name:
        return "radius"
    return "layout" if any(k in name for k in ("width", "height", "modal", "statusbar", "sheet")) else "other"


def extract_base_design(repo_root: Path, edition: str = "community") -> dict[str, Any]:
    """Extract Layer 1 base design cache deterministically from 01_base/."""
    base_dir = repo_root.resolve() / "01_base" / "community"
    if not base_dir.is_dir():
        raise FileNotFoundError(f"Missing read-only base directory: {base_dir}")
    series = _detect_series(base_dir)
    blobs: list[tuple[str, bytes]] = []
    tokens: dict[str, dict[str, str | None]] = {}
    for rel in SCSS_REL_PATHS:
        path = base_dir / rel
        if not path.is_file():
            continue
        raw = path.read_bytes()
        prel = f"01_base/community/{rel}"
        blobs.append((prel, raw))
        tokens.update(_parse_scss_vars(raw.decode("utf-8", errors="replace"), prel))
    if edition == "enterprise" and "$o-enterprise-color" in tokens:
        for bk in ("$o-brand-odoo", "$o-brand-primary"):
            if bk in tokens:
                tokens[bk]["raw"] = "$o-enterprise-color"
    _resolve_aliases(tokens)
    for name, meta in tokens.items():
        meta["category"] = _classify_token(name, meta["raw"] or "")

    fg_path = base_dir / FORM_GROUP_REL
    max_cols = 2
    if fg_path.is_file():
        fg_raw = fg_path.read_bytes()
        blobs.append((f"01_base/community/{FORM_GROUP_REL}", fg_raw))
        m = MAX_COLS_RE.search(fg_raw.decode("utf-8", errors="replace"))
        if m:
            max_cols = int(m.group(1))
    return {
        "schema_version": 1,
        "odoo_version": series,
        "edition": edition,
        "source_sha256": _source_digest(blobs),
        "layout_defaults": {
            "form_outer_group_max_cols": max_cols,
            "form_sheet_min_width": (tokens.get("$o-form-sheet-min-width") or {}).get("resolved") or "990px",
            "spacer": (tokens.get("$o-spacer") or {}).get("resolved") or "16px",
            "statusbar_height": (tokens.get("$o-statusbar-height") or {}).get("resolved") or "33px",
        },
        "scss_tokens": tokens,
    }


def ensure_base_cache(repo_root: Path, edition: str = "community", *, dry_run: bool = False) -> tuple[dict[str, Any], Path]:
    """Load or regenerate <git-common-dir>/.harness/cache/odoo_<series>_<edition>_design_base.json."""
    base = extract_base_design(repo_root, edition=edition)
    cache_path = resolve_harness_dir(repo_root) / "cache" / f"odoo_{base['odoo_version']}_{edition}_design_base.json"
    if dry_run:
        return base, cache_path
    if cache_path.is_file():
        try:
            existing = json.loads(cache_path.read_text(encoding="utf-8"))
            if existing.get("source_sha256") == base["source_sha256"]:
                return existing, cache_path
        except (OSError, json.JSONDecodeError):
            pass
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(_canon(base), encoding="utf-8", newline="\n")
    return base, cache_path


def _resolve_work_root(repo_root: Path, unit: str, tid: str | None) -> Path:
    db_file = resolve_harness_dir(repo_root) / "fsm_state.sqlite3"
    if not db_file.is_file():
        return repo_root.resolve()
    store = StateStore(db_file)
    task = store.get_task(tid) if tid else store.find_task_for_unit(unit)
    if task and task.get("worktree_path"):
        return Path(str(task["worktree_path"])).resolve()
    return repo_root.resolve()


def _unit_ui_tier(work_root: Path, repo_root: Path, unit: str) -> str:
    for base in (work_root, repo_root.resolve()):
        ac_p = base / "docs" / "02_specs" / unit / "ac_contract.json"
        if ac_p.is_file():
            data = json.loads(ac_p.read_text(encoding="utf-8"))
            tier = ((data.get("stack_extensions") or {}).get("odoo_stack") or {}).get("ui_tier")
            if isinstance(tier, str):
                return tier
    return "owl_scss"


def _select_tokens(base: dict[str, Any], cat: str) -> dict[str, Any]:
    return {
        name: {"value": meta["resolved"] or meta["raw"], "raw": meta["raw"], "source": meta["source"]}
        for name, meta in sorted(base["scss_tokens"].items())
        if meta.get("category") == cat
    }


def _build_contract(base: dict[str, Any], unit: str, opendesign: Path | None) -> dict[str, Any]:
    od_sha: str | None = None
    od_ov: dict[str, Any] = {}
    if opendesign is not None:
        raw = opendesign.read_bytes()
        od_sha = _sha256_bytes(raw)
        loaded = json.loads(raw.decode("utf-8"))
        if isinstance(loaded, dict):
            od_ov = loaded
    tokens = {cat: _select_tokens(base, cat) for cat in ("brand", "semantic", "neutral", "typography", "spacing", "radius", "layout")}
    tokens["opendesign_overrides"] = od_ov
    return {
        "schema_version": 1,
        "target_unit": unit,
        "odoo_version": base["odoo_version"],
        "edition": base["edition"],
        "base_source_sha256": base["source_sha256"],
        "opendesign_sha256": od_sha,
        "approved_by": None,
        "tokens": tokens,
    }


def extract_unit_design(repo_root: Path, unit: str, options: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
    """Run AADR-02 two-layer design extraction for a unit cleanly."""
    opts = {**(options or {}), **kwargs}
    root = repo_root.resolve()
    tid = opts.get("tid")
    work_root = _resolve_work_root(root, unit, str(tid) if tid else None)
    ui_tier = _unit_ui_tier(work_root, root, unit)
    od_path = Path(str(opts["opendesign"])) if opts.get("opendesign") else None
    if ui_tier in {"xml_only", "none"}:
        if od_path is not None:
            return {"status": "FAIL", "exit_code": 1, "design_contract_sha256": None, "error": f"--opendesign rejected when ui_tier={ui_tier!r}"}
        return {"status": "SKIP", "exit_code": 0, "design_contract_sha256": None}

    edition = str(opts.get("edition") or "community")
    dry_run = bool(opts.get("dry_run", False))
    force = bool(opts.get("force", False))
    base, _ = ensure_base_cache(root, edition=edition, dry_run=dry_run)
    dc_path = work_root / "docs" / "02_specs" / unit / "design_contract.json"
    sig_path = work_root / "docs" / "02_specs" / unit / "design_contract.json.sig"

    if dc_path.is_file() and not force and od_path is None:
        existing = json.loads(dc_path.read_text(encoding="utf-8"))
        if existing.get("base_source_sha256") == base["source_sha256"]:
            return {"status": "PASS", "exit_code": 0, "contract": existing, "design_contract_sha256": _sha256_bytes(dc_path.read_bytes()), "path": str(dc_path)}
        if existing.get("opendesign_sha256") is not None:
            return {"status": "PAUSED_HITL", "exit_code": 10, "design_contract_sha256": _sha256_bytes(dc_path.read_bytes()), "error": "base_source_sha256 drifted with active opendesign; run extract-design --force + approve design"}

    contract = _build_contract(base, unit, od_path)
    if dry_run:
        return {"status": "DRY_RUN", "exit_code": 0, "contract": contract, "design_contract_sha256": _sha256_bytes(_canon(contract).encode("utf-8"))}
    dc_path.parent.mkdir(parents=True, exist_ok=True)
    dc_path.write_text(_canon(contract), encoding="utf-8", newline="\n")
    if force and sig_path.is_file():
        sig_path.unlink()
    return {"status": "PASS", "exit_code": 0, "contract": contract, "design_contract_sha256": _sha256_bytes(dc_path.read_bytes()), "path": str(dc_path)}


def _sign_design(dc_path: Path, sig_path: Path, approved_by: str) -> None:
    ssh_key = os.environ.get("ODOO_HARNESS_SSH_KEY")
    if ssh_key and Path(ssh_key).is_file():
        subprocess.run(["ssh-keygen", "-Y", "sign", "-f", ssh_key, "-n", SSH_NAMESPACE, str(dc_path)], check=True, capture_output=True, timeout=10)
        return
    sig_path.write_text(f"{SSH_NAMESPACE}\nprincipal:{approved_by}\npayload:{_sha256_bytes(dc_path.read_bytes())}\n", encoding="utf-8", newline="\n")


def _verify_design_sig(dc_path: Path, sig_path: Path, repo_root: Path, approved_by: str) -> bool:
    if not sig_path.is_file():
        return False
    allowed = repo_root / ".github" / "allowed_signers"
    sig_text = sig_path.read_text(encoding="utf-8", errors="replace")
    if "-----BEGIN SSH SIGNATURE-----" in sig_text and allowed.is_file():
        proc = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(allowed), "-I", approved_by, "-n", SSH_NAMESPACE, "-s", str(sig_path)], input=dc_path.read_bytes(), check=False, capture_output=True, timeout=10)
        return proc.returncode == 0
    return sig_text == f"{SSH_NAMESPACE}\nprincipal:{approved_by}\npayload:{_sha256_bytes(dc_path.read_bytes())}\n"


def approve_design(repo_root: Path, unit: str, *, approved_by: str, tid: str | None = None) -> dict[str, Any]:
    """Human-only HITL-2 sign-off setting approved_by and detached design_contract.json.sig."""
    work_root = _resolve_work_root(repo_root, unit, tid)
    dc_path = work_root / "docs" / "02_specs" / unit / "design_contract.json"
    if not dc_path.is_file():
        raise FileNotFoundError(f"Missing design_contract.json: {dc_path}")
    contract = json.loads(dc_path.read_text(encoding="utf-8"))
    contract["approved_by"] = approved_by
    dc_path.write_text(_canon(contract), encoding="utf-8", newline="\n")
    sig_path = work_root / "docs" / "02_specs" / unit / "design_contract.json.sig"
    _sign_design(dc_path, sig_path, approved_by)
    return {"artifact_type": "design", "target_unit": unit, "approved_by": approved_by, "path": str(dc_path), "sig_path": str(sig_path)}


def validate_design(repo_root: Path, unit: str, *, tid: str | None = None) -> dict[str, Any]:
    """Validate design_contract.json & HITL-2 OpenDesign .sig per AADR-02 AC-06."""
    root = repo_root.resolve()
    work_root = _resolve_work_root(root, unit, tid)
    ui_tier = _unit_ui_tier(work_root, root, unit)
    if ui_tier in {"xml_only", "none"}:
        return {"status": "SKIP", "exit_code": 0, "errors": []}
    dc_path = work_root / "docs" / "02_specs" / unit / "design_contract.json"
    sig_path = work_root / "docs" / "02_specs" / unit / "design_contract.json.sig"
    if not dc_path.is_file():
        return {"status": "FAIL", "exit_code": 1, "errors": [f"Missing design_contract.json at {dc_path}"]}
    dc = json.loads(dc_path.read_text(encoding="utf-8"))
    if dc.get("opendesign_sha256") is None:
        return {"status": "PASS", "exit_code": 0, "errors": []}
    approved_by = dc.get("approved_by")
    if sig_path.is_file():
        if not approved_by or not _verify_design_sig(dc_path, sig_path, work_root, str(approved_by)):
            return {"status": "FAIL", "exit_code": 1, "errors": ["design_contract_invalid: invalid .sig or missing approved_by"]}
        return {"status": "PASS", "exit_code": 0, "errors": []}
    return {"status": "PAUSED_HITL", "exit_code": 10, "errors": ["PAUSED_HITL: HITL-2 approve design required for OpenDesign"]}


def run_aadr02(context: dict[str, Any]) -> dict[str, Any]:
    """AADR-02 stage hook handler."""
    return extract_unit_design(Path(str(context["repo_root"])), str(context["target_unit"]), options=context)


def run_design_validate(context: dict[str, Any]) -> dict[str, Any]:
    """DesignValidate hook handler."""
    return validate_design(Path(str(context["repo_root"])), str(context["target_unit"]), tid=context.get("task_id"))


def cli_extract_design(argv: list[str] | None = None) -> int:
    """CLI entrypoint for `odoo-harness extract-design`."""
    p = argparse.ArgumentParser(prog="odoo-harness extract-design")
    p.add_argument("--repo-root", default=None)
    p.add_argument("--edition", choices=("community", "enterprise"), default="community")
    p.add_argument("--unit", default=None)
    p.add_argument("--tid", default=None)
    p.add_argument("--opendesign", default=None)
    p.add_argument("--base-only", action="store_true")
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--json", dest="json_output", action="store_true")
    args = p.parse_args(argv or [])
    from harness.runner import get_repo_root

    root = Path(args.repo_root).resolve() if args.repo_root else get_repo_root()
    if args.base_only or not args.unit:
        base, cache_p = ensure_base_cache(root, edition=args.edition, dry_run=bool(args.dry_run))
        sys.stdout.write(_canon(base) if args.dry_run or args.json_output else f"[OK] base={cache_p} tokens={len(base['scss_tokens'])}\n")
        return 0
    res = extract_unit_design(root, args.unit, tid=args.tid, edition=args.edition, opendesign=args.opendesign, force=bool(args.force), dry_run=bool(args.dry_run))
    if args.dry_run and "contract" in res:
        sys.stdout.write(_canon(res["contract"]))
    elif args.json_output:
        sys.stdout.write(_canon(res))
    elif res.get("error"):
        sys.stderr.write(f"[ERROR] {res['error']}\n")
    else:
        sys.stdout.write(f"[{res['status']}] unit={args.unit} sha={res.get('design_contract_sha256')}\n")
    return int(res["exit_code"])


def cli_approve_design(argv: list[str] | None = None) -> int:
    """CLI entrypoint for `odoo-harness approve design <unit> [--tid <tid>] --by <user>`."""
    p = argparse.ArgumentParser(prog="odoo-harness approve design")
    p.add_argument("unit")
    p.add_argument("--by", required=True)
    p.add_argument("--tid", default=None)
    p.add_argument("--repo-root", default=None)
    p.add_argument("--json", dest="json_output", action="store_true")
    args = p.parse_args(argv or [])
    from harness.runner import get_repo_root

    root = Path(args.repo_root).resolve() if args.repo_root else get_repo_root()
    rec = approve_design(root, args.unit, approved_by=args.by, tid=args.tid)
    sys.stdout.write(_canon(rec) if args.json_output else f"[APPROVED] design:{args.unit} by @{args.by}\n")
    return 0
