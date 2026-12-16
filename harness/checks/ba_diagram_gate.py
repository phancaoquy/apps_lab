"""T2: Pre-Architecture BA-to-Diagram gate (3 Mermaid diagrams + APPROVED.lock)."""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

from harness.checks.freeze_lock import normalize_rel_posix
from harness.checks.odoo19_structural import Violation
from harness.config import get_requirements_dir, get_specs_dir, load_harness_config

REQUIRED_DIAGRAMS = ("flow.mmd", "state.mmd", "erd.mmd")
VALID_WORK_KINDS = ("workflow", "data_only", "small_feature", "bugfix", "tinker")
LOCK_FILENAME = "APPROVED.lock"
SHA256_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+(.+)$")
KIND_LINE_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\*\*)?Kind(?:\*\*)?\s*:\s*`?([a-z_]+)`?\s*$",
    re.IGNORECASE,
)

FLOW_HEADER_RE = re.compile(r"^(?:flowchart|graph)\s+(?:TD|TB|BT|RL|LR)\b")
STATE_HEADER_RE = re.compile(r"^stateDiagram(?:-v2)?\b")
ERD_HEADER_RE = re.compile(r"^erDiagram\b")

FLOW_EDGE_RE = re.compile(r"(?:-->|-.->|==>|---)")
STATE_EDGE_RE = re.compile(r"-->")
BAD_SINGLE_ARROW_RE = re.compile(r"(?<!-)->(?!>|\[)")
DANGLING_ARROW_RE = re.compile(r"(?:^-->|-->$|^-.->|-.->$|^==>|==>$)")
ERD_REL_RE = re.compile(
    r"^[A-Za-z0-9_-]+\s+[|o}{]{2}[-.]{2}[|o}{]{2}\s+[A-Za-z0-9_-]+(?:\s*:\s*.+)?$"
)
OQ_UNCHECKED_RE = re.compile(r"^\s*-\s*\[\s\]\s*\[OQ\b", re.IGNORECASE)
OQ_STATUS_RE = re.compile(r"\[OQ-\d+\].*\b(?:OPEN|TBD)\b", re.IGNORECASE)
TBD_WORD_RE = re.compile(r"\bTBD\b", re.IGNORECASE)


def _rel_posix(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _check_balanced_delimiters(line: str) -> str | None:
    """Return error message if quotes or brackets are unbalanced on a single line."""
    in_quotes = False
    stack: list[str] = []
    pairs = {")": "(", "]": "[", "}": "{"}
    opens = set(pairs.values())
    for ch in line:
        if ch == '"':
            in_quotes = not in_quotes
            continue
        if in_quotes:
            continue
        if ch in opens:
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack[-1] != pairs[ch]:
                return f"Unmatched closing delimiter {ch!r}."
            stack.pop()
    if in_quotes:
        return "Unclosed double quote '\"' on line."
    if stack:
        return f"Unclosed delimiter(s) {''.join(stack)!r} on line."
    return None


def _strip_trailing_comment(line: str) -> str:
    """Strip trailing Mermaid '%%' comments outside double-quoted strings."""
    in_quotes = False
    for idx, ch in enumerate(line):
        if ch == '"' and (idx == 0 or line[idx - 1] != "\\"):
            in_quotes = not in_quotes
            continue
        if not in_quotes and ch == "%" and idx + 1 < len(line) and line[idx + 1] == "%":
            return line[:idx].strip()
    return line.strip()


def validate_mermaid_file(
    path: Path,
    diagram_kind: str,
    repo_root: Path,
) -> list[Violation]:
    """Validate Mermaid header, syntax lines, delimiters, and domain elements."""
    rel = _rel_posix(path, repo_root)
    violations: list[Violation] = []
    raw = path.read_text(encoding="utf-8", errors="replace")
    lines = raw.splitlines()

    scan_from = 1
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("%%"):
            continue
        if stripped == "---":
            closed_at: int | None = None
            for close_idx in range(idx + 1, len(lines) + 1):
                if lines[close_idx - 1].strip() == "---":
                    closed_at = close_idx
                    break
            if closed_at is None:
                return [
                    Violation(
                        rule_id="BA-DIAG-002",
                        severity="ERROR",
                        path=rel,
                        line=idx,
                        message="Unclosed YAML frontmatter '---' block.",
                    )
                ]
            scan_from = closed_at + 1
        break

    first_idx: int | None = None
    first_line = ""
    for idx in range(scan_from, len(lines) + 1):
        stripped = lines[idx - 1].strip()
        if not stripped or stripped.startswith("%%"):
            continue
        first_idx = idx
        first_line = stripped
        break

    if first_idx is None:
        return [
            Violation(
                rule_id="BA-DIAG-002",
                severity="ERROR",
                path=rel,
                line=1,
                message=(
                    f"Diagram {path.name!r} is empty; populate it from "
                    f"docs/02_specs/templates/{path.name}."
                ),
            )
        ]

    if diagram_kind == "flow.mmd" and not FLOW_HEADER_RE.match(first_line):
        violations.append(
            Violation(
                rule_id="BA-DIAG-002",
                severity="ERROR",
                path=rel,
                line=first_idx,
                message=(
                    f"Invalid flowchart header {first_line!r}; expected 'flowchart TD|LR|...'."
                ),
            )
        )
    elif diagram_kind == "state.mmd" and not STATE_HEADER_RE.match(first_line):
        violations.append(
            Violation(
                rule_id="BA-DIAG-002",
                severity="ERROR",
                path=rel,
                line=first_idx,
                message=(
                    f"Invalid state diagram header {first_line!r}; expected 'stateDiagram-v2'."
                ),
            )
        )
    elif diagram_kind == "erd.mmd" and not ERD_HEADER_RE.match(first_line):
        violations.append(
            Violation(
                rule_id="BA-DIAG-002",
                severity="ERROR",
                path=rel,
                line=first_idx,
                message=f"Invalid ERD header {first_line!r}; expected 'erDiagram'.",
            )
        )

    brace_depth = 0
    subgraph_depth = 0
    flow_edges = 0
    state_edges = 0
    has_initial_or_terminal = False
    erd_relations = 0
    in_acc_descr_block = False
    in_note_block = False

    for lineno, raw_line in enumerate(lines, start=1):
        if lineno <= first_idx:
            continue
        stripped = _strip_trailing_comment(raw_line)
        if not stripped:
            continue
        if in_acc_descr_block:
            if "}" in stripped:
                in_acc_descr_block = False
            continue
        if re.match(r"^(?:accTitle|accDescr)\s*:", stripped):
            continue
        if re.match(r"^accDescr\s*\{", stripped):
            if "}" not in stripped:
                in_acc_descr_block = True
            continue
        if re.match(r"^direction\s+(?:TB|BT|LR|RL|TD)$", stripped, re.IGNORECASE):
            continue
        if re.match(r"^(?:classDef|class|style|click|linkStyle)\s+", stripped):
            continue

        if diagram_kind == "erd.mmd":
            # Check ERD block braces and relationship syntax
            if stripped.endswith("{"):
                brace_depth += 1
                if not re.match(r"^[A-Za-z0-9_-]+\s*\{$", stripped):
                    violations.append(
                        Violation(
                            rule_id="BA-DIAG-002",
                            severity="ERROR",
                            path=rel,
                            line=lineno,
                            message=(
                                f"Invalid ERD entity block header {stripped!r}; "
                                "expected '<ENTITY_NAME> {'."
                            ),
                        )
                    )
                continue
            if stripped == "}":
                if brace_depth == 0:
                    violations.append(
                        Violation(
                            rule_id="BA-DIAG-002",
                            severity="ERROR",
                            path=rel,
                            line=lineno,
                            message="Unexpected closing '}' outside entity block.",
                        )
                    )
                else:
                    brace_depth -= 1
                continue
            if brace_depth > 0:
                delim_err = _check_balanced_delimiters(stripped)
                if delim_err:
                    violations.append(
                        Violation("BA-DIAG-002", "ERROR", rel, lineno, delim_err)
                    )
                if not re.match(r"^[A-Za-z0-9_-]+\s+[A-Za-z0-9_()-]+(\s+\"[^\"]*\")?$", stripped):
                    violations.append(
                        Violation(
                            rule_id="BA-DIAG-002",
                            severity="ERROR",
                            path=rel,
                            line=lineno,
                            message=(
                                f"Invalid ERD attribute syntax {stripped!r}; "
                                "expected '<type> <field_name> [\"comment\"]'."
                            ),
                        )
                    )
            else:
                if stripped.count('"') % 2 != 0:
                    violations.append(
                        Violation("BA-DIAG-002", "ERROR", rel, lineno, "Unclosed double quote '\"' on line.")
                    )
                if not ERD_REL_RE.match(stripped):
                    violations.append(
                        Violation(
                            rule_id="BA-DIAG-002",
                            severity="ERROR",
                            path=rel,
                            line=lineno,
                            message=(
                                f"Invalid ERD relationship syntax {stripped!r}; "
                                "expected 'ENTITY_A ||--o{ ENTITY_B : \"label\"'."
                            ),
                        )
                    )
                else:
                    erd_relations += 1
            continue

        # Flow and State diagrams
        if diagram_kind == "flow.mmd":
            if stripped.startswith("subgraph "):
                subgraph_depth += 1
                continue
            if stripped == "end":
                if subgraph_depth == 0:
                    violations.append(
                        Violation(
                            rule_id="BA-DIAG-002",
                            severity="ERROR",
                            path=rel,
                            line=lineno,
                            message="Unexpected 'end' without matching 'subgraph'.",
                        )
                    )
                else:
                    subgraph_depth -= 1
                continue

        if diagram_kind == "state.mmd":
            if in_note_block:
                if stripped.lower() == "end note":
                    in_note_block = False
                continue
            if re.match(r"^note\s+(?:right|left)\s+of\s+", stripped, re.IGNORECASE):
                if ":" not in stripped:
                    in_note_block = True
                continue
            if stripped.startswith("state ") and stripped.endswith("{"):
                brace_depth += 1
                continue
            if stripped == "}":
                if brace_depth == 0:
                    violations.append(
                        Violation(
                            rule_id="BA-DIAG-002",
                            severity="ERROR",
                            path=rel,
                            line=lineno,
                            message="Unexpected closing '}' in stateDiagram-v2.",
                        )
                    )
                else:
                    brace_depth -= 1
                continue
            if "[*]" in stripped:
                has_initial_or_terminal = True
            if BAD_SINGLE_ARROW_RE.search(stripped):
                violations.append(
                    Violation(
                        rule_id="BA-DIAG-002",
                        severity="ERROR",
                        path=rel,
                        line=lineno,
                        message=(
                            f"Invalid transition arrow '->' in {stripped!r}; "
                            "stateDiagram-v2 requires '-->'."
                        ),
                    )
                )

        delim_err = _check_balanced_delimiters(stripped)
        if delim_err:
            violations.append(
                Violation("BA-DIAG-002", "ERROR", rel, lineno, delim_err)
            )

        if DANGLING_ARROW_RE.search(stripped):
            violations.append(
                Violation(
                    rule_id="BA-DIAG-002",
                    severity="ERROR",
                    path=rel,
                    line=lineno,
                    message=(
                        f"Incomplete arrow transition {stripped!r}; "
                        "specify both source and target nodes."
                    ),
                )
            )

        if diagram_kind == "flow.mmd" and FLOW_EDGE_RE.search(stripped):
            flow_edges += 1
        elif diagram_kind == "state.mmd" and STATE_EDGE_RE.search(stripped):
            state_edges += 1

    if brace_depth > 0 or subgraph_depth > 0 or in_acc_descr_block or in_note_block:
        violations.append(
            Violation(
                rule_id="BA-DIAG-002",
                severity="ERROR",
                path=rel,
                line=len(lines),
                message="Unclosed block ('{', 'subgraph', 'accDescr', or 'note') reached end of diagram file.",
            )
        )

    if not violations:
        if diagram_kind == "flow.mmd" and flow_edges == 0:
            violations.append(
                Violation(
                    rule_id="BA-DIAG-002",
                    severity="ERROR",
                    path=rel,
                    line=1,
                    message="flow.mmd must define at least one process transition edge (e.g. 'A --> B').",
                )
            )
        elif diagram_kind == "state.mmd" and (state_edges == 0 or not has_initial_or_terminal):
            violations.append(
                Violation(
                    rule_id="BA-DIAG-002",
                    severity="ERROR",
                    path=rel,
                    line=1,
                    message="state.mmd must define '[*]' initial/terminal marker and at least one '-->' transition.",
                )
            )
        elif diagram_kind == "erd.mmd" and erd_relations == 0:
            violations.append(
                Violation(
                    rule_id="BA-DIAG-002",
                    severity="ERROR",
                    path=rel,
                    line=1,
                    message="erd.mmd must define at least one entity relationship (e.g. 'A ||--o{ B : rel').",
                )
            )

    return violations


def check_open_questions(module_name: str, repo_root: Path) -> list[Violation]:
    """Fail if spec or requirements doc has unresolved [OQ]/TBD."""
    root = repo_root.resolve()
    candidates: list[Path] = []
    spec_md = get_specs_dir(root) / f"{module_name}.md"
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
    spec_md = get_specs_dir(root) / f"{module_name}.md"
    if spec_md.is_file():
        for line in spec_md.read_text(encoding="utf-8", errors="replace").splitlines():
            m = KIND_LINE_RE.match(line)
            if m:
                candidate = m.group(1).strip().lower()
                if candidate in VALID_WORK_KINDS:
                    return candidate

    cfg = load_harness_config(root)
    default_kind = str(cfg.get("ba_gate", {}).get("default_kind", "workflow")).strip().lower()
    return default_kind if default_kind in VALID_WORK_KINDS else "workflow"


def required_diagrams_for_kind(
    kind: str,
    repo_root: Path,
) -> tuple[str, ...]:
    """Return required Mermaid diagram filenames for a work kind."""
    cfg = load_harness_config(repo_root.resolve())
    mapping = cfg.get("ba_gate", {}).get("required_diagrams_by_kind", {})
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
    ba_cfg = cfg.get("ba_gate", {})
    _ = detect_spec_kind(module_name, root, explicit_kind=kind)

    specs_root = get_specs_dir(root, cfg)
    targets: dict[str, Path] = {}
    spec_md = specs_root / f"{module_name}.md"
    if ba_cfg.get("hash_spec_md", True) and spec_md.is_file():
        targets[_rel_posix(spec_md, root)] = spec_md

    spec_dir = specs_root / module_name
    if spec_dir.is_dir():
        for mmd in sorted(spec_dir.glob("*.mmd")):
            if mmd.is_file():
                targets[_rel_posix(mmd, root)] = mmd
        for doc_name in ba_cfg.get("optional_design_docs", ["architecture.md", "design.md"]):
            doc_path = spec_dir / str(doc_name)
            if doc_path.is_file():
                targets[_rel_posix(doc_path, root)] = doc_path

    if ba_cfg.get("hash_requirements_md", True):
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
    spec_md = specs_root / f"{module_name}.md"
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
