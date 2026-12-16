"""Modular AADR-08 Odoo technical documentation package."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import yaml

FRAGMENT_RE = re.compile(r"^([A-Za-z0-9_-]+)\.(breaking|removal|feature|bugfix|doc|misc)\.md$")
SERIES_RE = re.compile(r"^(\d+\.\d+)")
CATEGORY_ORDER = ("breaking", "removal", "feature", "bugfix", "doc", "misc")


class DocsParseError(Exception):
    """Raised when addon source parsing fails (DOCS-009, exit 2)."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.code = "DOCS-009"
        self.exit_code = 2


def load_sibling(module_name: str) -> Any:
    """Import a sibling module inside docs_pkg without hyphenated package paths."""
    full_name = f"_aadr08_docs_pkg.{module_name}"
    mod_path = Path(__file__).resolve().parent / f"{module_name}.py"
    spec = importlib.util.spec_from_file_location(full_name, mod_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load sibling docs_pkg module: {module_name}")
    import sys

    if full_name not in sys.modules:
        mod = importlib.util.module_from_spec(spec)
        sys.modules[full_name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[full_name]


def canonical_json(data: Any) -> str:
    """Serialize JSON canonically: sorted keys, UTF-8, indent=2, trailing LF."""
    return json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2) + "\n"


def sha256_bytes(raw: bytes) -> str:
    """Return sha256-prefixed lowercase hex digest for raw bytes."""
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def sha256_text(text: str) -> str:
    """Return sha256-prefixed lowercase hex digest for LF-normalized UTF-8 text."""
    return sha256_bytes(text.replace("\r\n", "\n").encode("utf-8"))


def version_key(ver: str) -> tuple[int, ...]:
    """Parse dotted Odoo version string into an integer comparison tuple."""
    parts = [int(p) for p in re.findall(r"\d+", ver)]
    return tuple(parts)


def resolve_series(repo_root: Path | None) -> str:
    """Resolve active Odoo major.minor series via harness.standards or default 19.0."""
    if repo_root is not None:
        try:
            from harness.standards import detect_project_odoo_version

            det = detect_project_odoo_version(repo_root)
            match = SERIES_RE.match(str(det.version))
            if match:
                return match.group(1)
        except (OSError, ValueError, RuntimeError):
            pass
    return "19.0"


def resolve_addon_dir(repo_root: Path, target_unit: str) -> tuple[str, Path]:
    """Locate an addon under 02_modules/apps or 02_modules/custom."""
    for tier in ("apps", "custom"):
        cand = repo_root / "02_modules" / tier / target_unit
        if (cand / "__manifest__.py").is_file() or cand.is_dir():
            return tier, cand
    raise FileNotFoundError(f"Addon not found under 02_modules/{{apps,custom}}: {target_unit}")


def load_odoo_docs_config(repo_root: Path) -> dict[str, Any]:
    """Read plugins.odoo_stack.docs and git.default_branch from harness/config.yaml."""
    cfg_path = repo_root / "harness" / "config.yaml"
    cfg: dict[str, Any] = {}
    if cfg_path.is_file():
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    docs_cfg = ((cfg.get("plugins") or {}).get("odoo_stack") or {}).get("docs") or {}
    git_cfg = cfg.get("git") or {}
    return {
        "org_name": str(docs_cfg.get("org_name") or "apps_lab"),
        "repo_name": str(docs_cfg.get("repo_name") or "apps_lab"),
        "default_branch": str(git_cfg.get("default_branch") or "main"),
    }


def git_out(repo_root: Path, *args: str) -> tuple[int, str]:
    """Run git in repo_root returning (returncode, stdout_stripped)."""
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return proc.returncode, proc.stdout.strip()


def latest_snapshot_path(repo_root: Path, target_unit: str) -> Path | None:
    """Return path to highest-version release snapshot for target_unit, or None."""
    rel_dir = repo_root / "docs" / "06_project" / "modules" / target_unit / "releases"
    if not rel_dir.is_dir():
        return None
    snaps = sorted(rel_dir.glob("*.facts.json"))
    if not snaps:
        return None
    return max(snaps, key=lambda p: version_key(p.name.removesuffix(".facts.json")))


def parse_newsfragments(addon_dir: Path) -> tuple[list[dict[str, str]], list[str]]:
    """Parse readme/newsfragments/*.md returning (valid_fragments, error_messages)."""
    nf_dir = addon_dir / "readme" / "newsfragments"
    if not nf_dir.is_dir():
        return [], []
    fragments: list[dict[str, str]] = []
    errors: list[str] = []
    for path in sorted(nf_dir.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        match = FRAGMENT_RE.match(path.name)
        if not match:
            errors.append(f"Invalid newsfragment filename: {path.name}")
            continue
        lines = [ln.rstrip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if not lines or len(lines) > 5 or any(ln.lstrip().startswith("#") for ln in lines):
            errors.append(f"Newsfragment must be 1-5 non-heading lines: {path.name}")
            continue
        fragments.append(
            {
                "id": match.group(1),
                "category": match.group(2),
                "filename": path.name,
                "text": " ".join(lines),
            }
        )
    cat_rank = {c: i for i, c in enumerate(CATEGORY_ORDER)}
    fragments.sort(key=lambda item: (cat_rank.get(item["category"], 99), item["id"]))
    return fragments, errors
