"""Deterministic README.rst (oca-gen-addon-readme) and REFERENCE.md renderers."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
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


def find_gen_readme_bin(repo_root: Path | None = None) -> str | None:
    """Locate oca-gen-addon-readme inside active Python venv or PATH."""
    py_dir = Path(sys.executable).resolve().parent
    candidates = [py_dir / "oca-gen-addon-readme.exe", py_dir / "oca-gen-addon-readme"]
    if repo_root is not None:
        venv_scripts = repo_root / ".venv" / ("Scripts" if sys.platform.startswith("win") else "bin")
        candidates.extend([venv_scripts / "oca-gen-addon-readme.exe", venv_scripts / "oca-gen-addon-readme"])
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return shutil.which("oca-gen-addon-readme")


def _normalize_staged_lf(staged: Path) -> None:
    for rel_glob in ("__manifest__.py", "readme/*.md", "readme/*.rst", "readme/newsfragments/*.md"):
        for fpath in staged.glob(rel_glob):
            if fpath.is_file():
                fpath.write_bytes(fpath.read_bytes().replace(b"\r\n", b"\n"))


def render_readme(
    addon_dir: Path,
    repo_root: Path,
    *,
    series: str | None = None,
    dry_run_dir: Path | None = None,
) -> str:
    """Render README.rst via oca-gen-addon-readme in an LF-normalized staging copy."""
    import tempfile

    pkg = _pkg()
    cfg = pkg.load_odoo_docs_config(repo_root)
    ser = series or pkg.resolve_series(repo_root)
    exe = find_gen_readme_bin(repo_root)
    if not exe:
        raise RuntimeError("oca-gen-addon-readme executable not found")
    stage_root = dry_run_dir if dry_run_dir is not None else Path(tempfile.mkdtemp(prefix="render_"))
    cleanup = dry_run_dir is None
    try:
        stage_root.mkdir(parents=True, exist_ok=True)
        staged = stage_root / addon_dir.name
        if staged.exists():
            shutil.rmtree(staged)
        shutil.copytree(addon_dir, staged, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        _normalize_staged_lf(staged)
        if not (staged / "readme" / "DESCRIPTION.md").is_file() and not (staged / "readme" / "DESCRIPTION.rst").is_file():
            return ""
        proc = subprocess.run(
            [exe, "--org-name", cfg["org_name"], "--repo-name", cfg["repo_name"], "--branch", ser, "--addon-dir", str(staged)],
            cwd=str(repo_root),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if proc.returncode != 0:
            raise RuntimeError(f"oca-gen-addon-readme failed ({proc.returncode}): {proc.stderr or proc.stdout}")
        readme_path = staged / "README.rst"
        if not readme_path.is_file():
            return ""
        text = readme_path.read_text(encoding="utf-8").replace("\r\n", "\n")
        if dry_run_dir is None:
            (addon_dir / "README.rst").write_text(text, encoding="utf-8", newline="\n")
        return text
    finally:
        if cleanup and stage_root.exists():
            shutil.rmtree(stage_root, ignore_errors=True)


def _format_models_section(models: list[dict[str, Any]]) -> list[str]:
    if not models:
        return ["## Models", "", "_None_", ""]
    lines = ["## Models", ""]
    for mod in models:
        inh = f" (inherit: {', '.join(mod['inherit'])})" if mod["inherit"] else ""
        lines.append(f"### `{mod['name']}` (`{mod['kind']}`){inh}")
        lines.append("")
        if mod["fields"]:
            lines.extend(["| Field | Type | Comodel | Required | Store |", "| --- | --- | --- | --- | --- |"])
            for fld in mod["fields"]:
                lines.append(f"| `{fld['name']}` | `{fld['type']}` | `{fld['comodel'] or '-'}` | `{fld['required']}` | `{fld['store']}` |")
            lines.append("")
    return lines


def _format_summary_tables(facts: dict[str, Any]) -> list[str]:
    lines: list[str] = ["## Security", ""]
    acl = facts["security"]["acl"]
    if acl:
        lines.extend(["| ACL ID | Model | Group | Perm |", "| --- | --- | --- | --- |"])
        lines.extend(f"| `{a['id']}` | `{a['model']}` | `{a['group'] or 'public'}` | `{a['perm']}` |" for a in acl)
    else:
        lines.append("_No ACL rules_")
    lines.extend(["", "## UI & Routes", ""])
    lines.append(f"- Views: {len(facts['ui']['views'])}, Actions: {len(facts['ui']['actions'])}, Menus: {len(facts['ui']['menus'])}, Reports: {len(facts['ui']['reports'])}")
    lines.append(f"- Routes: {len(facts['routes'])}, Crons: {len(facts['automation']['crons'])}, Tests: {len(facts['tests'])}, Dynamic entries: {len(facts['dynamic'])}")
    lines.append("")
    return lines


def render_reference_md(facts: dict[str, Any]) -> str:
    """Deterministically render centralized technical REFERENCE.md from facts.json."""
    man = facts["manifest"]
    deps = ", ".join(f"`{d}`" for d in man["depends"]) or "_none_"
    lines = [
        f"# Technical Reference: `{facts['target_unit']}`",
        "",
        f"- **Series:** `{facts['series']}`",
        f"- **Version:** `{man['version']}`",
        f"- **License:** `{man['license'] or 'UNSPECIFIED'}`",
        f"- **Depends:** {deps}",
        f"- **Source SHA-256:** `{facts['source_sha256']}`",
        "",
    ]
    lines.extend(_format_models_section(facts["models"]))
    lines.extend(_format_summary_tables(facts))
    return "\n".join(lines)
