"""Deterministic English-first and default no-unsolicited-text-file policy checks."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from functools import cache
from pathlib import Path

import yaml

from harness.checks.check_types import Violation

PROSE_TEXT_SUFFIXES = frozenset(
    {".md", ".markdown", ".txt", ".text", ".rst", ".adoc", ".asciidoc", ".org", ".rtf", ".log"}
)
VN_DIACRITICS_RE = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡ"
    r"ùúụủũưừứựửữỳýỵỷỹđÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴÈÉẸẺẼÊỀẾỆỂỄÌÍỊỈĨ"
    r"ÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠÙÚỤỦŨƯỪỨỰỬỮỲÝỴỶỸĐ]"
)
NON_LATIN_SCRIPT_RE = re.compile(
    r"[\u0400-\u04ff\u0600-\u06ff\u0e00-\u0e7f\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]"
)
FENCE_BLOCK_RE = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")

ALLOWED_PROSE_CREATION_PATTERNS = (
    "docs/01_requirements/*.md",
    "docs/02_specs/**/*.md",
    "docs/03_adr/ADR-*.md",
    "docs/04_plans/**/*.md",
    "docs/06_project/*.md",
    "docs/06_project/modules/**/*.md",
    "docs/technical/*.md",
    "docs/user-guide/*.md",
    "docs/templates/*.md",
    "docs/patterns/*.md",
    "02_modules/**/README.rst",
    "02_modules/**/readme/*.md",
    "02_modules/**/readme/*.rst",
    "02_modules/**/readme/newsfragments/*",
    "requirements.txt",
    "constraints.txt",
    "docker/requirements.txt",
    "02_modules/**/requirements.txt",
    "02_modules/**/constraints.txt",
    "scripts/harness-install-files.txt",
    ".harness/evidence/*.md",
    ".harness/runs/**/REVIEW_REPORT.md",
    "harness/core/skills/**/*.md",
    "harness/plugins/**/skills/**/*.md",
    "plugins/slp-graph/**/*.md",
)
TRACKED_ROOT_DOCS = frozenset(
    {"agents.md", "coding_standards.md", "mission.md", "notes.md", "resources.md", "readme.md"}
)


def _norm_rel(rel_posix: str) -> str:
    clean = rel_posix.strip().replace("\\", "/")
    while clean.startswith("./"):
        clean = clean[2:]
    return clean.lstrip("/")


@cache
def _compile_glob(pattern: str) -> re.Pattern[str]:
    norm_pat = _norm_rel(pattern)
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
        elif norm_pat[idx] == "?":
            tokens.append("[^/]")
            idx += 1
        else:
            tokens.append(re.escape(norm_pat[idx]))
            idx += 1
    tokens.append("$")
    return re.compile("".join(tokens), re.IGNORECASE)


def _mask_preserving_newlines(match: re.Match[str]) -> str:
    return "".join("\n" if ch == "\n" else " " for ch in match.group(0))


def strip_code_spans(text: str) -> str:
    """Mask fenced code blocks and inline code spans while keeping line numbers."""
    masked = FENCE_BLOCK_RE.sub(_mask_preserving_newlines, text)
    return INLINE_CODE_RE.sub(_mask_preserving_newlines, masked)


def has_non_english_prose(text: str) -> bool:
    """Return True if text outside code spans contains Vietnamese or non-Latin scripts."""
    prose = strip_code_spans(text)
    return bool(VN_DIACRITICS_RE.search(prose) or NON_LATIN_SCRIPT_RE.search(prose))


def _first_non_english_line(text: str) -> int | None:
    prose = strip_code_spans(text)
    for lineno, line in enumerate(prose.splitlines(), start=1):
        if VN_DIACRITICS_RE.search(line) or NON_LATIN_SCRIPT_RE.search(line):
            return lineno
    return None


def is_prose_text_path(rel_posix: str) -> bool:
    """Return True if rel_posix uses a prose/text extension (never .json/.jsonl)."""
    return Path(_norm_rel(rel_posix)).suffix.lower() in PROSE_TEXT_SUFFIXES


def is_allowed_prose_creation_path(rel_posix: str) -> bool:
    """Return True if rel_posix matches a canonical pipeline prose/text allowlist."""
    clean = _norm_rel(rel_posix)
    return any(_compile_glob(pat).match(clean) for pat in ALLOWED_PROSE_CREATION_PATTERNS)


def is_explicitly_allowed_by_env(rel_posix: str) -> bool:
    """Return True if the user explicitly opted into creating prose/text file(s)."""
    if os.environ.get("ODOO_HARNESS_ALLOW_TEXT_FILES") == "1":
        return True
    raw = os.environ.get("ODOO_HARNESS_EXPLICIT_TEXT_PATHS")
    if not raw or not raw.strip():
        return False
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return False
    if not isinstance(parsed, list):
        return False
    target = _norm_rel(rel_posix).casefold()
    allowed = {
        _norm_rel(item).casefold()
        for item in parsed
        if isinstance(item, str) and item.strip()
    }
    return target in allowed


def check_unsolicited_text_file_write(
    rel_posix: str,
    repo_root: Path,
    tool_name: str,
) -> dict[str, str] | None:
    """Deny creating new unsolicited prose/text files via write_file by default."""
    if tool_name != "write_file":
        return None
    clean = _norm_rel(rel_posix)
    if not clean or not is_prose_text_path(clean):
        return None
    if (repo_root / clean).exists():
        return None
    if is_allowed_prose_creation_path(clean) or is_explicitly_allowed_by_env(clean):
        return None
    return {
        "decision": "deny",
        "reason": (
            f"[TEXT-FILE-001] Unsolicited text/prose file creation ({clean!r}) is blocked by default. "
            "[AGENT-FIX] Prefer structured .json/.jsonl or chat output; only create prose/text files "
            "when explicitly requested by the user (ODOO_HARNESS_ALLOW_TEXT_FILES=1 or "
            "ODOO_HARNESS_EXPLICIT_TEXT_PATHS) or inside canonical pipeline paths."
        ),
    }


def _third_party_addons(repo_root: Path) -> set[str]:
    cfg_path = repo_root / "harness" / "config.yaml"
    if not cfg_path.is_file():
        return set()
    try:
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8", errors="replace")) or {}
    except (OSError, yaml.YAMLError):
        return set()
    plugins = data.get("plugins") if isinstance(data, dict) else None
    odoo_cfg = plugins.get("odoo_stack") if isinstance(plugins, dict) else None
    raw_list = odoo_cfg.get("third_party_addons") if isinstance(odoo_cfg, dict) else None
    if not isinstance(raw_list, list):
        return set()
    return {str(name).strip() for name in raw_list if str(name).strip()}


def _is_in_third_party_addon(rel_posix: str, third_party: set[str]) -> bool:
    parts = _norm_rel(rel_posix).split("/")
    return len(parts) >= 3 and parts[0] == "02_modules" and parts[2] in third_party


def _iter_module_files(repo_root: Path, third_party: set[str]) -> list[str]:
    mod_root = repo_root / "02_modules"
    if not mod_root.is_dir():
        return []
    out: list[str] = []
    for path in sorted(mod_root.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        rel = path.relative_to(repo_root).as_posix()
        if "/tests/ac/" in f"/{rel}" or _is_in_third_party_addon(rel, third_party):
            continue
        out.append(rel)
    return out


def check_english_first_docs(repo_root: Path) -> list[Violation]:
    """Enforce DOC-LANG-001 across living docs, root markdown, and owned module docs."""
    root = repo_root.resolve()
    third_party = _third_party_addons(root)
    targets: list[Path] = []

    docs_dir = root / "docs"
    if docs_dir.is_dir():
        for path in sorted(docs_dir.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in {".md", ".mmd"}:
                continue
            rel = path.relative_to(root).as_posix()
            if rel.startswith("docs/00_raw_inputs/"):
                continue
            targets.append(path)

    for path in sorted(root.glob("*.md")):
        if path.is_file():
            targets.append(path)

    for rel in _iter_module_files(root, third_party):
        candidate = root / rel
        if candidate.suffix.lower() in {".md", ".rst"}:
            targets.append(candidate)

    violations: list[Violation] = []
    for path in targets:
        text = path.read_text(encoding="utf-8", errors="replace")
        lineno = _first_non_english_line(text)
        if lineno is None:
            continue
        rel = path.relative_to(root).as_posix()
        violations.append(
            Violation(
                rule_id="DOC-LANG-001",
                severity="ERROR",
                path=rel,
                line=lineno,
                message=(
                    "Non-English prose detected in living documentation. "
                    "[AGENT-FIX] Rewrite in native English "
                    "(docs/00_raw_inputs/ and i18n/*.po are exempt)."
                ),
            )
        )
    return violations


def _git_new_paths(root: Path) -> list[str]:
    found: set[str] = set()
    commands = (
        ["git", "ls-files", "--others", "--exclude-standard"],
        ["git", "diff", "--cached", "--diff-filter=A", "--name-only"],
    )
    for cmd in commands:
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(root),
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                clean = _norm_rel(line)
                if clean:
                    found.add(clean)
    return sorted(found)


def check_unsolicited_text_files(repo_root: Path) -> list[Violation]:
    """Enforce TEXT-FILE-001 on new/untracked prose files and owned 02_modules/ docs."""
    root = repo_root.resolve()
    third_party = _third_party_addons(root)
    candidates: set[str] = set()

    if (root / ".git").exists():
        candidates.update(_git_new_paths(root))
    else:
        for path in sorted(root.iterdir()):
            if path.is_file() and path.name.casefold() not in TRACKED_ROOT_DOCS:
                candidates.add(path.name)

    candidates.update(_iter_module_files(root, third_party))

    violations: list[Violation] = []
    for rel in sorted(candidates):
        if _is_in_third_party_addon(rel, third_party):
            continue
        if not is_prose_text_path(rel):
            continue
        if is_allowed_prose_creation_path(rel) or is_explicitly_allowed_by_env(rel):
            continue
        violations.append(
            Violation(
                rule_id="TEXT-FILE-001",
                severity="ERROR",
                path=rel,
                line=1,
                message=(
                    "Unsolicited text/prose file outside canonical allowlist. "
                    "[AGENT-FIX] Remove file or use structured .json/.jsonl unless explicitly requested by user."
                ),
            )
        )
    return violations


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for English-first and unsolicited text-file checks."""
    parser = argparse.ArgumentParser(prog="text-policy")
    parser.add_argument("--repo-root", default=None)
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    root = Path(args.repo_root).resolve() if args.repo_root else Path.cwd().resolve()
    violations = [
        *check_english_first_docs(root),
        *check_unsolicited_text_files(root),
    ]
    for item in violations:
        print(item.format_line())
    if violations:
        return 1
    print("[PASS] text-policy (DOC-LANG-001, TEXT-FILE-001)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
