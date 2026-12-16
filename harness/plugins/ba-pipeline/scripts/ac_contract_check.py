"""Stack-agnostic AC contract, BA-POST-001, BA-SCOPE-001, and Kahn DAG checker (AADR-01)."""

from __future__ import annotations

import json
import os
import re
from collections import deque
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from harness.core.plugin_loader import load_enabled_plugins


def _v(rule_id: str, path: str, message: str) -> dict[str, Any]:
    return {"rule_id": rule_id, "severity": "ERROR", "path": path, "line": 1, "message": message}


def _match_glob(rel_posix: str, pattern: str) -> bool:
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
        else:
            tokens.append(re.escape(norm_pat[idx]))
            idx += 1
    tokens.append("$")
    flags = re.IGNORECASE if os.name == "nt" else 0
    return bool(re.compile("".join(tokens), flags).match(rel_posix.replace("\\", "/").lstrip("/")))


def _norm_rel(raw: str, repo_root: Path) -> str | None:
    if not isinstance(raw, str) or not raw.strip() or "\\" in raw:
        return None
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw) or ".." in raw.split("/"):
        return None
    cand = (repo_root / raw).resolve(strict=False)
    try:
        rel = cand.relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return None
    return rel


def _forbidden_globs(repo_root: Path) -> list[str]:
    cfg = yaml.safe_load((repo_root / "harness" / "config.yaml").read_text(encoding="utf-8")) or {}
    globs = [str(x) for x in (cfg.get("hitl") or {}).get("agent_forbidden_writes", [])]
    for plugin in load_enabled_plugins(repo_root):
        globs.extend(str(x) for x in plugin.manifest.get("forbidden_writes", []))
    return globs


def _check_post_bpmn(contract: dict[str, Any], repo_root: Path, c_rel: str) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    raw_inputs = contract.get("raw_inputs") or []
    if contract.get("lifecycle_mode") == "new" and not raw_inputs:
        errors.append(_v("BA-POST-001", c_rel, "lifecycle_mode='new' requires non-empty raw_inputs."))
    for item in raw_inputs:
        rel = _norm_rel(str(item), repo_root)
        if not rel or not rel.startswith("docs/00_raw_inputs/"):
            errors.append(_v("BA-POST-001", c_rel, f"raw_inputs path must reside inside docs/00_raw_inputs/: {item!r}"))
    return errors


def _check_write_scope(
    contract: dict[str, Any],
    repo_root: Path,
    c_rel: str,
    forbidden: list[str],
) -> tuple[str | None, list[str], list[dict[str, Any]]]:
    errors: list[dict[str, Any]] = []
    unit = str(contract["target_unit"])
    ws = contract["write_scope"]
    unit_path = _norm_rel(str(ws.get("target_unit_path") or ""), repo_root)
    if not unit_path or (unit_path != unit and not unit_path.endswith(f"/{unit}")):
        errors.append(_v("BA-SCOPE-001", c_rel, f"target_unit_path must bind leaf ending in /{unit}: {ws.get('target_unit_path')!r}"))
        return None, [], errors
    allowed: list[str] = []
    for raw_pat in ws.get("allowed_paths") or []:
        pat = str(raw_pat).replace("\\", "/")
        if pat.startswith("/") or ".." in pat.split("/") or (pat != unit_path and not pat.startswith(f"{unit_path}/")):
            errors.append(_v("BA-SCOPE-001", c_rel, f"allowed_paths escapes {unit_path!r}: {raw_pat!r}"))
            continue
        if any(_match_glob(pat, fg) or fg in pat for fg in ("**/tests/golden/**", "**/tests/ac/**")):
            errors.append(_v("BA-SCOPE-001", c_rel, f"allowed_paths cannot target protected subtree: {raw_pat!r}"))
            continue
        if any(_match_glob(pat, fg) for fg in forbidden):
            errors.append(_v("BA-SCOPE-001", c_rel, f"allowed_paths overlaps forbidden write glob: {raw_pat!r}"))
            continue
        allowed.append(pat)
    return unit_path, allowed, errors


def _check_single_ac(
    ac: dict[str, Any],
    unit_ctx: tuple[Path, str, list[str]],
    c_rel: str,
) -> list[dict[str, Any]]:
    repo_root, unit_path, allowed = unit_ctx
    errors: list[dict[str, Any]] = []
    acid = str(ac.get("ac_id"))
    if fpath := ac.get("fixture_path"):
        rel_f = _norm_rel(str(fpath), repo_root)
        if not rel_f or not rel_f.startswith(f"{unit_path}/tests/golden/"):
            errors.append(_v("BA-SCOPE-001", c_rel, f"{acid} fixture_path must stay inside {unit_path}/tests/golden/: {fpath!r}"))
    if ep := ac.get("callable_entrypoint"):
        rel_ep = _norm_rel(str(ep).split(":", 1)[0], repo_root)
        if not rel_ep or not rel_ep.startswith(f"{unit_path}/") or rel_ep.startswith(f"{unit_path}/tests/"):
            errors.append(_v("BA-SCOPE-001", c_rel, f"{acid} callable_entrypoint invalid: {ep!r}"))
    if tn := ac.get("test_node"):
        tn_file = str(tn).split("::", 1)[0]
        if tn_file.startswith(f"{unit_path}/"):
            return [*errors, _v("BA-SCOPE-001", c_rel, f"{acid} test_node must be unit-relative: {tn!r}")]
        rel_tn = _norm_rel(f"{unit_path}/{tn_file}", repo_root)
        if not rel_tn or not rel_tn.startswith(f"{unit_path}/"):
            errors.append(_v("BA-SCOPE-001", c_rel, f"{acid} test_node escapes unit: {tn!r}"))
        elif _match_glob(rel_tn, "**/tests/ac/**") or _match_glob(rel_tn, "**/tests/golden/**"):
            errors.append(_v("BA-SCOPE-001", c_rel, f"{acid} test_node targets protected test dir: {tn!r}"))
        elif allowed and not any(_match_glob(rel_tn, pat) for pat in allowed):
            errors.append(_v("BA-SCOPE-001", c_rel, f"{acid} test_node uncovered by allowed_paths: {tn!r}"))
    return errors


def _check_ac_items_scope(
    contract: dict[str, Any],
    unit_ctx: tuple[Path, str, list[str]],
    c_rel: str,
) -> list[dict[str, Any]]:
    return [err for ac in (contract.get("acceptance_criteria") or []) for err in _check_single_ac(ac, unit_ctx, c_rel)]


def _check_dag(acs: list[dict[str, Any]], c_rel: str) -> list[dict[str, Any]]:
    ids = [str(ac.get("ac_id")) for ac in acs]
    if len(ids) != len(set(ids)):
        return [_v("BA-AC-DAG-001", c_rel, "Duplicate ac_id entries in acceptance_criteria[].")]
    id_set = set(ids)
    indeg: dict[str, int] = {aid: 0 for aid in ids}
    adj: dict[str, list[str]] = {aid: [] for aid in ids}
    for ac in acs:
        aid = str(ac["ac_id"])
        deps = [str(d) for d in ac.get("depends_on") or []]
        if aid in deps:
            return [_v("BA-AC-DAG-001", c_rel, f"Self-dependency detected on {aid}.")]
        for dep in deps:
            if dep not in id_set:
                return [_v("BA-AC-DAG-001", c_rel, f"{aid} depends_on unknown {dep!r}.")]
            adj[dep].append(aid)
            indeg[aid] += 1
    q = deque([aid for aid, deg in indeg.items() if deg == 0])
    visited = 0
    while q:
        cur = q.popleft()
        visited += 1
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                q.append(nxt)
    if visited != len(ids):
        return [_v("BA-AC-DAG-001", c_rel, "Cycle detected in acceptance_criteria[].depends_on (Kahn DAG check failed).")]
    return []


def validate_ac_contract(
    contract_path: Path,
    repo_root: Path,
    active_task_id: str | None = None,
) -> list[dict[str, Any]]:
    """Validate ac_contract.json against Draft 2020-12 schema, BA-POST-001, BA-SCOPE-001, and BA-AC-DAG-001."""
    root = repo_root.resolve()
    c_rel = contract_path.resolve().relative_to(root).as_posix()
    try:
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [_v("BA-SCHEMA-001", c_rel, f"Invalid JSON in ac_contract.json: {exc}")]

    schema_path = root / "harness" / "core" / "schemas" / "ac_contract.v1.json"
    validator = Draft202012Validator(json.loads(schema_path.read_text(encoding="utf-8")))
    schema_errs = [_v("BA-SCHEMA-001", c_rel, err.message) for err in validator.iter_errors(contract)]
    if schema_errs:
        return schema_errs

    errors = _check_post_bpmn(contract, root, c_rel)
    if active_task_id and contract.get("task_id") != active_task_id:
        errors.append(_v("BA-LOCK-002", c_rel, f"ac_contract.task_id={contract.get('task_id')!r} != {active_task_id!r}"))

    unit_path, allowed, ws_errs = _check_write_scope(contract, root, c_rel, _forbidden_globs(root))
    errors.extend(ws_errs)
    if unit_path:
        errors.extend(_check_ac_items_scope(contract, (root, unit_path, allowed), c_rel))
    errors.extend(_check_dag(contract["acceptance_criteria"], c_rel))
    return errors
