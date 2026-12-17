"""Build source-grounded S3 drafts without touching the AADR-08 release path."""

from __future__ import annotations

import argparse
import ast
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any

from jsonschema import Draft202012Validator

SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "tech_spec.v1.json"


def _safe_file(root: Path, relative: str, prefix: str) -> Path:
    rel = PurePosixPath(relative)
    if rel.is_absolute() or ".." in rel.parts or "\\" in relative or ":" in relative:
        raise ValueError(f"invalid source path or draft_paths: {relative}")
    if not relative.startswith(prefix):
        raise ValueError(f"invalid source path or draft_paths: {relative}")
    target = root.joinpath(*rel.parts)
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"source path or draft_paths escapes root: {relative}")
    if any(path.is_symlink() for path in (target, *target.parents) if path.is_relative_to(root)):
        raise ValueError(f"source path or draft_paths contains symlink: {relative}")
    return target


def _symbols(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            found.add(node.name)
        if isinstance(node, ast.ClassDef):
            found.update(
                f"{node.name}.{child.name}"
                for child in node.body
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            )
    return found


def _validate(root: Path, payload: dict[str, Any]) -> tuple[Path, Path]:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    errors = list(Draft202012Validator(schema).iter_errors(payload))
    if errors:
        raise ValueError(f"invalid tech_spec: {errors[0].json_path}: {errors[0].message}")
    unit = payload["target_unit"]
    technical = _safe_file(root, payload["draft_paths"]["technical"], f"docs/technical/{unit}.md")
    user = _safe_file(root, payload["draft_paths"]["user_guide"], f"docs/user-guide/{unit}.md")
    if technical.as_posix() != (root / "docs" / "technical" / f"{unit}.md").as_posix():
        raise ValueError("draft_paths technical must use the unit path")
    if user.as_posix() != (root / "docs" / "user-guide" / f"{unit}.md").as_posix():
        raise ValueError("draft_paths user_guide must use the unit path")
    spec = _safe_file(root, f"docs/02_specs/{unit}/{unit}.md", "docs/02_specs/")
    if not spec.is_file():
        raise ValueError(f"missing or unsafe AC spec: {spec}")
    spec_text = spec.read_text(encoding="utf-8")
    ac_ids = set(re.findall(r"(?m)^#{1,6}\s+(AC-[0-9]{2,})\b", spec_text))
    ac_ids.update(re.findall(r"(?m)^\|\s*(AC-[0-9]{2,})\s*\|", spec_text))
    for source in payload["sources"]:
        _validate_source(root, unit, source, ac_ids)
    return technical, user


def _validate_source(root: Path, unit: str, source: dict[str, Any], ac_ids: set[str]) -> None:
    path = source["path"]
    allowed = (f"02_modules/apps/{unit}/", f"02_modules/custom/{unit}/")
    if not path.startswith(allowed):
        raise ValueError(f"source path outside target_unit: {path}")
    file = _safe_file(root, path, "02_modules/")
    if not file.is_file() or file.suffix != ".py":
        raise ValueError(f"invalid source path: {path}")
    if source["symbol"] not in _symbols(file):
        raise ValueError(f"unknown source symbol: {source['symbol']}")
    for ac_ref in source["ac_refs"]:
        if ac_ref not in ac_ids:
            raise ValueError(f"unknown AC reference: {ac_ref}")


def _render(unit: str, sources: list[dict[str, Any]], note_key: str, title: str) -> str:
    lines = [f"# {title}: {unit}", "", "Review status: pending_human", "", "## Grounded notes", ""]
    for source in sources:
        refs = ", ".join(source["ac_refs"])
        lines += [source[note_key], "", f"Source: `{source['path']}::{source['symbol']}`; AC: {refs}", ""]
    return "\n".join(lines)


def build_drafts(root: Path, payload: dict[str, Any]) -> tuple[Path, Path]:
    """Validate a tech spec, then write two pending-review drafts only."""
    root = root.resolve()
    technical, user = _validate(root, payload)
    if technical.exists() or user.exists():
        raise ValueError("draft_paths already exist; human-reviewed drafts cannot be overwritten")
    for path in (technical, user):
        path.parent.mkdir(parents=True, exist_ok=True)
    unit, sources = payload["target_unit"], payload["sources"]
    try:
        technical.write_text(_render(unit, sources, "technical_note", "Technical draft"), encoding="utf-8")
        user.write_text(_render(unit, sources, "user_note", "User guide draft"), encoding="utf-8")
    except OSError:
        technical.unlink(missing_ok=True)
        user.unlink(missing_ok=True)
        raise
    return technical, user


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build pending-review S3 documentation drafts")
    parser.add_argument("tech_spec", type=Path)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    payload = json.loads(args.tech_spec.read_text(encoding="utf-8"))
    paths = build_drafts(args.root, payload)
    for path in paths:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
