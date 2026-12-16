"""Deterministic additive Cedar schema merger (Core + plugin cedar_schemas[])."""

from __future__ import annotations

import copy
from typing import Any


class SchemaMergeConflictError(ValueError):
    """Raised when a plugin schema overlay conflicts with Core or an earlier overlay."""


def _merge_record_attrs(
    target_attrs: dict[str, Any],
    overlay_attrs: dict[str, Any],
    context_label: str,
) -> None:
    for attr_name, attr_def in overlay_attrs.items():
        if attr_name not in target_attrs:
            target_attrs[attr_name] = copy.deepcopy(attr_def)
        elif target_attrs[attr_name] != attr_def:
            raise SchemaMergeConflictError(
                f"Conflicting Cedar attribute definition for {context_label}.{attr_name}"
            )


def _merge_common_types(target: dict[str, Any], overlay: dict[str, Any], ns: str) -> None:
    for name, cdef in overlay.items():
        if name not in target:
            target[name] = copy.deepcopy(cdef)
            continue
        existing = target[name]
        if existing == cdef:
            continue
        if (
            isinstance(existing, dict)
            and isinstance(cdef, dict)
            and existing.get("type") == "Record"
            and cdef.get("type") == "Record"
        ):
            _merge_record_attrs(
                existing.setdefault("attributes", {}),
                cdef.get("attributes", {}),
                f"{ns}.commonTypes.{name}",
            )
            continue
        raise SchemaMergeConflictError(f"Conflicting Cedar commonType definition: {ns}.{name}")


def _merge_entity_types(target: dict[str, Any], overlay: dict[str, Any], ns: str) -> None:
    for name, edef in overlay.items():
        if name not in target:
            target[name] = copy.deepcopy(edef)
            continue
        existing = target[name]
        if existing == edef:
            continue
        ex_shape = existing.get("shape") if isinstance(existing, dict) else None
        ov_shape = edef.get("shape") if isinstance(edef, dict) else None
        if (
            isinstance(ex_shape, dict)
            and isinstance(ov_shape, dict)
            and ex_shape.get("type") == "Record"
            and ov_shape.get("type") == "Record"
        ):
            _merge_record_attrs(
                ex_shape.setdefault("attributes", {}),
                ov_shape.get("attributes", {}),
                f"{ns}.entityTypes.{name}.shape",
            )
            continue
        raise SchemaMergeConflictError(f"Conflicting Cedar entityType definition: {ns}.{name}")


def _merge_actions(target: dict[str, Any], overlay: dict[str, Any], ns: str) -> None:
    for name, adef in overlay.items():
        if name not in target:
            target[name] = copy.deepcopy(adef)
        elif target[name] != adef:
            raise SchemaMergeConflictError(f"Conflicting Cedar action definition: {ns}.{name}")


def merge_cedar_schemas(
    core_schema: dict[str, Any],
    overlays: list[dict[str, Any]],
) -> dict[str, Any]:
    """Merge Core Cedar JSON schema with zero or more plugin overlays additively."""
    merged: dict[str, Any] = copy.deepcopy(core_schema)
    for overlay in overlays:
        for ns, ns_body in overlay.items():
            if not isinstance(ns_body, dict):
                raise SchemaMergeConflictError(f"Invalid Cedar namespace body for {ns!r}")
            dest_ns = merged.setdefault(ns, {})
            if "commonTypes" in ns_body:
                _merge_common_types(
                    dest_ns.setdefault("commonTypes", {}),
                    ns_body["commonTypes"],
                    ns,
                )
            if "entityTypes" in ns_body:
                _merge_entity_types(
                    dest_ns.setdefault("entityTypes", {}),
                    ns_body["entityTypes"],
                    ns,
                )
            if "actions" in ns_body:
                _merge_actions(
                    dest_ns.setdefault("actions", {}),
                    ns_body["actions"],
                    ns,
                )
    return merged
