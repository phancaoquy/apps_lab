"""Deterministic validator for Project State & Memory files."""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from harness.checks.memory_lock import check_memory_integrity
from harness.checks.odoo19_structural import Violation, discover_addon_dirs
from harness.config import get_specs_dir
from harness.state import (
    ADR_FILE_RE,
    ADR_STATUSES,
    FEATURE_STATUSES,
    MODULE_NAME_RE,
    TASK_ID_RE,
    TASK_STATUSES,
    TIMELINE_EVENTS,
    VALID_TIERS,
    adr_dir,
    canonical_sha256,
    compute_timeline_entry_hash,
    extract_spec_ac_ids,
    features_path,
    tasks_path,
    timeline_path,
)


def _rel_posix(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def check_project_state(repo_root: Path | None = None) -> list[Violation]:
    """Validate docs/06_project state files and docs/03_adr/ ADRs."""
    root = (repo_root or Path.cwd()).resolve()
    violations: list[Violation] = []

    feat_violations, registered_modules = _check_features(root)
    violations.extend(feat_violations)
    violations.extend(_check_tasks(root, registered_modules))
    violations.extend(_check_timeline(root))
    violations.extend(_check_adrs(root))
    violations.extend(check_memory_integrity(root))
    violations.extend(_check_plugin_release_state(root))
    return violations


def _check_plugin_release_state(root: Path) -> list[Violation]:
    if not (root / "harness" / "config.yaml").is_file() or not (root / "harness" / "plugins").is_dir():
        return []
    from harness.core.plugin_loader import load_enabled_plugins, ordered_handlers

    plugins = load_enabled_plugins(root)
    pmap = {p.plugin_id: p for p in plugins}
    out: list[Violation] = []
    for handler in ordered_handlers(plugins, "ReleaseValidate"):
        rel_py, fn_name = handler.entrypoint.split(":", 1)
        target = (pmap[handler.plugin_id].plugin_dir / rel_py).resolve()
        spec = importlib.util.spec_from_file_location(f"_state_rel_{handler.plugin_id}_{target.stem}", str(target))
        if spec is None or spec.loader is None:
            continue
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        errs = getattr(mod, fn_name)({"repo_root": root}) or []
        out.extend(Violation("DOCS-008", "ERROR", "docs/06_project/module_releases.jsonl", 1, str(e)) for e in errs)
    return out


def _check_features(root: Path) -> tuple[list[Violation], set[str]]:
    violations: list[Violation] = []
    registered: set[str] = set()
    f_path = features_path(root)
    f_rel = _rel_posix(f_path, root)

    if not f_path.is_file():
        violations.append(
            Violation(
                rule_id="STATE-FEAT-001",
                severity="ERROR",
                path=f_rel,
                line=1,
                message=f"Missing {f_rel}.",
            )
        )
        return violations, registered

    try:
        data = json.loads(f_path.read_text(encoding="utf-8"))
    except Exception as exc:
        violations.append(
            Violation(
                rule_id="STATE-FEAT-001",
                severity="ERROR",
                path=f_rel,
                line=1,
                message=f"Invalid JSON in {f_rel}: {exc}",
            )
        )
        return violations, registered

    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("features"), list):
        violations.append(
            Violation(
                rule_id="STATE-FEAT-001",
                severity="ERROR",
                path=f_rel,
                line=1,
                message=f"{f_rel} must have schema_version=1 and a 'features' list.",
            )
        )
        return violations, registered

    by_module: dict[str, dict[str, Any]] = {}
    for idx, feat in enumerate(data["features"], start=1):
        if not isinstance(feat, dict):
            violations.append(
                Violation("STATE-FEAT-001", "ERROR", f_rel, 1, f"Feature entry #{idx} must be an object.")
            )
            continue
        mod = feat.get("module")
        tier = feat.get("tier")
        status = feat.get("status")
        if not isinstance(mod, str) or not MODULE_NAME_RE.match(mod):
            violations.append(
                Violation("STATE-FEAT-001", "ERROR", f_rel, 1, f"Feature #{idx} has invalid module name {mod!r}.")
            )
            continue
        if mod in by_module:
            violations.append(
                Violation("STATE-FEAT-001", "ERROR", f_rel, 1, f"Duplicate module {mod!r} in features.json.")
            )
            continue
        by_module[mod] = feat
        registered.add(mod)

        if tier not in VALID_TIERS:
            violations.append(
                Violation("STATE-FEAT-001", "ERROR", f_rel, 1, f"Feature {mod!r} has invalid tier {tier!r}.")
            )
        if status not in FEATURE_STATUSES:
            violations.append(
                Violation("STATE-FEAT-001", "ERROR", f_rel, 1, f"Feature {mod!r} has invalid status {status!r}.")
            )
        if not isinstance(feat.get("stage1_passed"), bool) or not isinstance(feat.get("stage2_passed"), bool):
            violations.append(
                Violation(
                    "STATE-FEAT-001",
                    "ERROR",
                    f_rel,
                    1,
                    f"Feature {mod!r} must have boolean stage1_passed and stage2_passed.",
                )
            )
            continue

        # Anti-forgery invariants (STATE-FEAT-004)
        if status in {"stage1_passed", "stage2_passed", "deployed"}:
            if not feat["stage1_passed"] or not feat.get("last_verified_utc"):
                violations.append(
                    Violation(
                        "STATE-FEAT-004",
                        "ERROR",
                        f_rel,
                        1,
                        f"Feature {mod!r} claims status={status!r} without stage1_passed=true and last_verified_utc.",
                    )
                )
        if status in {"stage2_passed", "deployed"} and not feat["stage2_passed"]:
            violations.append(
                Violation(
                    "STATE-FEAT-004",
                    "ERROR",
                    f_rel,
                    1,
                    f"Feature {mod!r} claims status={status!r} without stage2_passed=true.",
                )
            )
        if status != "planned" and tier in VALID_TIERS:
            manifest = root / "02_modules" / tier / mod / "__manifest__.py"
            if not manifest.is_file():
                violations.append(
                    Violation(
                        "STATE-FEAT-004",
                        "ERROR",
                        f_rel,
                        1,
                        f"Feature {mod!r} has status={status!r} but {_rel_posix(manifest, root)} does not exist.",
                    )
                )

        # Spec & AC traceability (STATE-FEAT-005)
        spec_rel = feat.get("spec")
        if spec_rel is not None:
            if not isinstance(spec_rel, str) or not (root / spec_rel).is_file():
                violations.append(
                    Violation(
                        "STATE-FEAT-005",
                        "ERROR",
                        f_rel,
                        1,
                        f"Feature {mod!r} references missing spec file {spec_rel!r}.",
                    )
                )
        spec_candidate = get_specs_dir(root) / f"{mod}.md"
        if spec_candidate.is_file():
            expected_acs = extract_spec_ac_ids(spec_candidate)
            recorded_acs = feat.get("ac_ids") if isinstance(feat.get("ac_ids"), list) else []
            missing_acs = [ac for ac in expected_acs if ac not in recorded_acs]
            if missing_acs:
                violations.append(
                    Violation(
                        "STATE-FEAT-005",
                        "ERROR",
                        f_rel,
                        1,
                        f"Feature {mod!r} is missing spec AC IDs in features.json: {', '.join(missing_acs)}.",
                    )
                )

    # Every addon on disk must be registered (STATE-FEAT-002)
    for addon_dir in discover_addon_dirs([], repo_root=root):
        mod = addon_dir.name
        actual_tier = addon_dir.parent.name
        if mod not in by_module:
            violations.append(
                Violation(
                    "STATE-FEAT-002",
                    "ERROR",
                    _rel_posix(addon_dir, root),
                    1,
                    f"Addon {mod!r} exists under 02_modules/{actual_tier}/ but is missing from {f_rel}.",
                )
            )
        elif by_module[mod].get("tier") != actual_tier:
            violations.append(
                Violation(
                    "STATE-FEAT-002",
                    "ERROR",
                    f_rel,
                    1,
                    f"Feature {mod!r} tier mismatch: features.json={by_module[mod].get('tier')!r}, disk={actual_tier!r}.",
                )
            )

    # Every <specs_dir>/<module>.md must be registered (STATE-FEAT-003)
    specs_dir = get_specs_dir(root)
    specs_rel = _rel_posix(specs_dir, root)
    if specs_dir.is_dir():
        for spec_file in sorted(specs_dir.glob("*.md")):
            if spec_file.name == "README.md":
                continue
            mod = spec_file.stem
            if mod not in by_module:
                violations.append(
                    Violation(
                        "STATE-FEAT-003",
                        "ERROR",
                        _rel_posix(spec_file, root),
                        1,
                        f"Spec {spec_file.name!r} exists in {specs_rel}/ but {mod!r} is missing from {f_rel}.",
                    )
                )

    return violations, registered


def _check_tasks(root: Path, registered_modules: set[str]) -> list[Violation]:
    violations: list[Violation] = []
    t_path = tasks_path(root)
    t_rel = _rel_posix(t_path, root)

    if not t_path.is_file():
        violations.append(
            Violation("STATE-TASK-001", "ERROR", t_rel, 1, f"Missing {t_rel}.")
        )
        return violations

    try:
        data = json.loads(t_path.read_text(encoding="utf-8"))
    except Exception as exc:
        violations.append(
            Violation("STATE-TASK-001", "ERROR", t_rel, 1, f"Invalid JSON in {t_rel}: {exc}")
        )
        return violations

    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("tasks"), list):
        violations.append(
            Violation(
                "STATE-TASK-001",
                "ERROR",
                t_rel,
                1,
                f"{t_rel} must have schema_version=1 and a 'tasks' list.",
            )
        )
        return violations

    by_id: dict[str, dict[str, Any]] = {}
    for idx, task in enumerate(data["tasks"], start=1):
        if not isinstance(task, dict):
            violations.append(
                Violation("STATE-TASK-001", "ERROR", t_rel, 1, f"Task #{idx} must be an object.")
            )
            continue
        t_id = task.get("id")
        if not isinstance(t_id, str) or not TASK_ID_RE.match(t_id):
            violations.append(
                Violation("STATE-TASK-001", "ERROR", t_rel, 1, f"Task #{idx} has invalid id {t_id!r}.")
            )
            continue
        if t_id in by_id:
            violations.append(
                Violation("STATE-TASK-001", "ERROR", t_rel, 1, f"Duplicate task id {t_id!r}.")
            )
            continue
        by_id[t_id] = task

        status = task.get("status")
        if status not in TASK_STATUSES:
            violations.append(
                Violation("STATE-TASK-001", "ERROR", t_rel, 1, f"Task {t_id} has invalid status {status!r}.")
            )
        title = task.get("title")
        if not isinstance(title, str) or not title.strip():
            violations.append(
                Violation("STATE-TASK-001", "ERROR", t_rel, 1, f"Task {t_id} must have a non-empty title.")
            )
        mod = task.get("module")
        if mod is not None and mod not in registered_modules:
            violations.append(
                Violation(
                    "STATE-TASK-004",
                    "ERROR",
                    t_rel,
                    1,
                    f"Task {t_id} references unregistered module {mod!r}.",
                )
            )

    # Validate blocker references & dependency states (STATE-TASK-002 / STATE-TASK-003)
    graph: dict[str, list[str]] = {}
    for t_id, task in by_id.items():
        blockers = task.get("blocked_by")
        if blockers is None:
            blockers = []
        if not isinstance(blockers, list):
            violations.append(
                Violation("STATE-TASK-002", "ERROR", t_rel, 1, f"Task {t_id} 'blocked_by' must be a list.")
            )
            continue
        graph[t_id] = []
        for b_id in blockers:
            if b_id not in by_id:
                violations.append(
                    Violation(
                        "STATE-TASK-002",
                        "ERROR",
                        t_rel,
                        1,
                        f"Task {t_id} references unknown blocker {b_id!r}.",
                    )
                )
                continue
            graph[t_id].append(b_id)
            if task.get("status") in {"in_progress", "done"} and by_id[b_id].get("status") != "done":
                violations.append(
                    Violation(
                        "STATE-TASK-003",
                        "ERROR",
                        t_rel,
                        1,
                        f"Task {t_id} is {task.get('status')!r} while blocker {b_id} is not 'done'.",
                    )
                )

    # 3-color cycle detection (STATE-TASK-002)
    color: dict[str, int] = {}

    def _has_cycle(node: str) -> bool:
        color[node] = 1
        for dep in graph.get(node, []):
            state = color.get(dep, 0)
            if state == 1:
                return True
            if state == 0 and _has_cycle(dep):
                return True
        color[node] = 2
        return False

    for t_id in by_id:
        if color.get(t_id, 0) == 0 and _has_cycle(t_id):
            violations.append(
                Violation(
                    "STATE-TASK-002",
                    "ERROR",
                    t_rel,
                    1,
                    f"Cyclic dependency detected involving task {t_id}.",
                )
            )
            break

    return violations


def _check_timeline(root: Path) -> list[Violation]:
    violations: list[Violation] = []
    tl_path = timeline_path(root)
    tl_rel = _rel_posix(tl_path, root)

    if not tl_path.is_file():
        violations.append(
            Violation("STATE-TIME-001", "ERROR", tl_rel, 1, f"Missing {tl_rel}.")
        )
        return violations

    prev_ts: datetime | None = None
    seen_hashed = False
    prev_entry: dict[str, Any] | None = None
    for lineno, raw in enumerate(tl_path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except Exception as exc:
            violations.append(
                Violation("STATE-TIME-001", "ERROR", tl_rel, lineno, f"Invalid JSONL entry: {exc}")
            )
            continue
        if not isinstance(entry, dict):
            violations.append(
                Violation("STATE-TIME-001", "ERROR", tl_rel, lineno, "Timeline line must be a JSON object.")
            )
            continue

        ts_raw = entry.get("timestamp_utc")
        if not isinstance(ts_raw, str):
            violations.append(
                Violation("STATE-TIME-001", "ERROR", tl_rel, lineno, "Missing string 'timestamp_utc'.")
            )
            continue
        try:
            parsed_ts = datetime.fromisoformat(ts_raw)
            if parsed_ts.tzinfo is None:
                raise ValueError("timestamp_utc must include timezone")
        except Exception as exc:
            violations.append(
                Violation("STATE-TIME-001", "ERROR", tl_rel, lineno, f"Invalid timestamp_utc {ts_raw!r}: {exc}")
            )
            continue

        if prev_ts is not None and parsed_ts < prev_ts:
            violations.append(
                Violation(
                    "STATE-TIME-001",
                    "ERROR",
                    tl_rel,
                    lineno,
                    f"Timeline timestamp {ts_raw} is earlier than previous line ({prev_ts.isoformat()}).",
                )
            )
        prev_ts = parsed_ts

        if entry.get("event") not in TIMELINE_EVENTS:
            violations.append(
                Violation(
                    "STATE-TIME-001",
                    "ERROR",
                    tl_rel,
                    lineno,
                    f"Invalid timeline event {entry.get('event')!r}.",
                )
            )
        summary = entry.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            violations.append(
                Violation("STATE-TIME-001", "ERROR", tl_rel, lineno, "Timeline 'summary' must be non-empty.")
            )

        has_hash = "entry_hash" in entry or "prev_hash" in entry
        if has_hash:
            seen_hashed = True
            if prev_entry is None:
                expected_prev = "GENESIS"
            elif isinstance(prev_entry.get("entry_hash"), str):
                expected_prev = prev_entry["entry_hash"]
            else:
                expected_prev = canonical_sha256(prev_entry)
            if entry.get("prev_hash") != expected_prev:
                violations.append(
                    Violation(
                        "MEM-CHAIN-001",
                        "ERROR",
                        tl_rel,
                        lineno,
                        "Timeline prev_hash mismatch (history tamper or broken chain).",
                    )
                )
            expected_hash = compute_timeline_entry_hash(entry, str(entry.get("prev_hash", "")))
            if entry.get("entry_hash") != expected_hash:
                violations.append(
                    Violation(
                        "MEM-CHAIN-001",
                        "ERROR",
                        tl_rel,
                        lineno,
                        "Timeline entry_hash mismatch (history tamper detected).",
                    )
                )
        elif seen_hashed:
            violations.append(
                Violation(
                    "MEM-CHAIN-001",
                    "ERROR",
                    tl_rel,
                    lineno,
                    "Unhashed timeline entry appended after hash chain started.",
                )
            )
        prev_entry = entry

    return violations


def _check_adrs(root: Path) -> list[Violation]:
    violations: list[Violation] = []
    folder = adr_dir(root)
    if not folder.is_dir():
        return violations

    seen_nums: set[str] = set()
    for path in sorted(folder.glob("*.md")):
        if path.name == "README.md":
            continue
        rel = _rel_posix(path, root)
        m = ADR_FILE_RE.match(path.name)
        if not m:
            violations.append(
                Violation(
                    "STATE-ADR-001",
                    "ERROR",
                    rel,
                    1,
                    "ADR filename must match ADR-XXXX-<slug>.md.",
                )
            )
            continue
        num = m.group(1)
        if num in seen_nums:
            violations.append(
                Violation("STATE-ADR-001", "ERROR", rel, 1, f"Duplicate ADR number {num}.")
            )
        seen_nums.add(num)

        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        if not any(line.startswith(f"# ADR-{num}:") for line in lines):
            violations.append(
                Violation("STATE-ADR-001", "ERROR", rel, 1, f"ADR must begin with '# ADR-{num}: <Title>'.")
            )
        headings = {line.strip() for line in lines}
        for req in ("## Status", "## Context", "## Decision", "## Consequences"):
            if req not in headings:
                violations.append(
                    Violation("STATE-ADR-001", "ERROR", rel, 1, f"ADR missing required section {req!r}.")
                )

        # Check status value immediately following ## Status
        status_ok = False
        for i, line in enumerate(lines):
            if line.strip() == "## Status":
                for following in lines[i + 1 : i + 5]:
                    if following.strip():
                        status_ok = any(st in following for st in ADR_STATUSES)
                        break
                break
        if not status_ok:
            violations.append(
                Violation(
                    "STATE-ADR-001",
                    "ERROR",
                    rel,
                    1,
                    f"ADR '## Status' must specify one of {ADR_STATUSES}.",
                )
            )

    return violations


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for standalone deterministic state validation."""
    _ = argv if argv is not None else sys.argv[1:]
    violations = check_project_state(Path.cwd())
    for item in violations:
        print(item.format_line())
    return 1 if any(v.severity == "ERROR" for v in violations) else 0


if __name__ == "__main__":
    raise SystemExit(main())
