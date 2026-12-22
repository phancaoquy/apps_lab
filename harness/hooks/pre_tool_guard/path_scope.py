"""Canonical NTFS/POSIX path normalization and stack-agnostic zone/unit classification."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from harness.core.plugin_loader import Plugin


@dataclass(frozen=True)
class GuardEnv:
    """Bundled configuration, plugins, and FSM context for guard checks."""

    repo_root: Path
    plugins: list[Plugin]
    cfg: dict[str, Any]
    fsm_ctx: dict[str, Any]

REPO_STANDARDS_FILES = {
    "agents.md",
    "coding_standards.md",
    "docs/readme.md",
    "docs/workflow.md",
    "docs/glossary.md",
    "docs/patterns/encoding-invariants.md",
}
EDITABLE_SPEC_SUFFIXES = (".md", ".mmd")
LOCKED_BRANCH_FILES = ("approval_lock.json", "approval_lock.json.sig", "decisions.jsonl")


@cache
def _compile_glob(pattern: str, case_insensitive: bool) -> re.Pattern[str]:
    norm_pat = pattern.replace("\\", "/").lstrip("/")
    tokens: list[str] = ["^"]
    idx = 0
    while idx < len(norm_pat):
        if norm_pat.startswith("**/", idx):
            tokens.append("(?:.+/)?")
            idx += 3
        elif norm_pat.startswith("**", idx):
            tokens.append(".*")
            idx += 2
        elif norm_pat[idx] == "*":
            tokens.append("[^/]*")
            idx += 1
        elif norm_pat[idx] == "?":
            tokens.append("[^/]")
            idx += 1
        else:
            tokens.append(re.escape(norm_pat[idx]))
            idx += 1
    tokens.append("$")
    flags = re.IGNORECASE if case_insensitive else 0
    return re.compile("".join(tokens), flags)


def _default_case_insensitive() -> bool:
    return os.name == "nt"


def match_glob(
    rel_posix: str,
    pattern: str,
    *,
    case_insensitive: bool | None = None,
) -> bool:
    """Match repo-relative POSIX path against glob (case-insensitive on NTFS or when forced)."""
    clean_rel = rel_posix.replace("\\", "/").lstrip("/")
    ci = _default_case_insensitive() if case_insensitive is None else case_insensitive
    return bool(_compile_glob(pattern, ci).match(clean_rel))


def match_any_glob(
    rel_posix: str,
    patterns: list[str],
    *,
    case_insensitive: bool | None = None,
) -> bool:
    """Return True if rel_posix matches at least one pattern."""
    return any(
        match_glob(rel_posix, pat, case_insensitive=case_insensitive)
        for pat in patterns
    )


def normalize_canonical_path(raw: str, repo_root: Path) -> tuple[str | None, str | None]:
    """Normalize and validate path against NTFS ADS/UNC/trailing-dot/magic/escape vectors."""
    if not isinstance(raw, str) or not raw.strip():
        return None, "Empty path is denied."
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        return None, "Control bytes in path are denied."
    if raw.startswith(("\\\\", "//")):
        return None, "UNC and Windows device paths are denied."
    if raw.startswith((":(", ":!(")):
        return None, "Git magic pathspecs are denied."

    slash = raw.replace("\\", "/")
    check_ads = slash[2:] if re.match(r"^[A-Za-z]:/", slash) else slash
    if ":" in check_ads:
        return None, "NTFS Alternate Data Streams or drive colons inside relative paths are denied."

    for seg in slash.split("/"):
        if seg not in {"", ".", ".."} and seg[-1] in {".", " "}:
            return None, f"Trailing dot or space in path segment {seg!r} is denied."

    root_res = repo_root.resolve()
    cand = Path(slash) if Path(slash).is_absolute() else (root_res / slash)
    resolved = cand.resolve(strict=False)
    try:
        rel_posix = resolved.relative_to(root_res).as_posix()
    except ValueError:
        return None, f"Path {raw!r} resolves outside repository root."
    return rel_posix, None


def collect_forbidden_writes(cfg: dict[str, Any], plugins: list[Plugin]) -> list[str]:
    """Combine Core agent_forbidden_writes with enabled plugin forbidden_writes[]."""
    hitl = cfg.get("hitl") or {}
    core_globs = [str(x) for x in hitl.get("agent_forbidden_writes", [])]
    plugin_globs = [str(x) for p in plugins for x in p.manifest.get("forbidden_writes", [])]
    return [*core_globs, *plugin_globs]


def discover_unit_targets(repo_root: Path, plugins: list[Plugin]) -> dict[str, str]:
    """Map unit_name -> target_unit_path from ac_contract.json specs (no hardcoded stack paths)."""
    specs_dir = repo_root / "docs" / "02_specs"
    units: dict[str, str] = {}
    if specs_dir.is_dir():
        for contract in sorted(specs_dir.glob("*/ac_contract.json")):
            try:
                data = json.loads(contract.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            unit = str(data.get("target_unit") or data.get("unit") or contract.parent.name)
            ws = data.get("write_scope") if isinstance(data.get("write_scope"), dict) else {}
            path = ws.get("target_unit_path") or data.get("target_unit_path")
            if isinstance(path, str) and path.strip():
                units[unit] = path.replace("\\", "/").strip("/")
    for p in plugins:
        for glob in p.manifest.get("unit_path_globs", []):
            norm_glob = str(glob).replace("\\", "/").strip("/")
            for hit in sorted(repo_root.glob(norm_glob)):
                if hit.is_dir():
                    units.setdefault(hit.name, hit.relative_to(repo_root).as_posix())
    return units


def load_ac_write_scope(repo_root: Path, unit: str, default_unit_path: str) -> tuple[list[str], list[str]]:
    """Return (allowed_paths, exclude_paths) for unit."""
    contract = repo_root / "docs" / "02_specs" / unit / "ac_contract.json"
    if contract.is_file():
        try:
            data = json.loads(contract.read_text(encoding="utf-8"))
            ws = data.get("write_scope") or {}
            allowed = [str(x) for x in ws.get("allowed_paths", [])]
            exclude = [str(x) for x in ws.get("exclude_paths", [])]
            if allowed:
                return allowed, exclude
        except (OSError, json.JSONDecodeError):
            pass
    return ([f"{default_unit_path}/**"] if default_unit_path else []), []


def _classify_unit_path(
    rel_posix: str,
    locked_unit: str,
    unit_targets: dict[str, str],
) -> tuple[str, str, str]:
    """Return (unit_name, unit_root_path, code_zone_or_empty)."""
    for uname, upath in sorted(unit_targets.items(), key=lambda kv: -len(kv[1])):
        if rel_posix == upath or rel_posix.startswith(upath + "/"):
            zone = "target_unit_code" if (not locked_unit or uname == locked_unit) else "sibling_unit_code"
            return uname, upath, zone
    return "", "", ""


def _match_new_unit_path(rel_posix: str, plugins: list[Plugin]) -> tuple[str, str]:
    """Match non-existent unit path against plugin unit_path_globs in !fsm_active mode."""
    rparts = rel_posix.replace("\\", "/").strip("/").split("/")
    for plugin in plugins:
        for glob in plugin.manifest.get("unit_path_globs", []):
            norm_glob = str(glob).replace("\\", "/").strip("/")
            gparts = norm_glob.split("/")
            if len(rparts) >= len(gparts):
                candidate = "/".join(rparts[: len(gparts)])
                if match_glob(candidate, norm_glob):
                    return rparts[len(gparts) - 1], candidate
    return "", ""


def _classify_doc_zone(rel_posix: str, repo_root: Path, locked_unit: str) -> tuple[str, str, bool, bool]:
    """Return (path_zone, unit, is_spec_or_req, is_editable_spec_artifact)."""
    # normcase also changes '/' to '\\' on Windows, while this allowlist uses
    # canonical POSIX paths. Fold case without changing separators.
    low = rel_posix.replace("\\", "/").casefold()
    if rel_posix.startswith("docs/02_specs/"):
        parts = rel_posix.split("/")
        unit = parts[2] if len(parts) >= 4 else ""
        fname = parts[-1]
        is_edit = bool(
            unit
            and len(parts) >= 4
            and (fname == "ac_contract.json" or fname.endswith(EDITABLE_SPEC_SUFFIXES))
            and not any(
                match_glob(rel_posix, f"**/{pat}", case_insensitive=True)
                for pat in LOCKED_BRANCH_FILES
            )
        )
        return "target_unit_spec", unit, True, is_edit
    if rel_posix.startswith("docs/01_requirements/"):
        stem = Path(rel_posix).stem
        if stem == "agentic-harness-requirements" or stem.startswith("aadr-"):
            return "other", "", False, False
        if (repo_root / "docs" / "02_specs" / stem).is_dir() or (locked_unit and stem == locked_unit):
            return "target_unit_req", stem, True, False
        return "requirements_ro", "", False, False
    if low in REPO_STANDARDS_FILES or rel_posix.startswith(("docs/03_adr/", "harness/standards/")):
        return "repo_standards", "", False, False
    if rel_posix.startswith("docs/00_raw_inputs/"):
        return "raw_inputs_ro", "", False, False
    return "", "", False, False


def _is_run_feedback(rel_posix: str, task_id: str, plugins: list[Plugin]) -> bool:
    if not task_id or not rel_posix.startswith(f".harness/runs/{task_id}/"):
        return False
    sub = rel_posix[len(f".harness/runs/{task_id}/") :]
    if sub == "fsm_trace.jsonl" or (sub.startswith("plugins/") and sub.endswith(".log")):
        return False
    core_allowed = {"proof_state.json", "static_gate.json", "stale_patch.diff"}
    if sub in core_allowed or (sub.startswith("review_decision.r") and sub.endswith(".json")):
        return True
    plugin_globs = [str(g) for p in plugins for g in p.manifest.get("run_feedback_globs", [])]
    return match_any_glob(sub, plugin_globs)


def _assigned_writable_paths() -> tuple[list[str] | None, str | None]:
    raw = os.environ.get("ODOO_HARNESS_WRITABLE_PATHS")
    if raw is None or not raw.strip():
        return None, None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None, "Invalid ODOO_HARNESS_WRITABLE_PATHS."
    if not isinstance(parsed, list) or not parsed:
        return None, "Invalid ODOO_HARNESS_WRITABLE_PATHS."
    clean: list[str] = []
    for item in parsed:
        if not isinstance(item, str) or not item.strip() or "\\" in item or ":" in item:
            return None, "Invalid ODOO_HARNESS_WRITABLE_PATHS."
        if item.startswith("/"):
            return None, "Invalid ODOO_HARNESS_WRITABLE_PATHS."
        parts = item.split("/")
        if any(part in {"", ".", ".."} for part in parts):
            return None, "Invalid ODOO_HARNESS_WRITABLE_PATHS."
        clean.append("/".join(parts))
    return clean, None


def build_path_resource_attrs(raw_path: str, env: GuardEnv) -> tuple[dict[str, Any] | None, str | None]:
    """Classify a file path into Core Resource Cedar attributes or return deny reason."""
    repo_root, plugins, cfg, fsm_ctx = env.repo_root, env.plugins, env.cfg, env.fsm_ctx
    rel_posix, err = normalize_canonical_path(raw_path, repo_root)
    if err or rel_posix is None:
        return None, err or "Path rejected."
    assigned_paths, assigned_err = _assigned_writable_paths()
    if assigned_err is not None:
        return None, assigned_err

    forbidden_globs = collect_forbidden_writes(cfg, plugins)
    is_trust_anchor = match_any_glob(rel_posix, forbidden_globs, case_insensitive=True)
    locked_unit = str(fsm_ctx.get("locked_target_unit") or "")
    task_id = str(fsm_ctx.get("task_id") or "")
    unit_targets = discover_unit_targets(repo_root, plugins)

    is_golden = match_any_glob(
        rel_posix,
        ["**/tests/golden/**", "**/tests/ac/**"],
        case_insensitive=True,
    )
    path_zone, unit, is_spec_or_req, is_edit_spec = _classify_doc_zone(rel_posix, repo_root, locked_unit)
    matched_unit_root = ""
    if not path_zone:
        u_name, matched_unit_root, code_zone = _classify_unit_path(rel_posix, locked_unit, unit_targets)
        if not code_zone and not fsm_ctx.get("fsm_active"):
            new_name, new_root = _match_new_unit_path(rel_posix, plugins)
            if new_name and new_root:
                u_name, matched_unit_root, code_zone = new_name, new_root, "target_unit_code"
        if code_zone:
            path_zone, unit = ("golden_fixtures_ro" if is_golden else code_zone), u_name
        elif rel_posix.startswith(".agents/skills/"):
            path_zone, unit, is_trust_anchor = "projected_stage_skills", locked_unit, True
        elif _is_run_feedback(rel_posix, task_id, plugins):
            path_zone = "run_feedback_ro"
        elif rel_posix.startswith(".harness/") or is_golden:
            path_zone = "golden_fixtures_ro" if is_golden else "forbidden_internal"
        else:
            path_zone = "other"

    unit_path = unit_targets.get(unit or locked_unit, "") or matched_unit_root
    allowed_paths, exclude_paths = load_ac_write_scope(repo_root, unit or locked_unit, unit_path)
    in_write_scope = (
        path_zone == "target_unit_code"
        and not is_trust_anchor
        and (not allowed_paths or match_any_glob(rel_posix, allowed_paths))
        and not match_any_glob(
            rel_posix,
            [*exclude_paths, *forbidden_globs],
            case_insensitive=True,
        )
    )
    if assigned_paths is not None:
        in_write_scope = in_write_scope and any(
            (rel_posix.casefold() + "/").startswith(p.casefold().rstrip("/") + "/")
            for p in assigned_paths
        )
    repro_globs = [str(g) for p in plugins for g in p.manifest.get("repro_test_globs", [])] or ["tests/test_bug_*.py"]
    sub_rel = rel_posix[len(unit_path) + 1 :] if unit_path and rel_posix.startswith(unit_path + "/") else rel_posix
    is_bug_repro = match_any_glob(sub_rel, repro_globs, case_insensitive=True)
    locked_repro = [str(x) for x in fsm_ctx.get("locked_repro_tests", [])]
    is_locked_repro = match_any_glob(rel_posix, locked_repro, case_insensitive=True) or (is_bug_repro and (repo_root / rel_posix).is_file() and str(fsm_ctx.get("debug_gate_state") or "NONE") == "NONE")

    return {
        "rel_posix": rel_posix,
        "path_zone": path_zone,
        "unit": unit,
        "task_id": task_id if path_zone in {"run_feedback_ro", "projected_stage_skills"} else "",
        "skill_id": rel_posix.split("/")[2] if path_zone == "projected_stage_skills" and len(rel_posix.split("/")) >= 3 else "",
        "is_trust_anchor": is_trust_anchor,
        "is_spec_or_req": is_spec_or_req,
        "is_editable_spec_artifact": is_edit_spec,
        "in_write_scope": in_write_scope,
        "is_locked_repro_test": is_locked_repro,
        "is_bug_repro_test": is_bug_repro,
        "is_allowed_cli_cmd": False,
        "flags_all_allowlisted": False,
        "has_shell_wrapper": False,
        "uses_rev_or_excluded_path": False,
        "requires_paths": False,
        "paths_all_allowlisted": False,
        "requires_debug_open": False,
        "is_scoped_mutating_cmd": False,
        "in_effective_write_scope": False,
        "stage_allowed": False,
        "has_unit_arg": False,
    }, None
