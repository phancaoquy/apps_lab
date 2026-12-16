"""Project-wide technical index aggregator (AADR-08 §3.2, AC-14)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import canonical_json, load_sibling, sha256_text, version_key


def _classify_models(facts: dict[str, Any]) -> tuple[list[str], list[str]]:
    owned: set[str] = set()
    extended: set[str] = set()
    for mod in facts.get("models", []):
        mname = str(mod.get("name") or "")
        inhs = [str(x) for x in mod.get("inherit", [])]
        for inh in inhs:
            extended.add(inh)
        if mname and not mname.startswith("_anon.") and mname not in inhs:
            owned.add(mname)
    return sorted(owned), sorted(extended)


def _find_tier(repo_root: Path, unit: str) -> str:
    if (repo_root / "02_modules" / "custom" / unit).is_dir():
        return "custom"
    return "apps"


def _collect_release_facts(repo_root: Path) -> dict[str, tuple[str, dict[str, Any], str]]:
    mod_root = repo_root / "docs" / "06_project" / "modules"
    out: dict[str, tuple[str, dict[str, Any], str]] = {}
    if not mod_root.is_dir():
        return out
    for unit_dir in sorted(p for p in mod_root.iterdir() if p.is_dir()):
        rel_dir = unit_dir / "releases"
        if not rel_dir.is_dir():
            continue
        snaps = sorted(rel_dir.glob("*.facts.json"))
        if not snaps:
            continue
        latest = max(snaps, key=lambda p: version_key(p.name.removesuffix(".facts.json")))
        raw = latest.read_text(encoding="utf-8")
        facts = json.loads(raw)
        out[unit_dir.name] = (_find_tier(repo_root, unit_dir.name), facts, sha256_text(raw))
    return out


def _collect_working_facts(repo_root: Path) -> dict[str, tuple[str, dict[str, Any], str]]:
    facts_mod = load_sibling("facts")
    out: dict[str, tuple[str, dict[str, Any], str]] = {}
    for tier in ("apps", "custom"):
        tdir = repo_root / "02_modules" / tier
        if not tdir.is_dir():
            continue
        for addon in sorted(p for p in tdir.iterdir() if p.is_dir() and (p / "__manifest__.py").is_file()):
            facts = facts_mod.extract_facts(addon, target_unit=addon.name, repo_root=repo_root)
            out[addon.name] = (tier, facts, sha256_text(facts_mod.facts_to_json(facts)))
    return out


def _render_index_md(index_data: dict[str, Any]) -> str:
    lines = [
        "# Project Technical Index",
        "",
        f"- **Source Mode:** `{index_data['source_mode']}`",
        f"- **Modules:** {index_data['module_count']}",
        "",
        "| Module | Tier | Version | Depends | Models Owned | Models Extended |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for unit, meta in sorted(index_data["modules"].items()):
        deps = ", ".join(meta["depends"]) or "-"
        owned = ", ".join(meta["models_owned"]) or "-"
        ext = ", ".join(meta["models_extended"]) or "-"
        lines.append(f"| `{unit}` | `{meta['tier']}` | `{meta['version']}` | {deps} | {owned} | {ext} |")
    return "\n".join(lines) + "\n"


def aggregate_docs(repo_root: Path, *, source: str = "release", write: bool = True) -> tuple[dict[str, Any], str]:
    """Aggregate project-wide index.json and INDEX.md deterministically."""
    if source not in {"release", "working"}:
        raise ValueError(f"Unsupported aggregate source: {source!r}")
    collected = _collect_release_facts(repo_root) if source == "release" else _collect_working_facts(repo_root)
    modules: dict[str, Any] = {}
    for unit in sorted(collected):
        tier, facts, fsha = collected[unit]
        owned, extended = _classify_models(facts)
        modules[unit] = {
            "tier": tier,
            "version": str(facts["manifest"]["version"]),
            "facts_sha256": fsha,
            "depends": list(facts["manifest"]["depends"]),
            "models_owned": owned,
            "models_extended": extended,
        }
    index_data = {
        "schema_version": 1,
        "source_mode": source,
        "module_count": len(modules),
        "modules": modules,
    }
    md_text = _render_index_md(index_data)
    if write:
        out_dir = repo_root / "docs" / "06_project" / "modules"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "index.json").write_text(canonical_json(index_data), encoding="utf-8", newline="\n")
        (out_dir / "INDEX.md").write_text(md_text, encoding="utf-8", newline="\n")
    return index_data, md_text
