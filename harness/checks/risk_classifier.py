"""Deterministic Risk, Core-Codebase & HITL Tier Classifier."""

from __future__ import annotations

import ast
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

from harness.checks.ac_lint import check_ac_quality
from harness.checks.ba_diagram_gate import FLOW_EDGE_RE, STATE_EDGE_RE, detect_spec_kind
from harness.checks.freeze_lock import normalize_rel_posix
from harness.checks.odoo19_index import load_upstream_core_index
from harness.config import get_requirements_dir, get_specs_dir, load_harness_config

XML_INHERIT_REF_RE = re.compile(
    r"""(?:name=["']inherit_id["'][^>]*\bref=["']([a-z0-9_]+\.[a-z0-9_]+)["']"""
    r"""|\binherit_id=["']([a-z0-9_]+\.[a-z0-9_]+)["'])"""
)
JS_CORE_IMPORT_RE = re.compile(
    r"""["']@(?:web|mail|point_of_sale|sale|account|stock|hr|mrp|crm|website)/"""
)

DEFAULT_RISK_CONFIG: dict[str, Any] = {
    "core_codebase_index": True,
    "high_paths": [
        "security/", "migrations/", "controllers/", "hooks.py", "harness/",
        "docker/", ".github/workflows/",
    ],
    "high_patterns": [
        ".sudo(", 'auth="public"', "auth='public'", 'auth="none"', "auth='none'",
        "csrf=False", "cr.execute(", "SQL(", "pre_init_hook", "post_init_hook",
        'noupdate="1"',
    ],
    "reverse_dep_threshold": 2,
}
DEFAULT_EVIDENCE_HINTS: dict[str, int] = {
    "flow_nodes_gte": 3,
    "state_transitions_gte": 2,
}


@dataclass
class ClassificationResult:
    """Result of deterministic Risk x AC-Clarity HITL classification."""

    module: str | None
    work_kind: str
    ac_clarity: str
    risk_level: str
    tier: str
    needs_arch_design: bool
    required_hitl: list[str]
    evidence_mode: str
    merge_allowed: bool
    core_touches: list[str]
    risk_signals: list[str]
    analyzed_files: list[str]

    def to_dict(self) -> dict[str, Any]:
        """Serialize classification result to dictionary."""
        return asdict(self)


def _rel_posix(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix().replace("\\", "/")


def _find_addon_dir(module: str, root: Path) -> Path | None:
    for tier in ("apps", "custom"):
        candidate = root / "02_modules" / tier / module
        if (candidate / "__manifest__.py").is_file():
            return candidate
    return None


def _git_changed_files(root: Path, base_ref: str | None) -> list[Path]:
    rel_paths: set[str] = set()
    cmds: list[list[str]] = (
        [["diff", "--name-only", f"{base_ref}...HEAD"]]
        if base_ref
        else [
            ["diff", "--cached", "--name-only"],
            ["diff", "--name-only"],
            ["ls-files", "--others", "--exclude-standard"],
        ]
    )
    for git_args in cmds:
        proc = subprocess.run(
            ["git", *git_args],
            cwd=str(root),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                cleaned = line.strip().replace("\\", "/")
                if cleaned:
                    rel_paths.add(cleaned)
    return [root / p for p in sorted(rel_paths) if (root / p).is_file()]


def _collect_target_files(
    root: Path,
    module: str | None,
    paths: Iterable[Path],
    base_ref: str | None,
) -> list[Path]:
    collected: dict[str, Path] = {}

    def _add(p: Path) -> None:
        resolved = p if p.is_absolute() else (root / p)
        if resolved.is_file():
            collected[_rel_posix(resolved, root)] = resolved.resolve()
        elif resolved.is_dir():
            for child in sorted(resolved.rglob("*")):
                if child.is_file() and "__pycache__" not in child.parts:
                    collected[_rel_posix(child, root)] = child.resolve()

    if module:
        addon_dir = _find_addon_dir(module, root)
        if addon_dir is not None:
            _add(addon_dir)
        specs_root = get_specs_dir(root)
        spec_md = specs_root / f"{module}.md"
        if spec_md.is_file():
            _add(spec_md)
        spec_dir = specs_root / module
        if spec_dir.is_dir():
            _add(spec_dir)
        req_dir = get_requirements_dir(root)
        if req_dir.is_dir():
            for req in sorted(req_dir.glob(f"{module}*.md")):
                _add(req)

    for item in paths:
        _add(item)

    if not module and not list(paths):
        for changed in _git_changed_files(root, base_ref):
            _add(changed)

    return [collected[k] for k in sorted(collected)]


def _is_test_file(rel_posix: str) -> bool:
    parts = rel_posix.split("/")
    return "tests" in parts or "tests_harness" in parts or parts[-1].startswith("test_")


def _extract_py_inherits(py_file: Path) -> list[str]:
    try:
        tree = ast.parse(py_file.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    found: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        for stmt in node.body:
            if not isinstance(stmt, ast.Assign):
                continue
            if not any(isinstance(t, ast.Name) and t.id == "_inherit" for t in stmt.targets):
                continue
            if isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                found.append(stmt.value.value)
            elif isinstance(stmt.value, (ast.List, ast.Tuple)):
                for elt in stmt.value.elts:
                    if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                        found.append(elt.value)
    return found


def _count_reverse_deps(module: str, root: Path) -> int:
    count = 0
    for tier in ("apps", "custom"):
        tier_dir = root / "02_modules" / tier
        if not tier_dir.is_dir():
            continue
        for manifest in tier_dir.glob("*/__manifest__.py"):
            if manifest.parent.name == module:
                continue
            try:
                data = ast.literal_eval(manifest.read_text(encoding="utf-8"))
            except (SyntaxError, ValueError, TypeError, OSError):
                data = None
            deps = data.get("depends") if isinstance(data, dict) else None
            if isinstance(deps, (list, tuple)) and module in deps:
                count += 1
    return count


def _count_diagram_complexity(spec_dir: Path) -> tuple[int, int]:
    flow_edges = 0
    state_transitions = 0
    flow_mmd = spec_dir / "flow.mmd"
    if flow_mmd.is_file():
        for line in flow_mmd.read_text(encoding="utf-8", errors="replace").splitlines():
            if FLOW_EDGE_RE.search(line.strip()):
                flow_edges += 1
    state_mmd = spec_dir / "state.mmd"
    if state_mmd.is_file():
        for line in state_mmd.read_text(encoding="utf-8", errors="replace").splitlines():
            if STATE_EDGE_RE.search(line.strip()):
                state_transitions += 1
    return flow_edges, state_transitions


def _matches_high_path(rel_posix: str, pattern: str) -> bool:
    norm = normalize_rel_posix(pattern)
    if not norm:
        return False
    if norm.endswith("/"):
        return rel_posix.startswith(norm) or f"/{norm}" in f"/{rel_posix}"
    return rel_posix == norm or rel_posix.endswith(f"/{norm}") or f"/{norm}" in rel_posix


def classify_change(
    repo_root: Path,
    *,
    module: str | None = None,
    paths: Iterable[Path] = (),
    base_ref: str | None = None,
    kind: str | None = None,
) -> ClassificationResult:
    """Classify a module or diff into HITL tier T0-T3 using Risk x AC Clarity."""
    root = repo_root.resolve()
    cfg = load_harness_config(root)
    risk_cfg = DEFAULT_RISK_CONFIG
    ev_cfg = {"video_required_if": DEFAULT_EVIDENCE_HINTS}

    path_list = list(paths)
    files = _collect_target_files(root, module, path_list, base_ref)
    analyzed = [_rel_posix(f, root) for f in files]

    core_index = load_upstream_core_index(root) if risk_cfg.get("core_codebase_index", True) else {}
    core_modules = set(core_index.keys())
    core_models = {m for entry in core_index.values() for m in entry.get("models", ())}

    core_touches: list[str] = []
    risk_signals: list[str] = []
    high_paths = [str(p) for p in risk_cfg.get("high_paths", [])]
    high_patterns = [str(p) for p in risk_cfg.get("high_patterns", [])]

    for file_path, rel in zip(files, analyzed, strict=True):
        for hp in high_paths:
            if _matches_high_path(rel, hp):
                sig = f"high_path:{hp}@{rel}"
                if sig not in risk_signals:
                    risk_signals.append(sig)

        if _is_test_file(rel):
            continue

        suffix = file_path.suffix.lower()
        if suffix not in {".py", ".xml", ".js"}:
            continue
        text = file_path.read_text(encoding="utf-8", errors="replace")

        for pat in high_patterns:
            if pat in text:
                sig = f"high_pattern:{pat}@{rel}"
                if sig not in risk_signals:
                    risk_signals.append(sig)

        if suffix == ".py":
            for model_name in _extract_py_inherits(file_path):
                if model_name in core_models:
                    touch = f"core_model_inherit:{model_name}"
                    if touch not in core_touches:
                        core_touches.append(touch)
        elif suffix == ".xml":
            for match in XML_INHERIT_REF_RE.finditer(text):
                xml_ref = match.group(1) or match.group(2)
                if "." in xml_ref:
                    ref_mod = xml_ref.split(".", 1)[0]
                    if ref_mod in core_modules:
                        touch = f"core_view_inherit:{xml_ref}"
                        if touch not in core_touches:
                            core_touches.append(touch)
        elif suffix == ".js":
            if "patch(" in text and JS_CORE_IMPORT_RE.search(text):
                touch = f"core_js_patch:{rel}"
                if touch not in core_touches:
                    core_touches.append(touch)

    if module:
        rev_deps = _count_reverse_deps(module, root)
        threshold = int(risk_cfg.get("reverse_dep_threshold", 2))
        if rev_deps >= threshold:
            risk_signals.append(f"reverse_deps:{rev_deps}")

    has_module_files = any(rel.startswith("02_modules/") for rel in analyzed)
    specs_root = get_specs_dir(root, cfg)
    spec_md_path = specs_root / f"{module}.md" if module else None
    has_spec_md = bool(spec_md_path and spec_md_path.is_file())
    if kind is not None:
        work_kind = kind
    elif module and has_spec_md:
        work_kind = detect_spec_kind(module, root)
    elif not module and not has_module_files and not risk_signals and not core_touches:
        work_kind = "chore"
    else:
        work_kind = "small_feature"

    if module and has_spec_md:
        ac_clarity = check_ac_quality(module, root).clarity
    elif work_kind in {"chore", "bugfix", "tinker"}:
        ac_clarity = "NOT_APPLICABLE"
    else:
        ac_clarity = "MISSING"

    risk_level = "HIGH" if (core_touches or risk_signals) else "LOW"

    spec_dir = specs_root / module if module else None
    addon_dir = _find_addon_dir(module, root) if module else None
    has_arch_design_docs = bool(
        spec_dir
        and ((spec_dir / "architecture.md").is_file() or (spec_dir / "design.md").is_file())
    )
    needs_arch_design = bool(
        work_kind == "workflow"
        or has_arch_design_docs
        or any(rel.startswith(("docs/03_adr/", "docs/adr/")) for rel in analyzed)
        or any("/migrations/" in f"/{rel}" for rel in analyzed)
        or any(t.startswith("core_model_inherit:") for t in core_touches)
        or (module is not None and addon_dir is None)
    )

    if work_kind == "chore" and risk_level == "LOW":
        tier = "T0"
        required_hitl: list[str] = []
        evidence_mode = "none"
        merge_allowed = True
    elif ac_clarity == "UNCLEAR":
        tier = "T3"
        required_hitl = ["HITL-1:spec"]
        if needs_arch_design:
            required_hitl.append("HITL-2:arch_design")
        evidence_mode = "none"
        merge_allowed = False
    else:
        tier = "T2" if risk_level == "HIGH" else "T1"
        required_hitl = []
        if (module and has_spec_md) or work_kind not in {"bugfix", "tinker"}:
            required_hitl.append("HITL-1:spec")
        if needs_arch_design:
            required_hitl.append("HITL-2:arch_design")
        if tier == "T2":
            required_hitl.append("HITL-3:code_core")
        required_hitl.extend(["HITL-4:acceptance", "HITL-5:release"])
        merge_allowed = True

        video_cfg = ev_cfg["video_required_if"]
        flow_gte = video_cfg["flow_nodes_gte"]
        state_gte = video_cfg["state_transitions_gte"]
        flow_edges, state_trans = _count_diagram_complexity(spec_dir) if spec_dir else (0, 0)
        if work_kind == "workflow" or flow_edges >= flow_gte or state_trans >= state_gte:
            evidence_mode = "video"
        elif (
            work_kind in {"small_feature", "data_only", "tinker", "bugfix"}
            or any(
                any(seg in rel.split("/") for seg in ("views", "report", "static"))
                for rel in analyzed
            )
        ):
            evidence_mode = "screenshot"
        else:
            evidence_mode = "none"

    return ClassificationResult(
        module=module,
        work_kind=work_kind,
        ac_clarity=ac_clarity,
        risk_level=risk_level,
        tier=tier,
        needs_arch_design=needs_arch_design,
        required_hitl=required_hitl,
        evidence_mode=evidence_mode,
        merge_allowed=merge_allowed,
        core_touches=core_touches,
        risk_signals=risk_signals,
        analyzed_files=analyzed,
    )
