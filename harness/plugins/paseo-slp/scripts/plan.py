"""Read-only assignment planning for the optional S3 execution plugin."""

from __future__ import annotations

import argparse
import json
import re
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Any

from jsonschema import validate
from jsonschema.exceptions import ValidationError

_IDENTIFIER = {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.-]*$"}
_TASK = {
    "type": "object",
    "required": ["task_id", "target_unit", "unit_path", "depends_on"],
    "additionalProperties": False,
    "properties": {
        "task_id": _IDENTIFIER,
        "target_unit": _IDENTIFIER,
        "unit_path": {"type": "string", "minLength": 1},
        "depends_on": {"type": "array", "items": _IDENTIFIER, "uniqueItems": True},
    },
}
_PLAN = {
    "type": "object",
    "required": ["tasks", "completed_tasks", "occupied_units", "max_peers"],
    "additionalProperties": False,
    "properties": {
        "tasks": {"type": "array", "minItems": 1, "items": _TASK},
        "completed_tasks": {"type": "array", "items": _IDENTIFIER, "uniqueItems": True},
        "occupied_units": {"type": "array", "items": _IDENTIFIER, "uniqueItems": True},
        "max_peers": {"type": "integer", "minimum": 1, "maximum": 3},
    },
}


def _unit_path(raw: str) -> tuple[str, ...]:
    parts = raw.split("/")
    if any(
        part in {".", ".."}
        or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", part)
        or part.endswith(".")
        for part in parts
    ):
        raise ValueError(
            f"Unit paths must use safe repository-relative segments: {raw!r}"
        )
    return tuple(part.casefold() for part in parts)


def _validate_tasks(tasks: list[dict[str, Any]], completed: set[str]) -> None:
    by_id = {task["task_id"]: task for task in tasks}
    if len(by_id) != len(tasks):
        raise ValueError("Duplicate task ID")
    paths: dict[str, tuple[str, ...]] = {}
    for task in tasks:
        unit = task["target_unit"].casefold()
        path = _unit_path(task["unit_path"])
        if paths.setdefault(unit, path) != path:
            raise ValueError(f"Inconsistent scope for unit {unit!r}")
        unknown = set(task["depends_on"]) - by_id.keys() - completed
        if unknown:
            raise ValueError(f"Unknown dependencies: {', '.join(sorted(unknown))}")
    for unit, path in paths.items():
        for other_unit, other in paths.items():
            if unit != other_unit and path == other[: len(path)]:
                raise ValueError(f"Overlapping units: {unit!r} and {other_unit!r}")
    graph = {
        task_id: [dep for dep in row["depends_on"] if dep in by_id]
        for task_id, row in by_id.items()
    }
    try:
        list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError("Cyclic task dependencies") from exc


def plan_assignments(request: dict[str, Any]) -> dict[str, Any]:
    """Return a deterministic assignment preview for the supplied task snapshot."""
    validate(request, _PLAN)
    tasks = sorted(request["tasks"], key=lambda row: row["task_id"])
    completed = set(request["completed_tasks"])
    _validate_tasks(tasks, completed)
    occupied = {unit.casefold() for unit in request["occupied_units"]}
    assignments = []
    pending = []
    for task in tasks:
        task_id = task["task_id"]
        unit = task["target_unit"].casefold()
        if task_id in completed:
            continue
        waiting_for = sorted(set(task["depends_on"]) - completed)
        if waiting_for:
            pending.append(
                {
                    "task_id": task_id,
                    "reason": "dependency_pending",
                    "waiting_for": waiting_for,
                }
            )
        elif unit in occupied:
            pending.append({"task_id": task_id, "reason": "unit_occupied"})
        elif len(assignments) >= request["max_peers"]:
            pending.append({"task_id": task_id, "reason": "peer_limit"})
        else:
            assignments.append(
                {key: task[key] for key in ("task_id", "target_unit", "unit_path")}
            )
            occupied.add(unit)
    return {"mode": "preview", "assignments": assignments, "pending": pending}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="odoo-harness slp")
    parser.add_argument("action", choices=("plan",))
    parser.add_argument("request", type=Path)
    args = parser.parse_args(argv)
    try:
        result = plan_assignments(json.loads(args.request.read_text(encoding="utf-8")))
    except (OSError, ValueError, ValidationError) as exc:
        message = exc.message if isinstance(exc, ValidationError) else str(exc)
        print(json.dumps({"status": "BLOCKED", "message": message}, sort_keys=True))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0
