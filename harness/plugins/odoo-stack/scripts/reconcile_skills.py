"""3-Source Self-Reconciled Odoo Skill Pipeline (AADR-10:AC-17 / SKILL-GOV-005)."""

from __future__ import annotations

import argparse
import dataclasses
import gzip
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

from harness.core.skill_governance import validate_skill_dir
from harness.standards import detect_project_odoo_version
from harness.standards.detector import _detect_from_release_py

_PLACEHOLDER_PREFIXES = ("my.", "my_", "example.", "example_", "demo.", "demo_", "custom.", "custom_", "test.", "test_", "x_")
_ODOO_ENV_RE = re.compile(r"\$ODOO_[A-Z0-9_]+")
_MODEL_REF_RE = re.compile(r"""(?:env\[|\_inherit\s*=\s*|model=)["']([a-z][a-z0-9_.]+)["']""")
_ADDON_REF_RE = re.compile(r"""\bodoo\.addons\.([a-z0-9_]+)\b""")
_SUBPKG_RE = re.compile(r"""\b(?:from|import)\s+odoo\.([a-z0-9_]+)\b""")
_CORE_SUBPKGS = frozenset(
    {"addons", "api", "cli", "conf", "exceptions", "fields", "http", "models", "modules", "osv", "release", "service", "sql_db", "tests", "tools", "_monkeypatches"}
)


@dataclasses.dataclass(frozen=True)
class _GroundingSources:
    series: str
    profile: dict[str, Any]
    known_models: frozenset[str]
    known_addons: frozenset[str]
    odoo_subpkgs: frozenset[str]
    identities: dict[str, str]


def _load_sources(repo_root: Path, series: str | None, *, require_all: bool = False) -> _GroundingSources:
    root = repo_root.resolve()
    active = series or detect_project_odoo_version(root).version
    prof_path = root / "harness" / "standards" / "versions" / active / "profile.yaml"
    if require_all and not prof_path.is_file():
        raise FileNotFoundError(f"Required Odoo profile is missing: {prof_path}")
    profile_bytes = prof_path.read_bytes() if prof_path.is_file() else b""
    profile = yaml.safe_load(profile_bytes.decode("utf-8")) if profile_bytes else {}
    models: set[str] = set()
    addons: set[str] = set()
    idx_path = root / "harness" / "data" / f"odoo_{active}_core_index.json.gz"
    if require_all and not idx_path.is_file():
        raise FileNotFoundError(f"Required Odoo core index is missing: {idx_path}")
    index_bytes = idx_path.read_bytes() if idx_path.is_file() else b""
    if index_bytes:
        data = json.loads(gzip.decompress(index_bytes))
        if isinstance(data, dict):
            addons.update(data.keys())
            for entry in data.values():
                if isinstance(entry, dict):
                    models.update(str(m) for m in entry.get("models", []))
    subpkgs = set(_CORE_SUBPKGS)
    odoo_dir = root / "01_base" / "community" / "odoo"
    if require_all and not (odoo_dir / "release.py").is_file():
        raise FileNotFoundError(f"Required Odoo source checkout is missing: {odoo_dir}")
    if require_all:
        checkout_series, _ = _detect_from_release_py(odoo_dir.parent)
        if checkout_series != active or str((profile or {}).get("odoo_version")) != active:
            raise ValueError(f"Odoo source or profile version does not match requested series {active}")
    if odoo_dir.is_dir():
        for item in odoo_dir.iterdir():
            if item.is_dir() or item.suffix == ".py":
                subpkgs.add(item.stem)
    for base_addons in (root / "01_base" / "community" / "addons", odoo_dir / "addons", root / "01_base" / "enterprise"):
        if base_addons.is_dir():
            addons.update(d.name for d in base_addons.iterdir() if d.is_dir())
    if require_all and (not models or not addons):
        raise ValueError(f"Odoo sources contain no model or addon inventory for {active}")
    base_identity = "missing"
    if (odoo_dir / "release.py").is_file():
        import subprocess

        checkout = odoo_dir.parent
        if not (checkout / ".git").exists():
            if require_all:
                raise ValueError(f"Odoo source does not have its own Git checkout: {checkout}")
            rel_sha = hashlib.sha256((odoo_dir / "release.py").read_bytes()).hexdigest()[:16]
            base_identity = f"tree:{rel_sha}"
        else:
            proc = subprocess.run(["git", "-C", str(checkout), "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
            if proc.returncode == 0:
                base_identity = proc.stdout.strip()
            elif require_all:
                raise ValueError(f"Odoo source checkout has no readable Git revision: {odoo_dir}")
    identities = {
        "series": active,
        "profile_sha256": hashlib.sha256(profile_bytes).hexdigest() if profile_bytes else "missing",
        "core_index_sha256": hashlib.sha256(index_bytes).hexdigest() if index_bytes else "missing",
        "odoo_source_revision": base_identity,
    }
    return _GroundingSources(active, profile or {}, frozenset(models), frozenset(addons), frozenset(subpkgs), identities)


def _iter_fences(text: str) -> list[tuple[str, int, str]]:
    blocks: list[tuple[str, int, str]] = []
    lang, start, buf = "", 0, []
    in_fence = False
    for idx, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("```"):
            if not in_fence:
                in_fence, lang, start, buf = True, stripped[3:].strip().lower(), idx, []
            else:
                blocks.append((lang, start, "\n".join(buf)))
                in_fence = False
        elif in_fence:
            buf.append(line)
    return blocks


def _deprecated_checks(lang: str, body: str, prof: dict[str, Any]) -> list[str]:
    hits: list[str] = []
    if lang in {"python", "py"}:
        py_prof = prof.get("python", {}) if isinstance(prof.get("python"), dict) else {}
        checks = [
            ("forbid_name_get", r"\.name_get\(", "Deprecated .name_get() forbidden by profile.yaml"),
            ("forbid_read_group", r"\.read_group\(", "Deprecated .read_group() forbidden by profile.yaml"),
            ("forbid_sql_constraints", r"_sql_constraints\b", "Deprecated _sql_constraints forbidden by profile.yaml"),
            ("forbid_self_cr", r"\bself\._cr\b", "Deprecated self._cr forbidden by profile.yaml"),
            ("forbid_odoo_osv", r"\bodoo\.osv\b", "Deprecated odoo.osv forbidden by profile.yaml"),
            ("forbid_route_type_json", r"""type\s*=\s*["']json["']""", "Deprecated type='json' forbidden by profile.yaml"),
            ("forbid_check_access_rights", r"\.check_access_rights\(", "Deprecated check_access_rights forbidden by profile.yaml"),
        ]
        hits.extend(msg for key, pat, msg in checks if py_prof.get(key) and re.search(pat, body))
    elif lang == "xml":
        xml_prof = prof.get("xml", {}) if isinstance(prof.get("xml"), dict) else {}
        checks = [
            ("forbid_tree_tag", r"<\s*/?\s*tree\b", "Deprecated <tree> tag forbidden by profile.yaml"),
            ("forbid_openerp_tag", r"<\s*/?\s*openerp\b", "Deprecated <openerp> tag forbidden by profile.yaml"),
            ("forbid_attrs_states", r"\b(?:attrs|states)\s*=", "Deprecated attrs=/states= forbidden by profile.yaml"),
            ("forbid_t_raw", r"\bt-raw\s*=", "Deprecated t-raw= forbidden by profile.yaml"),
            ("forbid_t_esc", r"\bt-esc\s*=", "Deprecated t-esc= forbidden by profile.yaml"),
        ]
        hits.extend(msg for key, pat, msg in checks if xml_prof.get(key) and re.search(pat, body))
    elif lang in {"js", "javascript"}:
        fe = prof.get("frontend", {}) if isinstance(prof.get("frontend"), dict) else {}
        if fe.get("forbid_use_service_rpc") and re.search(r"""useService\(\s*["']rpc["']\s*\)""", body):
            hits.append("Deprecated useService('rpc') forbidden by profile.yaml")
        if fe.get("forbid_odoo_define") and re.search(r"\bodoo\.define\(", body):
            hits.append("Deprecated odoo.define() forbidden by profile.yaml")
        if str(prof.get("owl_version", "")).startswith("2.") and re.search(r"\b(?:signal|plugin)\(", body):
            hits.append("Unsupported OWL 3 signal()/plugin() API in 2.x profile")
    return hits


def _grounding_checks(lang: str, body: str, src: _GroundingSources) -> list[str]:
    hits: list[str] = []
    if lang in {"python", "py"}:
        for pkg in _SUBPKG_RE.findall(body):
            if pkg not in src.odoo_subpkgs:
                hits.append(f"Hallucinated odoo.{pkg} subpackage not found in 01_base/community/odoo")
        for addon in _ADDON_REF_RE.findall(body):
            if not addon.startswith(_PLACEHOLDER_PREFIXES) and src.known_addons and addon not in src.known_addons:
                hits.append(f"Hallucinated odoo.addons.{addon} not in core_index or 01_base")
    if lang in {"python", "py", "xml"}:
        for model in _MODEL_REF_RE.findall(body):
            if not model.startswith(_PLACEHOLDER_PREFIXES) and src.known_models and model not in src.known_models:
                hits.append(f"Unknown Odoo model {model!r} not in core_index or 01_base")
    return hits


def _scan_markdown(md_file: Path, rel_root: Path, src: _GroundingSources) -> list[dict[str, str]]:
    rel = md_file.relative_to(rel_root).as_posix()
    text = md_file.read_text(encoding="utf-8", errors="replace")
    found: list[dict[str, str]] = []
    for env_hit in sorted(set(_ODOO_ENV_RE.findall(text))):
        found.append({"rule_id": "SKILL-GOV-005", "path": rel, "message": f"Unported env var {env_hit}"})
    for lang, start_line, body in _iter_fences(text):
        for msg in _deprecated_checks(lang, body, src.profile) + _grounding_checks(lang, body, src):
            found.append({"rule_id": "SKILL-GOV-005", "path": f"{rel}#L{start_line}", "message": msg})
    return found


def reconcile_skills(
    repo_root: Path, *, skills_dir: Path | None = None, series: str | None = None, require_sources: bool = False,
) -> dict[str, Any]:
    """Reconcile odoo-stack skills directly against core_index, profile.yaml, and 01_base/."""
    root = repo_root.resolve()
    target_skills = (skills_dir or (root / "harness" / "plugins" / "odoo-stack" / "skills")).resolve()
    try:
        src = _load_sources(root, series, require_all=require_sources)
    except (OSError, ValueError, gzip.BadGzipFile, json.JSONDecodeError) as exc:
        payload = {
            "series": series or "unknown", "checked_files": 0,
            "issues": [{"rule_id": "SKILL-GOV-005", "path": "harness/data", "message": str(exc)}],
            "status": "FAIL", "source_identities": {},
        }
        payload["report_sha256"] = "sha256:" + hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
        return payload
    issues: list[dict[str, str]] = []
    checked = 0
    for sdir in sorted(d for d in target_skills.iterdir() if d.is_dir()) if target_skills.is_dir() else []:
        for raw in validate_skill_dir(sdir, expected_layer="odoo-stack"):
            raw_path = Path(raw["path"])
            try:
                norm_path = raw_path.resolve().relative_to(target_skills).as_posix()
            except ValueError:
                norm_path = raw["path"]
            issues.append({"rule_id": raw["rule_id"], "path": norm_path, "message": raw["message"]})
        for md in sorted(sdir.rglob("*.md")):
            checked += 1
            issues.extend(_scan_markdown(md, target_skills, src))
    ordered = sorted(issues, key=lambda x: (x["path"], x["rule_id"], x["message"]))
    core_payload = {
        "series": src.series, "checked_files": checked, "issues": ordered,
        "status": "FAIL" if ordered else "PASS", "source_identities": src.identities,
    }
    digest = "sha256:" + hashlib.sha256(json.dumps(core_payload, sort_keys=True).encode("utf-8")).hexdigest()
    return {**core_payload, "report_sha256": digest}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reconcile odoo-stack skills against 3 sources.")
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument("--skills-dir", type=Path, default=None)
    parser.add_argument("--series", default=None)
    parser.add_argument("--require-sources", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = reconcile_skills(args.repo_root, skills_dir=args.skills_dir, series=args.series, require_sources=args.require_sources)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
