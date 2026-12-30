"""High-ROI hygiene gates for `harness/` and `scripts/` Python tooling."""

from __future__ import annotations

import argparse
import ast
import subprocess
import sys
from pathlib import Path

from harness.checks.check_types import Violation
from harness.checks.text_policy import (
    check_english_first_docs,
    check_unsolicited_text_files,
)
from harness.runner import find_venv_bin

RUFF_HIGH_SIGNAL_SELECT = "F,B,BLE001,S101,S110,S112,S603,PLW1510,I001"
MAX_HARNESS_FILE_SLOC = 1000
_ALLOWED_LOADER_REL = "harness/core/plugin_loader.py"


def _iter_tooling_py(repo_root: Path) -> list[Path]:
    files: list[Path] = []
    for base in ("harness", "scripts"):
        target = repo_root / base
        if not target.is_dir():
            continue
        for py_file in sorted(target.rglob("*.py")):
            if "__pycache__" in py_file.parts:
                continue
            files.append(py_file)
    return files


def check_harness_sloc_cap(
    repo_root: Path,
    max_sloc: int = MAX_HARNESS_FILE_SLOC,
) -> list[Violation]:
    """Fail when any Python file under harness/ or scripts/ exceeds max_sloc non-empty lines."""
    root = repo_root.resolve()
    violations: list[Violation] = []
    for py_file in _iter_tooling_py(root):
        sloc = sum(
            1
            for line in py_file.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip()
        )
        if sloc > max_sloc:
            rel = py_file.relative_to(root).as_posix()
            violations.append(
                Violation(
                    rule_id="HARNESS-SLOC-001",
                    severity="ERROR",
                    path=rel,
                    line=1,
                    message=f"File has {sloc} non-empty lines (max {max_sloc}); split into a subpackage facade.",
                )
            )
    return violations


def check_single_dynamic_loader(repo_root: Path) -> list[Violation]:
    """Forbid spec_from_file_location outside plugin_loader.py."""
    root = repo_root.resolve()
    violations: list[Violation] = []
    for py_file in _iter_tooling_py(root):
        rel = py_file.relative_to(root).as_posix()
        if rel == _ALLOWED_LOADER_REL:
            continue
        source = py_file.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(source, filename=rel)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            is_attr = isinstance(node, ast.Attribute) and node.attr == "spec_from_file_location"
            is_name = isinstance(node, ast.Name) and node.id == "spec_from_file_location"
            if is_attr or is_name:
                violations.append(
                    Violation(
                        rule_id="HARNESS-LOADER-001",
                        severity="ERROR",
                        path=rel,
                        line=getattr(node, "lineno", 1),
                        message="Use harness.core.plugin_loader.load_module_from_path instead of spec_from_file_location.",
                    )
                )
    return violations


def check_ruff_high_signal(repo_root: Path) -> list[Violation]:
    """Run high-signal bug/security Ruff rules across harness/ and scripts/."""
    root = repo_root.resolve()
    targets = [name for name in ("harness", "scripts") if (root / name).is_dir()]
    if not targets:
        return []
    ruff_bin = find_venv_bin("ruff", root)
    proc = subprocess.run(
        [ruff_bin, "check", "--select", RUFF_HIGH_SIGNAL_SELECT, *targets],
        cwd=str(root),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if proc.returncode == 0:
        return []
    output = (proc.stdout or proc.stderr or "ruff failed").strip()
    return [
        Violation(
            rule_id="HARNESS-RUFF-001",
            severity="ERROR",
            path="harness",
            line=1,
            message=output,
        )
    ]


def check_harness_hygiene(
    repo_root: Path,
    *,
    include_ruff: bool = True,
    include_text_policy: bool = True,
) -> list[Violation]:
    """Run all high-ROI hygiene checks for harness/ and scripts/."""
    violations = [
        *check_harness_sloc_cap(repo_root),
        *check_single_dynamic_loader(repo_root),
    ]
    if include_ruff:
        violations.extend(check_ruff_high_signal(repo_root))
    if include_text_policy:
        violations.extend(check_english_first_docs(repo_root))
        violations.extend(check_unsolicited_text_files(repo_root))
    return violations


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for harness hygiene verification."""
    parser = argparse.ArgumentParser(prog="harness-hygiene")
    parser.add_argument("--repo-root", default=None)
    parser.add_argument("--skip-ruff", action="store_true")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    root = Path(args.repo_root).resolve() if args.repo_root else Path.cwd().resolve()
    violations = check_harness_hygiene(root, include_ruff=not args.skip_ruff)
    for item in violations:
        print(item.format_line())
    if violations:
        return 1
    print("[PASS] harness-hygiene (SLOC cap, single loader, Ruff high-signal, text-policy)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
