"""Deterministic 1-shot module context packer for Coding Agents."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

from harness.checks.odoo19_index import load_combined_index
from harness.config import (
    get_adr_dir,
    get_effective_edition,
    get_project_state_dir,
    get_specs_dir,
    load_harness_config,
)
from harness.core.adapters.code_search import (
    SOURCE_SUFFIXES,
    CodeSearchParseError,
    ICodeSearch,
    is_excluded_path,
)
from harness.core.checks.loc_budget import check_feature_loc

AC_LINE_RE = re.compile(r"^[-*]\s*(?:\[[ xX]\]\s*)?(AC-\d+):\s*(.+)$")
OQ_LINE_RE = re.compile(
    r"(?:-\s*\[\s\]\s*\[OQ\b|\[OQ-\d+\][^\n]*(?:OPEN|TBD))",
    re.IGNORECASE,
)
ADR_META_STATUS_RE = re.compile(r"^-\s*\*\*Status\*\*:\s*(.+)$", re.MULTILINE)
ADR_TITLE_RE = re.compile(r"^#\s+(ADR-\d{4}):\s*(.+)$", re.MULTILINE)


def _read_json_safe(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _find_addon_dir(
    repo_root: Path,
    module_name: str,
) -> tuple[Path | None, str | None]:
    for tier in ("apps", "custom"):
        cand = repo_root / "02_modules" / tier / module_name
        if (cand / "__manifest__.py").is_file():
            return cand, tier
    return None, None


def _parse_spec_summary(repo_root: Path, module_name: str) -> dict[str, Any]:
    specs_root = get_specs_dir(repo_root)
    canonical_md = specs_root / module_name / f"{module_name}.md"
    spec_md = canonical_md if canonical_md.is_file() else (specs_root / f"{module_name}.md")
    has_lock = (specs_root / module_name / "approval_lock.json").is_file() or (
        specs_root / module_name / "APPROVED.lock"
    ).is_file()
    try:
        spec_rel = spec_md.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        spec_rel = spec_md.as_posix()
    if not spec_md.is_file():
        return {
            "exists": False,
            "path": spec_rel,
            "title": "",
            "ac_list": [],
            "unresolved_oq_count": 0,
            "approved_lock": has_lock,
        }
    text = spec_md.read_text(encoding="utf-8", errors="replace")
    title = ""
    acs: list[dict[str, str]] = []
    for raw in text.splitlines():
        stripped = raw.strip()
        if not title and stripped.startswith("# "):
            title = stripped[2:].strip()
        m = AC_LINE_RE.match(stripped)
        if m:
            acs.append({"id": m.group(1), "summary": m.group(2).strip()})
    oq_count = len(OQ_LINE_RE.findall(text))
    return {
        "exists": True,
        "path": spec_rel,
        "title": title,
        "ac_list": acs,
        "unresolved_oq_count": oq_count,
        "approved_lock": has_lock,
    }


def _collect_tasks(
    repo_root: Path,
    module_name: str,
) -> dict[str, list[dict[str, Any]]]:
    data = _read_json_safe(get_project_state_dir(repo_root) / "tasks.json")
    grouped: dict[str, list[dict[str, Any]]] = {
        "in_progress": [],
        "todo": [],
        "blocked": [],
        "done": [],
    }
    for task in data.get("tasks", []):
        if not isinstance(task, dict) or task.get("module") != module_name:
            continue
        status = str(task.get("status", "todo"))
        bucket = status if status in grouped else "todo"
        grouped[bucket].append(
            {
                "id": task.get("id"),
                "title": task.get("title"),
                "ac_ids": task.get("ac_ids", []),
                "blocked_by": task.get("blocked_by", []),
            }
        )
    return grouped


def _collect_timeline(
    repo_root: Path,
    module_name: str,
    *,
    limit: int,
) -> list[dict[str, Any]]:
    tl_file = get_project_state_dir(repo_root) / "timeline.jsonl"
    if not tl_file.is_file():
        return []
    entries: list[dict[str, Any]] = []
    for raw in tl_file.read_text(encoding="utf-8", errors="replace").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            entries.append(obj)

    matched = [e for e in entries if e.get("module") == module_name]
    if len(matched) < limit:
        global_decisions = [
            e
            for e in entries
            if e.get("module") != module_name
            and e.get("event") in {"decision", "milestone", "adr_created"}
        ]
        matched = (global_decisions + matched)[-limit:]
    else:
        matched = matched[-limit:]
    return [
        {
            "ts": e.get("timestamp_utc") or e.get("ts"),
            "event": e.get("event"),
            "module": e.get("module"),
            "summary": e.get("summary"),
            "next_step": e.get("next_step"),
        }
        for e in matched
    ]


def _collect_related_adrs(repo_root: Path, module_name: str) -> list[dict[str, str]]:
    adr_path = get_adr_dir(repo_root)
    if not adr_path.is_dir():
        return []
    hits: list[dict[str, str]] = []
    for md in sorted(adr_path.glob("ADR-*.md")):
        text = md.read_text(encoding="utf-8", errors="replace")
        if module_name not in text:
            continue
        t_match = ADR_TITLE_RE.search(text)
        s_match = ADR_META_STATUS_RE.search(text)
        hits.append(
            {
                "id": t_match.group(1) if t_match else md.stem[:8],
                "title": t_match.group(2).strip() if t_match else md.stem,
                "status": s_match.group(1).strip() if s_match else "Unknown",
                "path": md.relative_to(repo_root).as_posix(),
            }
        )
    return hits


def _inspect_addon(
    addon_dir: Path,
    repo_root: Path,
) -> dict[str, Any]:
    manifest: dict[str, Any] = {}
    manifest_file = addon_dir / "__manifest__.py"
    try:
        parsed = ast.literal_eval(manifest_file.read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            manifest = parsed
    except (OSError, SyntaxError, ValueError):
        pass

    depends = [str(d) for d in manifest.get("depends", []) if isinstance(d, str)]
    combined = load_combined_index(repo_root, extra_addons=(addon_dir,)) or {}
    addon_meta = combined.get(addon_dir.name, {})
    dep_models: dict[str, list[str]] = {}
    for dep in depends:
        models = combined.get(dep, {}).get("models", [])
        dep_models[dep] = models[:12]

    owl_files = sorted(
        p.relative_to(addon_dir).as_posix()
        for p in (addon_dir / "static" / "src").rglob("*")
        if p.is_file() and p.suffix.lower() in {".js", ".xml"}
    ) if (addon_dir / "static" / "src").is_dir() else []

    loc_res = check_feature_loc(addon_dir, repo_root)
    return {
        "exists": True,
        "path": addon_dir.relative_to(repo_root).as_posix(),
        "depends": depends,
        "declared_models": addon_meta.get("models", []),
        "dependency_models": dep_models,
        "owl_files": owl_files,
        "loc": {
            "source_sloc": loc_res.added_loc,
            "test_sloc": loc_res.test_sloc,
            "test_ratio": loc_res.test_ratio,
            "status": loc_res.status,
        },
    }


def _pack_sanitized_outline(addon_dir: Path, repo_root: Path) -> dict[str, str]:
    """Collect comment/docstring-stripped AST outlines via ICodeSearch (excluding golden/ac/.harness)."""
    search = ICodeSearch(repo_root)
    outlines: dict[str, str] = {}
    for cand in sorted(addon_dir.rglob("*")):
        if not cand.is_file() or cand.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        rel = cand.relative_to(repo_root).as_posix()
        if is_excluded_path(rel):
            continue
        try:
            res = search.query({"mode": "ast_outline", "path": rel})
        except CodeSearchParseError:
            outlines[rel] = "CODE_SEARCH_PARSE_ERROR"
            continue
        if res.get("text"):
            outlines[rel] = str(res["text"])
    return outlines


def pack_module_context(
    module_name: str,
    repo_root: Path,
    *,
    timeline_limit: int = 8,
) -> dict[str, Any]:
    """Assemble compact, deterministic context packet for module_name."""
    root = repo_root.resolve()
    cfg = load_harness_config(root)
    edition = get_effective_edition(root, cfg)

    features_data = _read_json_safe(get_project_state_dir(root, cfg) / "features.json")
    feature_entry = next(
        (
            f
            for f in features_data.get("features", [])
            if isinstance(f, dict) and f.get("module") == module_name
        ),
        None,
    )

    addon_dir, tier = _find_addon_dir(root, module_name)
    addon_info = (
        _inspect_addon(addon_dir, root)
        if addon_dir is not None
        else {"exists": False, "path": None}
    )
    code_outline = _pack_sanitized_outline(addon_dir, root) if addon_dir is not None else {}

    return {
        "module": module_name,
        "edition": edition,
        "tier": tier or (feature_entry.get("tier") if feature_entry else None),
        "feature": feature_entry,
        "spec": _parse_spec_summary(root, module_name),
        "tasks": _collect_tasks(root, module_name),
        "timeline": _collect_timeline(root, module_name, limit=timeline_limit),
        "adrs": _collect_related_adrs(root, module_name),
        "addon": addon_info,
        "code_outline": code_outline,
        "limits": {
            "commit_hard_loc": cfg.get("loc_limits", {}).get("commit_hard_loc", 500),
            "feature_hard_sloc": cfg.get("loc_limits", {}).get(
                "feature_hard_sloc", 4000
            ),
            "min_test_ratio": cfg.get("loc_limits", {}).get(
                "min_test_to_source_ratio", 0.8
            ),
        },
    }


def _render_tasks_lines(tasks: dict[str, list[dict[str, Any]]]) -> list[str]:
    lines = ["", "## Tasks"]
    found = False
    for bucket in ("in_progress", "todo", "blocked", "done"):
        for t in tasks.get(bucket, []):
            found = True
            lines.append(f"- [{bucket}] `{t['id']}`: {t['title']}")
    if not found:
        lines.append("- _(no tracked tasks)_")
    return lines


def _render_addon_lines(addon: dict[str, Any]) -> list[str]:
    if not addon.get("exists"):
        return []
    loc = addon.get("loc", {})
    lines = [
        "",
        "## Addon Snapshot",
        f"- **Path**: `{addon['path']}` | **Depends**: `{', '.join(addon['depends'])}`",
        f"- **Models**: `{', '.join(addon['declared_models']) or 'none'}`",
        (
            f"- **SLOC**: source={loc.get('source_sloc', 0)}, "
            f"test={loc.get('test_sloc', 0)}, ratio={loc.get('test_ratio')}"
        ),
    ]
    if addon.get("owl_files"):
        lines.append(f"- **OWL files**: `{', '.join(addon['owl_files'])}`")
    return lines


def render_context_markdown(ctx: dict[str, Any]) -> str:
    """Render module context packet as concise Markdown."""
    mod = ctx["module"]
    spec = ctx["spec"]
    feat_status = (
        ctx["feature"].get("status", "unregistered")
        if isinstance(ctx.get("feature"), dict)
        else "unregistered"
    )
    tier_lbl = ctx.get("tier") or "unassigned"
    lines = [
        f"# Module Context: `{mod}` ({ctx['edition']})",
        "",
        f"- **Tier**: `{tier_lbl}` | **Feature status**: `{feat_status}`",
        (
            f"- **Spec**: `{spec['path']}` (exists={spec['exists']}, "
            f"ACs={len(spec['ac_list'])}, unresolved_OQ={spec['unresolved_oq_count']}, "
            f"approval_lock={spec['approved_lock']})"
        ),
    ]
    if spec["ac_list"]:
        lines.extend(["", "## Acceptance Criteria"])
        lines.extend(f"- `{ac['id']}`: {ac['summary']}" for ac in spec["ac_list"])

    lines.extend(_render_tasks_lines(ctx["tasks"]))
    if ctx.get("adrs"):
        lines.extend(["", "## Related ADRs"])
        lines.extend(
            f"- `{a['id']}` ({a['status']}): {a['title']} (`{a['path']}`)"
            for a in ctx["adrs"]
        )

    lines.extend(_render_addon_lines(ctx["addon"]))
    if ctx.get("timeline"):
        lines.extend(["", "## Recent Timeline"])
        lines.extend(
            f"- `{ev['ts']}` [{ev['event']}] {ev['summary']}"
            for ev in ctx["timeline"]
        )
    return "\n".join(lines) + "\n"
