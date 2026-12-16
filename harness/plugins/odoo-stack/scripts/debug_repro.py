"""odoo-stack DebugRepro hook: AST import-closure classifier and ephemeral tests/__init__.py manager."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


def _file_imports_prefix(py_file: Path, prefixes: tuple[str, ...]) -> bool:
    try:
        tree = ast.parse(py_file.read_text(encoding="utf-8", errors="replace"), filename=str(py_file))
    except SyntaxError:
        return False
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module)
    return any(m == px or m.startswith(f"{px}.") for px in prefixes for m in mods)


def classify_repro_files(repro_files: list[Path], prefixes: tuple[str, ...] = ("odoo",)) -> dict[str, list[Path]]:
    """Partition repro test files into {'orm': [...], 'pure': [...]} via AST imports."""
    orm: list[Path] = []
    pure: list[Path] = []
    for fpath in sorted(repro_files):
        if _file_imports_prefix(fpath, prefixes):
            orm.append(fpath)
        else:
            pure.append(fpath)
    return {"orm": orm, "pure": pure}


def write_repro_tests_init(unit_dir: Path, orm_files: list[Path]) -> Path | None:
    """Write or update tests/__init__.py with `from . import <repro_stem>` for ORM repros."""
    if not orm_files:
        return None
    init_path = unit_dir / "tests" / "__init__.py"
    existing = init_path.read_text(encoding="utf-8") if init_path.is_file() else ""
    lines = [ln for ln in existing.splitlines() if ln.strip()]
    for f in orm_files:
        stmt = f"from . import {f.stem}"
        if stmt not in lines:
            lines.append(stmt)
    init_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return init_path


def check_repro_init_retention(unit_dir: Path, orm_repro_stems: list[str]) -> list[dict[str, Any]]:
    """Verify tests/__init__.py retains `from . import test_bug_*` for sealed ORM repros."""
    if not orm_repro_stems:
        return []
    init_path = unit_dir / "tests" / "__init__.py"
    txt = init_path.read_text(encoding="utf-8") if init_path.is_file() else ""
    viols: list[dict[str, Any]] = []
    for stem in orm_repro_stems:
        if not re.search(rf"\bfrom\s+\.\s+import\s+[^\n]*\b{re.escape(stem)}\b", txt):
            viols.append({"rule_id": "DEBUG-INIT-001", "path": "tests/__init__.py", "line": 1, "severity": "ERROR", "message": f"Missing ORM repro import '{stem}' in tests/__init__.py"})
    return viols


def run_debug_repro(ctx: dict[str, Any]) -> dict[str, Any]:
    """Classify and execute Bugfix repro tests via Stage 2 ORM runner or pure pytest."""
    root = Path(str(ctx.get("repo_root") or ".")).resolve()
    unit_dir = Path(str(ctx.get("unit_dir") or root))
    files = [Path(p) for p in (ctx.get("repro_files") or [])]
    parts = classify_repro_files(files)
    if parts["orm"]:
        write_repro_tests_init(unit_dir, parts["orm"])
        if ctx.get("odoo_runner"):
            return ctx["odoo_runner"](unit_dir, parts["orm"])
        return {"status": "OPEN", "exit_code": 1, "orm_files": [p.name for p in parts["orm"]], "reason": "stage2_odoo_runner_required"}
    cmd = [sys.executable, "-m", "pytest", "--tb=line", "-q", *[str(p) for p in parts["pure"]]]
    proc = subprocess.run(cmd, cwd=str(root), check=False, capture_output=True, text=True)
    return {"status": "RED_CONFIRMED" if proc.returncode == 1 else "OPEN", "exit_code": 0 if proc.returncode == 1 else 1, "pure_files": [p.name for p in parts["pure"]]}
