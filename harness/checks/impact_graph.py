"""Deterministic impact graph and scoped verification planner from diffs/modules."""

from __future__ import annotations

import ast
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from harness.config import load_harness_config

XML_LABEL_STRIP_RE = re.compile(r"""\s+\b(?:string|help)\s*=\s*(?:"[^"]*"|'[^']*')""")
SCHEMA_OR_INHERIT_RE = re.compile(
    r"""\b(?:fields\.(?:Char|Text|Html|Integer|Float|Monetary|Boolean|Date|"""
    r"""Datetime|Binary|Selection|Many2one|One2many|Many2many)|_inherit\s*=|"""
    r"""_name\s*=|models\.Constraint|models\.Index|depends\s*:)"""
)
TAG_CHANGE_RE = re.compile(r"</?(?:field|record|menuitem|template|xpath|list|form)\b")
TIER_1_MICRO_GATES = [
    "ruff-check",
    "naming-conventions",
    "anti-gaming",
    "odoo19-structural",
    "verify-fast",
    "oca-checks-po",
]
SLICE_CR_GATES = [
    *TIER_1_MICRO_GATES,
    "ruff-format",
    "oca-checks-odoo-module",
    "prettier",
    "eslint",
]
FULL_STATIC_GATES = [
    *SLICE_CR_GATES,
    "pylint-odoo",
    "spec-traceability",
]


@dataclass
class ImpactGraphReport:
    """Scoped impact chain derived deterministically from git diffs or target addons."""

    scope_tier: str
    change_kinds: list[str]
    changed_files: list[str]
    affected_modules: list[str]
    reverse_dependents: dict[str, list[str]]
    nodes: list[dict[str, str]]
    edges: list[dict[str, str]]
    required_gates: list[str]
    requires_db_upgrade: bool
    requires_runtime: bool
    view_render_hint: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize report to dictionary."""
        return asdict(self)

    def to_mermaid(self) -> str:
        """Render the dependency impact chain as a Mermaid flowchart."""
        lines = ["flowchart LR"]
        for node in self.nodes:
            nid = node["id"]
            label = node["label"].replace('"', "'")
            lines.append(f'    {nid}["{label}"]')
        for edge in self.edges:
            src, dst = edge["from"], edge["to"]
            lbl = edge.get("label", "").replace('"', "'")
            arrow = f"-->|{lbl}|" if lbl else "-->"
            lines.append(f"    {src} {arrow} {dst}")
        return "\n".join(lines) + "\n"


def _run_git(root: Path, args: list[str]) -> list[str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(root),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
    )
    if proc.returncode != 0:
        return []
    return [
        ln.strip().replace("\\", "/") for ln in proc.stdout.splitlines() if ln.strip()
    ]


def _collect_git_diff_text(root: Path, base_ref: str | None) -> str:
    args = (
        ["diff", "-U0", f"{base_ref}...HEAD"] if base_ref else ["diff", "-U0", "HEAD"]
    )
    proc = subprocess.run(
        ["git", *args],
        cwd=str(root),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout
    return ""


def _collect_changed_paths(root: Path, base_ref: str | None) -> list[str]:
    if base_ref:
        return _run_git(root, ["diff", "--name-only", f"{base_ref}...HEAD"])
    found: set[str] = set()
    for cmd in (
        ["diff", "--cached", "--name-only"],
        ["diff", "--name-only"],
        ["ls-files", "--others", "--exclude-standard"],
    ):
        found.update(_run_git(root, cmd))
    return sorted(found)


def _extract_addon_from_rel(rel: str) -> str | None:
    parts = rel.replace("\\", "/").split("/")
    if len(parts) >= 4 and parts[0] == "02_modules" and parts[1] in {"apps", "custom"}:
        return parts[2]
    return None


def _parse_hunks_by_file(diff_text: str) -> dict[str, tuple[list[str], list[str]]]:
    by_file: dict[str, tuple[list[str], list[str]]] = {}
    current = ""
    for raw in diff_text.splitlines():
        if raw.startswith("+++ "):
            target = raw[4:].strip()
            current = "" if target == "/dev/null" else target.removeprefix("b/")
            continue
        if not current:
            continue
        added, removed = by_file.setdefault(current, ([], []))
        if raw.startswith("+") and not raw.startswith("+++"):
            added.append(raw[1:])
        elif raw.startswith("-") and not raw.startswith("---"):
            removed.append(raw[1:])
    return by_file


def _build_reverse_dep_map(root: Path) -> dict[str, list[str]]:
    rev: dict[str, list[str]] = {}
    for tier in ("apps", "custom"):
        tier_dir = root / "02_modules" / tier
        if not tier_dir.is_dir():
            continue
        for manifest in sorted(tier_dir.glob("*/__manifest__.py")):
            mod = manifest.parent.name
            try:
                data = ast.literal_eval(manifest.read_text(encoding="utf-8"))
            except (OSError, SyntaxError, ValueError):
                continue
            deps = data.get("depends") if isinstance(data, dict) else None
            if not isinstance(deps, (list, tuple)):
                continue
            for dep in deps:
                if isinstance(dep, str):
                    rev.setdefault(dep, [])
                    if mod not in rev[dep]:
                        rev[dep].append(mod)
    return rev


def _classify_py_hunks(rel: str, added: list[str], removed: list[str]) -> str:
    joined = "\n".join(added + removed)
    if SCHEMA_OR_INHERIT_RE.search(joined):
        return "schema_security_or_inherit"
    if added and len(added) == len(removed):
        stripped_add = [XML_LABEL_STRIP_RE.sub("", ln).strip() for ln in added]
        stripped_rem = [XML_LABEL_STRIP_RE.sub("", ln).strip() for ln in removed]
        if stripped_add == stripped_rem and all(
            "string=" in ln or "help=" in ln for ln in added + removed
        ):
            return "label_or_translation"
    if "/domain/" in f"/{rel}":
        return "domain_logic"
    return "model_logic"


def _classify_xml_hunks(added: list[str], removed: list[str]) -> str:
    if added and len(added) == len(removed):
        stripped_add = [XML_LABEL_STRIP_RE.sub("", ln).strip() for ln in added]
        stripped_rem = [XML_LABEL_STRIP_RE.sub("", ln).strip() for ln in removed]
        if stripped_add == stripped_rem and any(
            "string=" in ln or "help=" in ln for ln in added + removed
        ):
            return "label_or_translation"
    return "view_or_owl"


def _classify_file_change(rel: str, hunks: tuple[list[str], list[str]]) -> str:
    added, removed = hunks
    norm = rel.replace("\\", "/")
    parts = norm.split("/")
    suffix = Path(norm).suffix.lower()
    if suffix in {".po", ".pot"}:
        return "label_or_translation"
    if "security" in parts or "migrations" in parts:
        return "schema_security_or_inherit"
    if norm.endswith("__manifest__.py"):
        if any("depends" in ln for ln in added + removed) or not (added or removed):
            return "schema_security_or_inherit"
        return "model_logic"
    if "tests" in parts or Path(norm).name.startswith("test_"):
        return "tests_only"
    if suffix == ".py":
        return _classify_py_hunks(norm, added, removed)
    if suffix == ".xml":
        return _classify_xml_hunks(added, removed)
    if suffix in {".js", ".css", ".scss"} or "static" in parts:
        return "view_or_owl"
    return "model_logic"


def _select_scope_and_gates(
    change_kinds: set[str],
    has_reverse_deps: bool,
) -> tuple[str, list[str], bool, bool]:
    cascadable = bool(
        change_kinds & {"schema_security_or_inherit", "model_logic", "view_or_owl"}
    )
    if "schema_security_or_inherit" in change_kinds or (
        has_reverse_deps and cascadable
    ):
        return "cross_module_cascade", list(FULL_STATIC_GATES), True, True
    if "model_logic" in change_kinds:
        return "module_feature", list(FULL_STATIC_GATES), False, False
    if change_kinds & {"domain_logic", "view_or_owl", "tests_only"}:
        return "slice_cr", list(SLICE_CR_GATES), False, False
    return "micro_tinker", list(TIER_1_MICRO_GATES), False, False


@dataclass(frozen=True)
class _TopologyInput:
    changed_files: list[str]
    change_kinds: list[str]
    affected_modules: list[str]
    reverse_dependents: dict[str, list[str]]
    required_gates: list[str]


def _build_graph_topology(
    topo: _TopologyInput,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    nodes: list[dict[str, str]] = [
        {"id": "diff", "label": f"Changes ({len(topo.changed_files)} files)"},
        {"id": "kinds", "label": "Kinds: " + (", ".join(topo.change_kinds) or "none")},
        {"id": "gates", "label": f"Gates ({len(topo.required_gates)})"},
    ]
    edges: list[dict[str, str]] = [{"from": "diff", "to": "kinds", "label": "ast/diff"}]
    for idx, mod in enumerate(topo.affected_modules):
        nid = f"mod_{idx}"
        nodes.append({"id": nid, "label": f"Addon: {mod}"})
        edges.append({"from": "kinds", "to": nid, "label": "touches"})
        edges.append({"from": nid, "to": "gates", "label": "verify"})
        for dep_idx, rdep in enumerate(topo.reverse_dependents.get(mod, [])):
            rnid = f"rdep_{idx}_{dep_idx}"
            nodes.append({"id": rnid, "label": f"Dependent: {rdep}"})
            edges.append({"from": nid, "to": rnid, "label": "depends"})
            edges.append({"from": rnid, "to": "gates", "label": "cascade"})
    if not topo.affected_modules:
        edges.append({"from": "kinds", "to": "gates", "label": "verify"})
    return nodes, edges


@dataclass(frozen=True)
class ImpactOptions:
    """Optional overrides for deterministic impact graph analysis."""

    module: str | None = None
    base_ref: str | None = None
    diff_text: str | None = None
    changed_files: list[str] | None = None


def analyze_impact(
    repo_root: Path,
    options: ImpactOptions | None = None,
) -> ImpactGraphReport:
    """Compute scoped impact chain from git diff, module path, or explicit diff."""
    root = repo_root.resolve()
    opts = options or ImpactOptions()
    _ = load_harness_config(root)

    raw_diff = (
        opts.diff_text
        if opts.diff_text is not None
        else _collect_git_diff_text(root, opts.base_ref)
    )
    hunks_by_file = _parse_hunks_by_file(raw_diff)
    if opts.changed_files is not None:
        files = sorted(set(opts.changed_files))
    elif hunks_by_file:
        files = sorted(hunks_by_file)
    else:
        files = _collect_changed_paths(root, opts.base_ref)

    scoped_files = [
        f
        for f in files
        if f.startswith("02_modules/")
        and (opts.module is None or _extract_addon_from_rel(f) == opts.module)
    ]
    kinds_set: set[str] = set()
    primary_mods: set[str] = set([opts.module] if opts.module else [])
    for rel in scoped_files:
        mod = _extract_addon_from_rel(rel)
        if mod:
            primary_mods.add(mod)
        kinds_set.add(_classify_file_change(rel, hunks_by_file.get(rel, ([], []))))

    rev_map = _build_reverse_dep_map(root)
    rev_deps = {m: rev_map[m] for m in sorted(primary_mods) if rev_map.get(m)}
    scope_tier, req_gates, req_upgrade, req_runtime = _select_scope_and_gates(
        kinds_set,
        bool(rev_deps),
    )
    active_rev_deps = rev_deps if scope_tier == "cross_module_cascade" else {}
    all_mods = sorted(primary_mods | {d for ds in active_rev_deps.values() for d in ds})

    sorted_kinds = sorted(kinds_set)
    nodes, edges = _build_graph_topology(
        _TopologyInput(
            changed_files=scoped_files,
            change_kinds=sorted_kinds,
            affected_modules=sorted(primary_mods),
            reverse_dependents=active_rev_deps,
            required_gates=req_gates,
        )
    )
    view_hint = bool(
        "label_or_translation" in kinds_set or "view_or_owl" in kinds_set
    )
    return ImpactGraphReport(
        scope_tier=scope_tier,
        change_kinds=sorted_kinds,
        changed_files=scoped_files,
        affected_modules=all_mods,
        reverse_dependents=active_rev_deps,
        nodes=nodes,
        edges=edges,
        required_gates=req_gates,
        requires_db_upgrade=req_upgrade,
        requires_runtime=req_runtime,
        view_render_hint=view_hint,
    )
