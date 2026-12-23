"""Deterministic Project State & Memory Engine (features, tasks, timeline, ADRs)."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from harness.config import get_adr_dir, get_project_state_dir, get_specs_dir

FEATURE_STATUSES = ("planned", "in_progress", "stage1_passed", "stage2_passed", "deployed")
TASK_STATUSES = ("todo", "in_progress", "blocked", "done")
TIMELINE_EVENTS = (
    "scaffold",
    "verify_stage1",
    "verify_stage2",
    "task_started",
    "task_done",
    "adr_created",
    "decision",
    "milestone",
    "ratchet",
    "deploy",
    "approval",
)
ADR_STATUSES = ("Proposed", "Accepted", "Deprecated", "Superseded")
VALID_TIERS = ("apps", "custom")
MODULE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
TASK_ID_RE = re.compile(r"^T-(\d{3,})[a-z]?$")
ADR_FILE_RE = re.compile(r"^ADR-(\d{4})-[a-z0-9-]+\.md$")
AC_DEF_RE = re.compile(r"\b(AC-\d+)\b")


def features_path(repo_root: Path) -> Path:
    return get_project_state_dir(repo_root) / "features.json"


def tasks_path(repo_root: Path) -> Path:
    return get_project_state_dir(repo_root) / "tasks.json"


def timeline_path(repo_root: Path) -> Path:
    return get_project_state_dir(repo_root) / "timeline.jsonl"


def approvals_path(repo_root: Path) -> Path:
    return get_project_state_dir(repo_root) / "approvals.jsonl"


def adr_dir(repo_root: Path) -> Path:
    return get_adr_dir(repo_root)


def canonical_sha256(payload: Any) -> str:
    """Compute deterministic SHA-256 hex digest of a JSON-serializable object."""
    serialized = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest().lower()


def compute_timeline_entry_hash(entry: dict[str, Any], prev_hash: str) -> str:
    """Compute chained hash for a timeline/approval JSONL entry."""
    body = {k: v for k, v in entry.items() if k not in {"entry_hash", "prev_hash"}}
    return canonical_sha256({"prev_hash": prev_hash, "entry": body})


def compute_task_snapshot_hash(task: dict[str, Any]) -> str:
    """Compute immutable snapshot hash for a completed task."""
    return canonical_sha256(
        {
            "id": task.get("id"),
            "module": task.get("module"),
            "title": str(task.get("title", "")).strip(),
            "ac_ids": sorted(str(a) for a in task.get("ac_ids", [])),
        }
    )


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _current_git_sha(repo_root: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(repo_root),
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            return proc.stdout.strip() or "unborn"
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return "unknown"


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")


def load_features(repo_root: Path) -> dict[str, Any]:
    path = features_path(repo_root)
    if not path.is_file():
        return {"schema_version": 1, "features": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save_features(repo_root: Path, data: dict[str, Any]) -> None:
    _write_json(features_path(repo_root), data)


def load_tasks(repo_root: Path) -> dict[str, Any]:
    path = tasks_path(repo_root)
    if not path.is_file():
        return {"schema_version": 1, "tasks": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save_tasks(repo_root: Path, data: dict[str, Any]) -> None:
    _write_json(tasks_path(repo_root), data)


def load_timeline(repo_root: Path) -> list[dict[str, Any]]:
    path = timeline_path(repo_root)
    if not path.is_file():
        return []
    entries: list[dict[str, Any]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line:
            entries.append(json.loads(line))
    return entries


def append_timeline(
    repo_root: Path,
    *,
    event: str,
    summary: str,
    module: str | None = None,
    task_id: str | None = None,
    next_step: str | None = None,
    commit: str | None = None,
    timestamp_utc: str | None = None,
) -> dict[str, Any]:
    if event not in TIMELINE_EVENTS:
        raise ValueError(f"Invalid timeline event {event!r}; expected one of {TIMELINE_EVENTS}.")
    clean_summary = summary.strip()
    if not clean_summary:
        raise ValueError("Timeline summary must be non-empty.")

    entry: dict[str, Any] = {
        "timestamp_utc": timestamp_utc or _utc_now_iso(),
        "event": event,
        "commit": commit if commit is not None else _current_git_sha(repo_root),
        "module": module,
        "task_id": task_id,
        "summary": clean_summary,
        "next_step": next_step.strip() if isinstance(next_step, str) and next_step.strip() else None,
    }
    path = timeline_path(repo_root)
    prev_hash = "GENESIS"
    if path.is_file():
        existing_lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if existing_lines:
            last_entry = json.loads(existing_lines[-1])
            if isinstance(last_entry, dict) and isinstance(last_entry.get("entry_hash"), str):
                prev_hash = last_entry["entry_hash"]
            else:
                prev_hash = canonical_sha256(last_entry)
    entry["prev_hash"] = prev_hash
    entry["entry_hash"] = compute_timeline_entry_hash(entry, prev_hash)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(entry) + "\n")
    return entry


def extract_spec_ac_ids(spec_file: Path) -> list[str]:
    """Extract ordered unique AC-XX IDs from ## Acceptance Criteria in a spec file."""
    if not spec_file.is_file():
        return []
    in_ac = False
    seen: list[str] = []
    for line in spec_file.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            in_ac = stripped == "## Acceptance Criteria"
            continue
        if in_ac:
            for match in AC_DEF_RE.finditer(line):
                ac_id = match.group(1)
                if ac_id not in seen:
                    seen.append(ac_id)
    return seen


def register_feature(
    repo_root: Path,
    *,
    module: str,
    tier: str,
    summary: str,
    spec: str | None = None,
    status: str = "planned",
    ac_ids: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Idempotently register or update a module entry in features.json."""
    if not MODULE_NAME_RE.match(module):
        raise ValueError(f"Invalid module name {module!r}: must match ^[a-z][a-z0-9_]*$.")
    if tier not in VALID_TIERS:
        raise ValueError(f"Invalid tier {tier!r}: expected one of {VALID_TIERS}.")
    if status not in FEATURE_STATUSES:
        raise ValueError(f"Invalid feature status {status!r}: expected one of {FEATURE_STATUSES}.")

    data = load_features(repo_root)
    features: list[dict[str, Any]] = data.setdefault("features", [])
    existing = next((f for f in features if f.get("module") == module), None)

    resolved_spec = spec
    if resolved_spec is None:
        candidate = get_specs_dir(repo_root) / f"{module}.md"
        if candidate.is_file():
            resolved_spec = candidate.resolve().relative_to(repo_root.resolve()).as_posix()

    resolved_acs = list(ac_ids) if ac_ids is not None else (
        extract_spec_ac_ids(repo_root / resolved_spec) if resolved_spec else []
    )

    if existing is None:
        record: dict[str, Any] = {
            "module": module,
            "tier": tier,
            "summary": summary.strip() or module,
            "spec": resolved_spec,
            "status": status,
            "ac_ids": resolved_acs,
            "stage1_passed": False,
            "stage2_passed": False,
            "last_verified_utc": None,
            "last_verified_commit": None,
            "evidence_path": None,
        }
        features.append(record)
    else:
        existing["tier"] = tier
        if summary.strip():
            existing["summary"] = summary.strip()
        if resolved_spec is not None:
            existing["spec"] = resolved_spec
        if ac_ids is not None or resolved_acs:
            existing["ac_ids"] = resolved_acs
        if existing.get("status") == "planned" and status == "in_progress":
            existing["status"] = "in_progress"
        record = existing

    save_features(repo_root, data)
    return record


def record_verification_result(
    repo_root: Path,
    *,
    module: str,
    tier: str,
    stage1_passed: bool,
    stage2_passed: bool | None = None,
    evidence_path: str | None = None,
    ac_ids: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Deterministically record verify outcomes into features.json and timeline."""
    data = load_features(repo_root)
    features: list[dict[str, Any]] = data.setdefault("features", [])
    entry = next((f for f in features if f.get("module") == module), None)
    if entry is None:
        cand_spec = get_specs_dir(repo_root) / f"{module}.md"
        spec_rel = (
            cand_spec.resolve().relative_to(repo_root.resolve()).as_posix()
            if cand_spec.is_file()
            else None
        )
        entry = {
            "module": module,
            "tier": tier,
            "summary": module,
            "spec": spec_rel,
            "status": "in_progress",
            "ac_ids": [],
            "stage1_passed": False,
            "stage2_passed": False,
            "last_verified_utc": None,
            "last_verified_commit": None,
            "evidence_path": None,
        }
        features.append(entry)

    now = _utc_now_iso()
    sha = _current_git_sha(repo_root)

    entry["tier"] = tier
    entry["stage1_passed"] = bool(stage1_passed)
    if not stage1_passed:
        entry["stage2_passed"] = False
    elif stage2_passed is not None:
        entry["stage2_passed"] = bool(stage2_passed)

    entry["last_verified_utc"] = now
    entry["last_verified_commit"] = sha
    if evidence_path is not None:
        entry["evidence_path"] = evidence_path
    if ac_ids is not None:
        entry["ac_ids"] = list(ac_ids)

    if not entry["stage1_passed"]:
        entry["status"] = "in_progress"
    elif entry.get("stage2_passed"):
        if entry.get("status") != "deployed":
            entry["status"] = "stage2_passed"
    else:
        entry["status"] = "stage1_passed"

    save_features(repo_root, data)

    event_name = "verify_stage2" if stage2_passed is not None else "verify_stage1"
    outcome = (
        ("PASS" if stage2_passed else "FAIL")
        if stage2_passed is not None
        else ("PASS" if stage1_passed else "FAIL")
    )
    append_timeline(
        repo_root,
        event=event_name,
        module=module,
        commit=sha,
        timestamp_utc=now,
        summary=f"{module}: {event_name} {outcome} (status={entry['status']})",
    )
    return entry


def add_task(
    repo_root: Path,
    *,
    title: str,
    module: str | None = None,
    ac_ids: Iterable[str] = (),
    blocked_by: Iterable[str] = (),
    issue_ref: str | None = None,
    work_kind: str | None = None,
    hitl_tier: str | None = None,
    scope_paths: Iterable[str] = (),
    slice_key: str | None = None,
) -> dict[str, Any]:
    """Add a new task T-NNN to tasks.json with deterministic ID & dedup validation."""
    clean_title = title.strip()
    if not clean_title:
        raise ValueError("Task title must be non-empty.")

    if module is not None:
        features = load_features(repo_root).get("features", [])
        if not any(f.get("module") == module for f in features):
            raise ValueError(
                f"Module {module!r} is not registered in docs/06_project/features.json."
            )

    data = load_tasks(repo_root)
    tasks: list[dict[str, Any]] = data.setdefault("tasks", [])
    norm_key = (module, " ".join(clean_title.lower().split()))
    for existing in tasks:
        ex_title = str(existing.get("title", "")).strip().lower()
        if (existing.get("module"), " ".join(ex_title.split())) == norm_key:
            raise ValueError(
                f"Duplicate task for module={module!r}: {existing.get('id')} already has title {clean_title!r}."
            )
    existing_ids = {t.get("id"): t for t in tasks}

    blockers = [b.strip() for b in blocked_by if b.strip()]
    for b_id in blockers:
        if b_id not in existing_ids:
            raise ValueError(f"Blocking task {b_id!r} does not exist in docs/06_project/tasks.json.")

    max_num = 0
    for t_id in existing_ids:
        if isinstance(t_id, str):
            m = TASK_ID_RE.match(t_id)
            if m:
                max_num = max(max_num, int(m.group(1)))
    new_id = f"T-{max_num + 1:03d}"

    now = _utc_now_iso()
    record: dict[str, Any] = {
        "id": new_id,
        "module": module,
        "title": clean_title,
        "status": "todo",
        "ac_ids": [a.strip() for a in ac_ids if a.strip()],
        "blocked_by": blockers,
        "issue_ref": issue_ref.strip() if isinstance(issue_ref, str) and issue_ref.strip() else None,
        "created_utc": now,
        "updated_utc": now,
    }
    if work_kind is not None:
        record["work_kind"] = work_kind
    if hitl_tier is not None:
        record["hitl_tier"] = hitl_tier
    cleaned_scopes = [s.strip() for s in scope_paths if s.strip()]
    if cleaned_scopes:
        record["scope_paths"] = cleaned_scopes
    if slice_key is not None:
        record["slice_key"] = slice_key
    tasks.append(record)
    save_tasks(repo_root, data)
    return record


def _route_acs_to_slices(spec_file: Path, *, has_owl: bool) -> dict[str, list[str]]:
    routed: dict[str, list[str]] = {
        "slice:domain": [],
        "slice:models_security": [],
        "slice:views_actions": [],
        "slice:owl": [],
        "slice:integration": [],
    }
    if not spec_file.is_file():
        return routed
    sec_kw = re.compile(r"\b(?:acl|ir\.rule|security|group|accesserror|company)\b", re.I)
    owl_kw = re.compile(r"\b(?:owl|component|hoot|frontend|client action)\b", re.I)
    view_kw = re.compile(r"\b(?:view|form|list|kanban|menu|action|wizard|report)\b", re.I)
    for line in spec_file.read_text(encoding="utf-8", errors="replace").splitlines():
        m = AC_DEF_RE.search(line)
        if not m:
            continue
        ac_id = m.group(1)
        if sec_kw.search(line):
            routed["slice:models_security"].append(ac_id)
        elif has_owl and owl_kw.search(line):
            routed["slice:owl"].append(ac_id)
        elif view_kw.search(line):
            routed["slice:views_actions"].append(ac_id)
        else:
            routed["slice:domain"].append(ac_id)
        if ac_id not in routed["slice:integration"]:
            routed["slice:integration"].append(ac_id)
    return routed


def _module_has_owl(repo_root: Path, module: str) -> bool:
    for tier in ("apps", "custom"):
        mod_dir = repo_root / "02_modules" / tier / module
        if (mod_dir / "static" / "src").is_dir():
            return True
    return False


def split_module_tasks(
    repo_root: Path,
    module: str,
    *,
    with_owl: bool = False,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    """Deterministically split a module spec into 1-writer-per-scope DAG tasks."""
    spec_file = get_specs_dir(repo_root) / f"{module}.md"
    owl_enabled = with_owl or _module_has_owl(repo_root, module)
    routed = _route_acs_to_slices(spec_file, has_owl=owl_enabled)

    existing = [
        t
        for t in load_tasks(repo_root).get("tasks", [])
        if t.get("module") == module and t.get("slice_key")
    ]
    by_slice: dict[str, str] = {
        str(t["slice_key"]): str(t["id"]) for t in existing if t.get("id")
    }

    specs: list[tuple[str, str, list[str], list[str]]] = [
        (
            "slice:domain",
            f"[{module}] Pure domain core & property tests",
            ["domain/**", "tests/test_*domain*"],
            [],
        ),
        (
            "slice:models_security",
            f"[{module}] Models, ACLs, record rules & manifest",
            ["__manifest__.py", "__init__.py", "models/**", "security/**"],
            ["slice:domain"],
        ),
        (
            "slice:views_actions",
            f"[{module}] Views, actions, menus & reports",
            ["views/**", "data/**", "report/**"],
            ["slice:models_security"],
        ),
    ]
    if owl_enabled:
        specs.append(
            (
                "slice:owl",
                f"[{module}] OWL components & Hoot tests",
                ["static/src/**", "static/tests/**"],
                ["slice:models_security"],
            )
        )
    integ_deps = (
        ["slice:views_actions", "slice:owl"] if owl_enabled else ["slice:views_actions"]
    )
    specs.append(
        (
            "slice:integration",
            f"[{module}] Integration, AC & golden fixture tests",
            ["tests/**"],
            integ_deps,
        )
    )

    created: list[dict[str, Any]] = []
    for s_key, title, scopes, dep_keys in specs:
        if s_key in by_slice:
            continue
        blocker_ids = [by_slice[dk] for dk in dep_keys if dk in by_slice]
        if dry_run:
            preview_id = f"DRY-{len(created) + 1:02d}"
            by_slice[s_key] = preview_id
            created.append(
                {
                    "id": preview_id,
                    "module": module,
                    "title": title,
                    "slice_key": s_key,
                    "scope_paths": scopes,
                    "ac_ids": routed.get(s_key, []),
                    "blocked_by": blocker_ids,
                }
            )
        else:
            rec = add_task(
                repo_root,
                title=title,
                module=module,
                ac_ids=routed.get(s_key, []),
                blocked_by=blocker_ids,
                slice_key=s_key,
                scope_paths=scopes,
            )
            by_slice[s_key] = str(rec["id"])
            created.append(rec)
    return created


def start_task(repo_root: Path, task_id: str) -> dict[str, Any]:
    """Transition a task to in_progress if all blockers are done."""
    data = load_tasks(repo_root)
    tasks: list[dict[str, Any]] = data.get("tasks", [])
    by_id = {t.get("id"): t for t in tasks}
    task = by_id.get(task_id)
    if task is None:
        raise ValueError(f"Task {task_id!r} not found.")

    unfinished = [
        b_id
        for b_id in task.get("blocked_by", [])
        if by_id.get(b_id, {}).get("status") != "done"
    ]
    if unfinished:
        raise ValueError(
            f"Cannot start {task_id}: blocked by unfinished tasks {', '.join(unfinished)}."
        )

    now = _utc_now_iso()
    task["status"] = "in_progress"
    task["updated_utc"] = now
    save_tasks(repo_root, data)
    append_timeline(
        repo_root,
        event="task_started",
        module=task.get("module"),
        task_id=task_id,
        timestamp_utc=now,
        summary=f"Started {task_id}: {task.get('title')}",
    )
    return task


def complete_task(
    repo_root: Path,
    task_id: str,
    *,
    require_verified: bool = True,
) -> dict[str, Any]:
    """Transition a task to done, enforcing blocker & Stage 1 verification gates."""
    data = load_tasks(repo_root)
    tasks: list[dict[str, Any]] = data.get("tasks", [])
    by_id = {t.get("id"): t for t in tasks}
    task = by_id.get(task_id)
    if task is None:
        raise ValueError(f"Task {task_id!r} not found.")

    unfinished = [
        b_id
        for b_id in task.get("blocked_by", [])
        if by_id.get(b_id, {}).get("status") != "done"
    ]
    if unfinished:
        raise ValueError(
            f"Cannot complete {task_id}: blocked by unfinished tasks {', '.join(unfinished)}."
        )

    module = task.get("module")
    if require_verified and module:
        features = load_features(repo_root).get("features", [])
        feat = next((f for f in features if f.get("module") == module), None)
        if feat is None or not feat.get("stage1_passed"):
            raise ValueError(
                f"Cannot complete {task_id}: module {module!r} has not passed Stage 1 verify "
                "(run `uv run odoo-harness verify <module>` first)."
            )

    now = _utc_now_iso()
    task["status"] = "done"
    task["updated_utc"] = now
    task["done_snapshot_hash"] = compute_task_snapshot_hash(task)
    save_tasks(repo_root, data)
    append_timeline(
        repo_root,
        event="task_done",
        module=module,
        task_id=task_id,
        timestamp_utc=now,
        summary=f"Completed {task_id}: {task.get('title')}",
    )
    return task


def next_unblocked_tasks(
    repo_root: Path,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (in_progress_tasks, ready_todo_tasks_with_all_blockers_done)."""
    tasks = load_tasks(repo_root).get("tasks", [])
    by_id = {t.get("id"): t for t in tasks}
    in_progress = [t for t in tasks if t.get("status") == "in_progress"]
    ready_todo: list[dict[str, Any]] = []
    for t in tasks:
        if t.get("status") != "todo":
            continue
        if all(by_id.get(b, {}).get("status") == "done" for b in t.get("blocked_by", [])):
            ready_todo.append(t)
    return in_progress, ready_todo


def _slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return slug or "decision"


def create_adr(
    repo_root: Path,
    *,
    title: str,
    status: str = "Accepted",
) -> Path:
    """Create a sequentially numbered ADR file under docs/03_adr/ and log it."""
    clean_title = title.strip()
    if not clean_title:
        raise ValueError("ADR title must be non-empty.")
    if status not in ADR_STATUSES:
        raise ValueError(f"Invalid ADR status {status!r}; expected one of {ADR_STATUSES}.")

    folder = adr_dir(repo_root)
    folder.mkdir(parents=True, exist_ok=True)
    max_num = 0
    for path in folder.glob("ADR-*.md"):
        m = ADR_FILE_RE.match(path.name)
        if m:
            max_num = max(max_num, int(m.group(1)))

    num_str = f"{max_num + 1:04d}"
    slug = _slugify(clean_title)
    out_path = folder / f"ADR-{num_str}-{slug}.md"
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    content = (
        f"# ADR-{num_str}: {clean_title}\n\n"
        "## Status\n\n"
        f"{status} ({today})\n\n"
        "## Context\n\n"
        "Describe the technical problem, constraints, and alternatives considered.\n\n"
        "## Decision\n\n"
        "State the architectural decision clearly and concisely.\n\n"
        "## Consequences\n\n"
        "- Positive outcomes and trade-offs.\n"
        "- Deterministic checks / ratchet rules impacted (if any).\n"
    )
    out_path.write_text(content, encoding="utf-8", newline="\n")
    append_timeline(
        repo_root,
        event="adr_created",
        summary=f"ADR-{num_str}: {clean_title} ({status})",
    )
    return out_path


def list_adrs(repo_root: Path) -> list[Path]:
    folder = adr_dir(repo_root)
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.glob("ADR-*.md") if p.is_file())


def build_status_summary(repo_root: Path, max_recent: int = 3) -> str:
    """Render a compact (<25 lines) deterministic project state summary."""
    features = load_features(repo_root).get("features", [])
    tasks = load_tasks(repo_root).get("tasks", [])
    in_progress, ready_todo = next_unblocked_tasks(repo_root)
    done_count = sum(1 for t in tasks if t.get("status") == "done")
    adrs = list_adrs(repo_root)
    timeline = load_timeline(repo_root)

    counts: dict[str, int] = {}
    for f in features:
        st = str(f.get("status", "unknown"))
        counts[st] = counts.get(st, 0) + 1
    feat_summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "none"

    lines = [
        f"Project State | Features: {len(features)} ({feat_summary}) | Tasks: {done_count}/{len(tasks)} done",
    ]
    if in_progress:
        active = "; ".join(f"{t['id']} [{t.get('module') or '-'}] {t['title']}" for t in in_progress[:3])
        lines.append(f"Active Tasks: {active}")
    if ready_todo:
        ready = "; ".join(f"{t['id']} [{t.get('module') or '-'}] {t['title']}" for t in ready_todo[:3])
        lines.append(f"Next Ready Tasks: {ready}")
    if not in_progress and not ready_todo:
        lines.append("Tasks: none pending")

    if adrs:
        recent_adrs = ", ".join(p.stem for p in adrs[-3:])
        lines.append(f"Recent ADRs ({len(adrs)} total): {recent_adrs}")
    else:
        lines.append("Recent ADRs: none")

    if timeline:
        lines.append("Recent Timeline:")
        for item in timeline[-max_recent:]:
            ts = str(item.get("timestamp_utc", ""))[:19]
            ev = item.get("event", "")
            summ = item.get("summary", "")
            lines.append(f"  - {ts} [{ev}] {summ}")
    else:
        lines.append("Recent Timeline: empty")

    return "\n".join(lines)


def render_status_markdown(repo_root: Path) -> tuple[Path, Path]:
    """Deterministically generate CURRENT_STATUS.md and ROADMAP.md."""
    root = repo_root.resolve()
    features = load_features(root).get("features", [])
    tasks = load_tasks(root).get("tasks", [])
    in_progress, ready_todo = next_unblocked_tasks(root)
    adrs = list_adrs(root)
    timeline = load_timeline(root)

    header = "<!-- AUTO-GENERATED by `uv run odoo-harness render-status`; DO NOT EDIT MANUALLY -->\n"

    # 1. CURRENT_STATUS.md
    cs_lines = [
        header.strip(),
        "",
        "# Current Project Status",
        "",
        "## Summary",
        "",
        f"- Tracked features: **{len(features)}**",
        f"- Tasks completed: **{sum(1 for t in tasks if t.get('status') == 'done')}/{len(tasks)}**",
        f"- Architecture Decision Records: **{len(adrs)}**",
        "",
        "## Active & Ready Tasks",
        "",
    ]
    if in_progress or ready_todo:
        for t in in_progress:
            cs_lines.append(f"- `[IN_PROGRESS]` **{t['id']}** (`{t.get('module') or '-'}`): {t['title']}")
        for t in ready_todo:
            cs_lines.append(f"- `[READY]` **{t['id']}** (`{t.get('module') or '-'}`): {t['title']}")
    else:
        cs_lines.append("- _No active or unblocked ready tasks._")

    cs_lines.extend(["", "## Recent Timeline (Last 10)", ""])
    if timeline:
        for item in timeline[-10:]:
            ts = str(item.get("timestamp_utc", ""))[:19]
            cs_lines.append(
                f"- `{ts}` **[{item.get('event')}]** ({item.get('commit') or '-'}): {item.get('summary')}"
            )
    else:
        cs_lines.append("- _No timeline events yet._")

    current_status_path = get_project_state_dir(root) / "CURRENT_STATUS.md"
    current_status_path.parent.mkdir(parents=True, exist_ok=True)
    current_status_path.write_text("\n".join(cs_lines) + "\n", encoding="utf-8", newline="\n")

    # 2. ROADMAP.md
    rm_lines = [
        header.strip(),
        "",
        "# Project Roadmap & Feature Matrix",
        "",
        "| Module | Tier | Status | Stage 1 | Stage 2 | Spec | Evidence |",
        "|---|---|---|---|---|---|---|",
    ]
    if features:
        for f in features:
            rm_lines.append(
                f"| `{f.get('module')}` | `{f.get('tier')}` | `{f.get('status')}` | "
                f"{'PASS' if f.get('stage1_passed') else 'PENDING'} | "
                f"{'PASS' if f.get('stage2_passed') else 'PENDING'} | "
                f"{f.get('spec') or '-'} | {f.get('evidence_path') or '-'} |"
            )
    else:
        rm_lines.append("| _none_ | - | - | - | - | - | - |")

    rm_lines.extend(["", "## Task Backlog", "", "| ID | Status | Module | Blocked By | Title |", "|---|---|---|---|---|"])
    if tasks:
        for t in tasks:
            blockers = ", ".join(t.get("blocked_by", [])) or "-"
            rm_lines.append(
                f"| `{t.get('id')}` | `{t.get('status')}` | `{t.get('module') or '-'}` | "
                f"{blockers} | {t.get('title')} |"
            )
    else:
        rm_lines.append("| _none_ | - | - | - | - |")

    roadmap_path = get_project_state_dir(root) / "ROADMAP.md"
    roadmap_path.parent.mkdir(parents=True, exist_ok=True)
    roadmap_path.write_text("\n".join(rm_lines) + "\n", encoding="utf-8", newline="\n")
    return current_status_path, roadmap_path
