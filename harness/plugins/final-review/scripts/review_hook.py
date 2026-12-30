"""AADR-06 ReviewRender hook for Agentic Dashboard Final Review links."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

MEDIA_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".webm", ".mp4"})
SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def _is_safe_segment(raw: str) -> bool:
    return bool(raw) and ".." not in raw and bool(SAFE_SEGMENT_RE.fullmatch(raw))


def _allowed_media_roots(root: Path) -> tuple[Path, ...]:
    allowed: list[Path] = []
    for raw_base in (root / ".harness" / "runs", root / ".harness" / "evidence"):
        if _has_symlink_within(root, raw_base):
            continue
        try:
            resolved_base = raw_base.resolve(strict=False)
        except OSError:
            continue
        if resolved_base != root and resolved_base.is_relative_to(root):
            allowed.append(resolved_base)
    return tuple(allowed)


def _is_link_or_junction(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    return bool(is_junction and is_junction())


def _has_symlink_within(root: Path, candidate: Path) -> bool:
    cur = candidate
    while cur != cur.parent:
        if cur == root:
            return False
        if _is_link_or_junction(cur):
            return True
        cur = cur.parent
    return False


def _validate_media(root: Path, raw: str | Path) -> Path | None:
    text = str(raw).strip()
    if not text or "\x00" in text:
        return None
    p = Path(text)
    if _is_link_or_junction(p):
        return None
    candidate = p if p.is_absolute() else (root / p)
    if candidate.suffix.lower() not in MEDIA_EXTS:
        return None
    if _has_symlink_within(root, candidate):
        return None
    try:
        resolved = candidate.resolve(strict=False)
    except OSError:
        return None
    allowed_roots = _allowed_media_roots(root)
    if resolved.suffix.lower() not in MEDIA_EXTS or not resolved.is_relative_to(root):
        return None
    if not any(
        resolved != base and resolved.is_relative_to(base) for base in allowed_roots
    ):
        return None
    if not resolved.is_file():
        return None
    return resolved


def _walk_run_media(root: Path, tid: str) -> list[str]:
    if not tid or not _is_safe_segment(tid):
        return []
    runs_dir = root / ".harness" / "runs"
    if _has_symlink_within(root, runs_dir) or _has_symlink_within(root, runs_dir / tid):
        return []
    try:
        runs_root = runs_dir.resolve(strict=False)
        run_dir = (runs_root / tid).resolve(strict=False)
    except OSError:
        return []
    if (
        runs_root == root
        or not runs_root.is_relative_to(root)
        or not run_dir.is_relative_to(runs_root)
        or run_dir == runs_root
        or not run_dir.is_dir()
        or _is_link_or_junction(run_dir)
    ):
        return []
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(run_dir, followlinks=False):
        base = Path(dirpath)
        dirnames[:] = [
            d for d in sorted(dirnames) if not _is_link_or_junction(base / d)
        ]
        for name in sorted(filenames):
            fp = base / name
            if not _is_link_or_junction(fp) and fp.suffix.lower() in MEDIA_EXTS:
                found.append(str(fp))
    return found


def _discover_contained_media(root: Path, tid: str, proof: dict[str, Any]) -> list[str]:
    raw_entries: list[str] = []
    qp = proof.get("quantitative_proof") or {}
    ui = qp.get("ui_ux_metrics") if isinstance(qp, dict) else None
    if isinstance(ui, dict):
        for shot in ui.get("screenshots") or []:
            raw_entries.append(str(shot))
    raw_entries.extend(_walk_run_media(root, tid))

    seen: set[Path] = set()
    rel_paths: list[str] = []
    for raw in raw_entries:
        resolved = _validate_media(root, raw)
        if resolved is None or resolved in seen:
            continue
        seen.add(resolved)
        rel_paths.append(resolved.relative_to(root).as_posix())
    return rel_paths


def render_final_review_section(ctx: dict[str, Any]) -> dict[str, Any]:
    """Build the ReviewRender markdown section for AADR-06 REVIEW_REPORT.md."""
    root = Path(str(ctx.get("repo_root") or Path.cwd())).resolve()
    unit = str(ctx.get("target_unit") or "").strip()
    tid = str(ctx.get("task_id") or "").strip()
    if not _is_safe_segment(unit):
        raise ValueError(f"Invalid target_unit identifier: {unit!r}")
    if tid and not _is_safe_segment(tid):
        raise ValueError(f"Invalid task_id identifier: {tid!r}")
    proof = ctx.get("proof_state")
    proof_dict = proof if isinstance(proof, dict) else {}

    media_paths = _discover_contained_media(root, tid, proof_dict)
    review_ui_cmd = (
        f"uv run odoo-harness review-ui {unit} --tid {tid}"
        if tid
        else f"uv run odoo-harness review-ui {unit}"
    )

    lines = [
        "## Agentic Dashboard (Final Review)",
        "",
        f"- **Launch Command:** `{review_ui_cmd}`",
        f"- **Captured Media:** `{len(media_paths)}` file(s)",
    ]
    if media_paths:
        lines.append("")
        lines.extend(f"- `{rel}`" for rel in media_paths)
    else:
        lines.append("- No contained image or video artifacts detected.")

    return {
        "markdown": "\n".join(lines),
        "media_count": len(media_paths),
        "review_ui_cmd": review_ui_cmd,
    }
