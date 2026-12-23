"""T2: Pre-Architecture BA-to-Diagram gate (3 Mermaid diagrams + APPROVED.lock)."""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

from harness.checks.ba_mermaid import (
    FLOW_EDGE_RE as FLOW_EDGE_RE,
)
from harness.checks.ba_mermaid import (
    STATE_EDGE_RE as STATE_EDGE_RE,
)
from harness.checks.ba_mermaid import (
    validate_mermaid_file as validate_mermaid_file,
)
from harness.checks.check_types import Violation
from harness.checks.freeze_lock import normalize_rel_posix
from harness.config import get_requirements_dir, get_specs_dir, load_harness_config

REQUIRED_DIAGRAMS = ("flow.mmd", "state.mmd", "erd.mmd")
DEFAULT_REQUIRED_DIAGRAMS_BY_KIND = {
    "bugfix": [],
    "tinker": [],
    "small_feature": [],
    "data_only": ["erd.mmd"],
    "workflow": list(REQUIRED_DIAGRAMS),
}
VALID_WORK_KINDS = ("workflow", "data_only", "small_feature", "bugfix", "tinker")
LOCK_FILENAME = "APPROVED.lock"
SHA256_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+(.+)$")
KIND_LINE_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\*\*)?Kind(?:\*\*)?\s*:\s*`?([a-z_]+)`?\s*$",
    re.IGNORECASE,
)

OQ_UNCHECKED_RE = re.compile(r"^\s*-\s*\[\s\]\s*\[OQ\b", re.IGNORECASE)
OQ_STATUS_RE = re.compile(r"\[OQ-\d+\].*\b(?:OPEN|TBD)\b", re.IGNORECASE)
TBD_WORD_RE = re.compile(r"\bTBD\b", re.IGNORECASE)


def _rel_posix(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def check_open_questions(module_name: str, repo_root: Path) -> list[Violation]:
    """Fail if spec or requirements doc has unresolved [OQ]/TBD."""
    root = repo_root.resolve()
    candidates: list[Path] = []
    specs_root = get_specs_dir(root)
    canonical = specs_root / module_name / f"{module_name}.md"
    spec_md = canonical if canonical.is_file() else specs_root / f"{module_name}.md"
    if spec_md.is_file():
        candidates.append(spec_md)
    req_dir = get_requirements_dir(root)
    if req_dir.is_dir():
        candidates.extend(sorted(req_dir.glob(f"{module_name}*.md")))

    violations: list[Violation] = []
    for path in candidates:
        rel = _rel_posix(path, root)
        in_strict_section = False
        for lineno, raw_line in enumerate(
            path.read_text(encoding="utf-8", errors="replace").splitlines(),
            start=1,
        ):
            stripped = raw_line.strip()
            if stripped.startswith("## "):
                in_strict_section = stripped in {
                    "## Acceptance Criteria",
                    "## Open Questions",
                }
                continue
            if (
                OQ_UNCHECKED_RE.search(raw_line)
                or OQ_STATUS_RE.search(raw_line)
                or (in_strict_section and TBD_WORD_RE.search(raw_line))
            ):
                violations.append(
                    Violation(
                        rule_id="BA-OQ-001",
                        severity="ERROR",
                        path=rel,
                        line=lineno,
                        message=(
                            f"Unresolved open question or TBD in {rel}:{lineno}; "
                            "resolve all [OQ]/TBD items with stakeholders before locking APPROVED.lock."
                        ),
                    )
                )
    return violations


def detect_spec_kind(
    module_name: str,
    repo_root: Path,
    explicit_kind: str | None = None,
) -> str:
    """Resolve work kind from explicit flag, spec metadata, or config default."""
    if explicit_kind is not None:
        clean = explicit_kind.strip().lower()
        if clean not in VALID_WORK_KINDS:
            raise ValueError(
                f"Invalid work kind {explicit_kind!r}; expected one of {VALID_WORK_KINDS}."
            )
        return clean

    root = repo_root.resolve()
    specs_root = get_specs_dir(root)
    canonical = specs_root / module_name / f"{module_name}.md"
    spec_md = canonical if canonical.is_file() else specs_root / f"{module_name}.md"
    if spec_md.is_file():
        for line in spec_md.read_text(encoding="utf-8", errors="replace").splitlines():
            m = KIND_LINE_RE.match(line)
            if m:
                candidate = m.group(1).strip().lower()
                if candidate in VALID_WORK_KINDS:
                    return candidate

    return "workflow"


def required_diagrams_for_kind(
    kind: str,
    repo_root: Path,
) -> tuple[str, ...]:
    """Return required Mermaid diagram filenames for a work kind."""
    cfg = load_harness_config(repo_root.resolve())
    mapping = ((cfg.get("plugins") or {}).get("ba_pipeline") or {}).get(
        "required_diagrams_by_kind", DEFAULT_REQUIRED_DIAGRAMS_BY_KIND
    )
    raw = mapping.get(kind) if isinstance(mapping, dict) else None
    if isinstance(raw, list):
        return tuple(str(x) for x in raw if str(x).strip())
    if kind in {"bugfix", "tinker", "small_feature"}:
        return ()
    if kind == "data_only":
        return ("erd.mmd",)
    return REQUIRED_DIAGRAMS


def collect_lock_targets(
    module_name: str,
    repo_root: Path,
    *,
    kind: str | None = None,
) -> list[tuple[str, Path]]:
    """Collect ordered (repo_relative_posix, Path) artifacts covered by APPROVED.lock."""
    root = repo_root.resolve()
    cfg = load_harness_config(root)
    _ = detect_spec_kind(module_name, root, explicit_kind=kind)

    specs_root = get_specs_dir(root, cfg)
    targets: dict[str, Path] = {}
    canonical = specs_root / module_name / f"{module_name}.md"
    spec_md = canonical if canonical.is_file() else specs_root / f"{module_name}.md"
    if spec_md.is_file():
        targets[_rel_posix(spec_md, root)] = spec_md

    spec_dir = specs_root / module_name
    if spec_dir.is_dir():
        for mmd in sorted(spec_dir.glob("*.mmd")):
            if mmd.is_file():
                targets[_rel_posix(mmd, root)] = mmd
        for doc_name in ("architecture.md", "design.md"):
            doc_path = spec_dir / str(doc_name)
            if doc_path.is_file():
                targets[_rel_posix(doc_path, root)] = doc_path

    if cfg.get("hitl", {}).get("hash_requirements_md", True):
        req_dir = get_requirements_dir(root, cfg)
        if req_dir.is_dir():
            for req_file in sorted(req_dir.glob(f"{module_name}*.md")):
                if req_file.is_file():
                    targets[_rel_posix(req_file, root)] = req_file

    return sorted(targets.items(), key=lambda item: item[0])


def compute_approved_lock_entries(
    spec_dir: Path,
    *,
    repo_root: Path | None = None,
    module_name: str | None = None,
    kind: str | None = None,
) -> list[tuple[str, str]]:
    """Compute sorted (sha256, lock_key) pairs for APPROVED.lock."""
    resolved_root = repo_root.resolve() if repo_root is not None else None
    resolved_mod = module_name

    if resolved_root is None and resolved_mod is None:
        if spec_dir.parent.name in {"02_specs", "specs"} and (spec_dir.parent / f"{spec_dir.name}.md").is_file():
            resolved_root = (
                spec_dir.parent.parent.parent.resolve()
                if spec_dir.parent.name == "02_specs" and spec_dir.parent.parent.name == "docs"
                else spec_dir.parent.parent.resolve()
            )
            resolved_mod = spec_dir.name

    if resolved_root is not None and resolved_mod is not None:
        targets = collect_lock_targets(resolved_mod, resolved_root, kind=kind)
        if targets:
            return [
                (hashlib.sha256(fpath.read_bytes()).hexdigest().lower(), rel_key)
                for rel_key, fpath in targets
            ]

    entries: list[tuple[str, str]] = []
    for fname in sorted(REQUIRED_DIAGRAMS):
        fpath = spec_dir / fname
        if fpath.is_file():
            digest = hashlib.sha256(fpath.read_bytes()).hexdigest().lower()
            entries.append((digest, fname))
    return entries


def _check_canonical_lock(module_name: str, root: Path, lock_path: Path) -> list[Violation]:
    """Use the BA plugin's signature and content verifier for canonical locks."""
    from harness.core.plugin_loader import load_module_from_path

    script = root / "harness/plugins/ba-pipeline/scripts/approval_lock.py"
    module = load_module_from_path(script, mod_name="_ba_diagram_approval_lock")
    try:
        _, errors = module.verify_approval_lock(module_name, root, require_lock=True)
    except (OSError, ValueError) as exc:
        return [Violation("BA-LOCK-002", "ERROR", _rel_posix(lock_path, root), 1, str(exc))]
    return [
        Violation(
            rule_id=str(error.get("rule_id", "BA-LOCK-002")),
            severity=str(error.get("severity", "ERROR")),
            path=str(error.get("path", _rel_posix(lock_path, root))),
            line=int(error.get("line") or 1),
            message=str(error.get("message", "Invalid approval_lock.json")),
        )
        for error in errors
    ]


def check_ba_gate(
    module_name: str,
    repo_root: Path,
    *,
    require_lock: bool = True,
    kind: str | None = None,
) -> list[Violation]:
    """Enforce work-kind BA schema, Mermaid syntax, open-questions, and APPROVED.lock."""
    root = repo_root.resolve()
    specs_root = get_specs_dir(root)
    spec_dir = specs_root / module_name
    canonical = spec_dir / f"{module_name}.md"
    spec_md = canonical if canonical.is_file() else specs_root / f"{module_name}.md"
    spec_rel = _rel_posix(spec_dir, root)
    spec_md_rel = _rel_posix(spec_md, root)
    tpl_rel = _rel_posix(specs_root / "templates", root)
    violations: list[Violation] = []
    violations.extend(check_open_questions(module_name, root))

    try:
        effective_kind = detect_spec_kind(module_name, root, explicit_kind=kind)
    except ValueError as exc:
        return [
            *violations,
            Violation("BA-DIAG-001", "ERROR", spec_rel, 1, str(exc)),
        ]

    req_diagrams = required_diagrams_for_kind(effective_kind, root)

    if req_diagrams and not spec_dir.is_dir():
        violations.append(
            Violation(
                rule_id="BA-DIAG-001",
                severity="ERROR",
                path=spec_rel,
                line=1,
                message=(
                    f"Missing BA specification directory {spec_rel!r}; "
                    f"create {', '.join(req_diagrams)} (kind={effective_kind}) before scaffolding or coding."
                ),
            )
        )
        return violations

    if not req_diagrams and not spec_dir.is_dir() and not spec_md.is_file():
        violations.append(
            Violation(
                rule_id="BA-DIAG-001",
                severity="ERROR",
                path=spec_md_rel,
                line=1,
                message=(
                    f"Missing specification for {module_name!r} (kind={effective_kind}); "
                    f"create {spec_md_rel} before scaffolding or coding."
                ),
            )
        )
        return violations

    missing: list[str] = []
    validated_mmds: set[str] = set()
    for fname in req_diagrams:
        fpath = spec_dir / fname
        if not fpath.is_file():
            missing.append(fname)
            violations.append(
                Violation(
                    rule_id="BA-DIAG-001",
                    severity="ERROR",
                    path=f"{spec_rel}/{fname}",
                    line=1,
                    message=(
                        f"Missing mandatory BA diagram {fname!r} under {spec_rel}/ "
                        f"for kind={effective_kind} (template available at {tpl_rel}/{fname})."
                    ),
                )
            )
        else:
            validated_mmds.add(fname)
            violations.extend(validate_mermaid_file(fpath, fname, root))

    # Validate any optional .mmd diagrams present in spec_dir even for lighter kinds.
    if spec_dir.is_dir():
        for mmd in sorted(spec_dir.glob("*.mmd")):
            if mmd.name in REQUIRED_DIAGRAMS and mmd.name not in validated_mmds:
                violations.extend(validate_mermaid_file(mmd, mmd.name, root))

    if not require_lock or missing:
        return violations

    canonical_lock = spec_dir / "approval_lock.json"
    if canonical_lock.is_file() and (spec_dir / "ac_contract.json").is_file():
        return [*violations, *_check_canonical_lock(module_name, root, canonical_lock)]

    lock_path = spec_dir / LOCK_FILENAME
    lock_rel = f"{spec_rel}/{LOCK_FILENAME}"
    if not lock_path.is_file():
        violations.append(
            Violation(
                rule_id="BA-LOCK-001",
                severity="ERROR",
                path=lock_rel,
                line=1,
                message=(
                    f"Missing {lock_rel}; human/BA approval lock is required before "
                    "scaffolding or coding (run `uv run odoo-harness approve spec "
                    f"{module_name}`)."
                ),
            )
        )
        return violations

    recorded: dict[str, str] = {}
    for lineno, raw in enumerate(
        lock_path.read_text(encoding="utf-8", errors="replace").splitlines(),
        start=1,
    ):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = SHA256_LINE_RE.match(stripped)
        if not match:
            violations.append(
                Violation(
                    rule_id="BA-LOCK-001",
                    severity="ERROR",
                    path=lock_rel,
                    line=lineno,
                    message="Invalid APPROVED.lock line; expected '<64-hex>  <path>'.",
                )
            )
            continue
        raw_key = normalize_rel_posix(match.group(2))
        digest_val = match.group(1).lower()
        recorded[raw_key] = digest_val
        if "/" not in raw_key:
            recorded[f"{spec_rel}/{raw_key}"] = digest_val

    targets = collect_lock_targets(module_name, root, kind=effective_kind)
    expected_entries: list[tuple[str, str]] = [
        (hashlib.sha256(fpath.read_bytes()).hexdigest().lower(), rel_key)
        for rel_key, fpath in targets
    ]
    if not expected_entries:
        violations.append(
            Violation(
                rule_id="BA-LOCK-001",
                severity="ERROR",
                path=lock_rel,
                line=1,
                message=f"No lockable spec or diagram files found for {module_name!r}.",
            )
        )
        return violations

    for expected_hash, rel_key in expected_entries:
        if rel_key not in recorded:
            violations.append(
                Violation(
                    rule_id="BA-LOCK-001",
                    severity="ERROR",
                    path=lock_rel,
                    line=1,
                    message=f"APPROVED.lock is missing checksum entry for {rel_key!r}.",
                )
            )
        elif recorded[rel_key] != expected_hash:
            violations.append(
                Violation(
                    rule_id="BA-LOCK-001",
                    severity="ERROR",
                    path=rel_key,
                    line=1,
                    message=(
                        f"Approved artifact {rel_key!r} checksum mismatch against APPROVED.lock "
                        f"(expected {recorded[rel_key][:12]}..., got {expected_hash[:12]}...); "
                        "re-approve APPROVED.lock before coding."
                    ),
                )
            )

    return violations


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for BA-to-Diagram gate."""
    parser = argparse.ArgumentParser(prog="ba-diagram-gate")
    parser.add_argument("module_name")
    parser.add_argument("--no-lock", action="store_true")
    parser.add_argument("--kind", choices=list(VALID_WORK_KINDS), default=None)
    parser.add_argument("--repo-root", default=None)
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    root = Path(args.repo_root).resolve() if args.repo_root else Path.cwd().resolve()
    violations = check_ba_gate(
        args.module_name,
        root,
        require_lock=not args.no_lock,
        kind=args.kind,
    )
    for item in violations:
        print(item.format_line())
    return 1 if any(v.severity == "ERROR" for v in violations) else 0


if __name__ == "__main__":
    raise SystemExit(main())
