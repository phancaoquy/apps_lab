"""Mermaid syntax checks shared by BA gates."""

from __future__ import annotations

import re
from pathlib import Path

from harness.checks.check_types import Violation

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
