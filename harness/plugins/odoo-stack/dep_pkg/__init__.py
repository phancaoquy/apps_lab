"""Modular AADR-03 Core boundary, dependency DAG, layering, and footprint package."""

from __future__ import annotations

import ast
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from harness.core.plugin_loader import load_module_from_path


class DepParseError(Exception):
    """Raised on malformed __manifest__.py or unreadable AST (exit 2)."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.exit_code = 2


def load_sibling(module_name: str) -> Any:
    """Import sibling module inside _aadr03_dep_pkg safely."""
    pkg_name = "_aadr03_dep_pkg"
    dep_dir = Path(__file__).resolve().parent
    load_module_from_path(
        dep_dir / "__init__.py",
        mod_name=pkg_name,
        contain_within=dep_dir,
        cache=True,
        submodule_search_locations=[str(dep_dir)],
    )
    return load_module_from_path(
        dep_dir / f"{module_name}.py",
        mod_name=f"{pkg_name}.{module_name}",
        contain_within=dep_dir,
        cache=True,
    )


def load_docs_sibling(module_name: str) -> Any:
    """Reuse docs_pkg helper within odoo-stack without hyphenated imports."""
    docs_dir = Path(__file__).resolve().parents[1] / "docs_pkg"
    pkg = load_module_from_path(
        docs_dir / "__init__.py",
        mod_name="_aadr08_docs_pkg",
        contain_within=docs_dir,
        cache=True,
        submodule_search_locations=[str(docs_dir)],
    )
    return pkg.load_sibling(module_name)


def canonical_json(data: Any) -> str:
    """Serialize data deterministically."""
    return json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2) + "\n"


def sha256_bytes(raw: bytes) -> str:
    """Return sha256:<hex> digest."""
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def sha256_file(path: Path) -> str:
    """Return sha256:<hex> digest of a file."""
    return sha256_bytes(path.read_bytes())


def resolve_primary_repo_root(repo_root: Path) -> Path:
    """Resolve primary repo root across worktrees via git rev-parse --git-common-dir."""
    root = repo_root.resolve()
    if not (root / ".git").exists():
        return root
    proc = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=str(root), check=False, capture_output=True, text=True, encoding="utf-8")
    if proc.returncode == 0 and proc.stdout.strip():
        gdir = Path(proc.stdout.strip())
        if not gdir.is_absolute():
            gdir = (root / gdir).resolve()
        if gdir.name == ".git":
            return gdir.parent
    return root


def read_manifest(manifest_path: Path) -> dict[str, Any]:
    """Safely evaluate __manifest__.py dict or raise DepParseError (exit 2)."""
    try:
        obj = ast.literal_eval(manifest_path.read_text(encoding="utf-8"))
    except (SyntaxError, ValueError, TypeError, OSError) as exc:
        raise DepParseError(f"Invalid __manifest__.py in {manifest_path}: {exc}") from exc
    if not isinstance(obj, dict):
        raise DepParseError(f"__manifest__.py must evaluate to a dict: {manifest_path}")
    return obj


def discover_all_addons(repo_root: Path) -> dict[str, tuple[str, Path, dict[str, Any]]]:
    """Discover all addons under 02_modules/{apps,custom}/ mapped by unit name."""
    out: dict[str, tuple[str, Path, dict[str, Any]]] = {}
    for tier in ("apps", "custom"):
        tdir = repo_root / "02_modules" / tier
        if not tdir.is_dir():
            continue
        for addon in sorted(p for p in tdir.iterdir() if p.is_dir()):
            mpath = addon / "__manifest__.py"
            if mpath.is_file():
                out[addon.name] = (tier, addon, read_manifest(mpath))
    return out
