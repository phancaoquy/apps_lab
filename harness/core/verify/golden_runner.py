"""Stripped-copy child subprocess golden fixture runner (zero oracle leakage)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from harness.checks.runtime_acceptance import compare_golden_data

_CHILD_DRIVER = """
import importlib, json, sys
ep = sys.argv[1]
mod_name, fn_name = ep.split(":", 1)
mod = importlib.import_module(mod_name)
fn = getattr(mod, fn_name)
payload = json.loads(sys.stdin.read() or "{}")
out = fn(payload)
sys.stdout.write(json.dumps(out, sort_keys=True))
""".strip()

_EXPECTED_VAL_RE = re.compile(r"expected\s+.*?\s*!=\s*actual\s+(.*)$")
_MISSING_KEY_RE = re.compile(r"(missing expected key)\s+.*$")


def redact_golden_diff(diff_line: str) -> str:
    """Strip expected oracle values from a compare_golden_data diff string."""
    s = _EXPECTED_VAL_RE.sub(r"mismatch (actual \1)", diff_line)
    return _MISSING_KEY_RE.sub(r"\1", s)


def _copy_stripped_unit(root: Path, unit_rel: str, dst_root: Path) -> None:
    src_unit = (root / unit_rel).resolve()
    dst_unit = dst_root / unit_rel
    dst_unit.parent.mkdir(parents=True, exist_ok=True)

    def _ignore(cur_dir: str, names: list[str]) -> set[str]:
        rel = Path(cur_dir).resolve().relative_to(src_unit).as_posix() if Path(cur_dir).resolve() != src_unit else ""
        ignored = {"__pycache__", ".git", ".harness"}
        if rel == "tests":
            ignored.update({"golden", "ac"})
        return ignored & set(names)

    shutil.copytree(src_unit, dst_unit, ignore=_ignore)
    cur = src_unit.parent
    while cur != root and cur.is_relative_to(root):
        init_f = cur / "__init__.py"
        if init_f.is_file():
            rel_init = init_f.relative_to(root)
            (dst_root / rel_init).write_text(init_f.read_text(encoding="utf-8"), encoding="utf-8")
        cur = cur.parent


def _load_cases(fixture_file: Path) -> list[dict[str, Any]]:
    raw = json.loads(fixture_file.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and isinstance(raw.get("cases"), list):
        return [c for c in raw["cases"] if isinstance(c, dict)]
    if isinstance(raw, list):
        return [c for c in raw if isinstance(c, dict)]
    if isinstance(raw, dict) and "input" in raw and "expected" in raw:
        return [{"case_id": "case_1", "input": raw["input"], "expected": raw["expected"]}]
    raise ValueError(f"Unsupported golden fixture format: {fixture_file}")


def _run_case_subprocess(stripped_root: Path, entrypoint: str, inp: Any) -> Any:
    proc = subprocess.run(
        [sys.executable, "-c", _CHILD_DRIVER, entrypoint],
        cwd=str(stripped_root),
        input=json.dumps(inp),
        env={"PATH": "", "PYTHONPATH": str(stripped_root), "SYSTEMROOT": ""},
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"golden child failed rc={proc.returncode}")
    return json.loads(proc.stdout)


def run_stripped_golden_suite(
    repo_root: Path,
    unit_rel: str,
    ac_contract: dict[str, Any],
) -> dict[str, Any]:
    """Execute all callable_entrypoint golden_fixture ACs in a stripped copy excluding tests/{golden,ac}."""
    root = repo_root.resolve()
    golden_acs = [
        ac for ac in ac_contract.get("acceptance_criteria", [])
        if ac.get("type") == "golden_fixture" and ac.get("callable_entrypoint")
    ]
    if not golden_acs:
        return {"status": "PASS", "datasets_checked": 0, "executed_golden_ac_ids": [], "cell_mismatches": 0}

    checked = 0
    ac_ids: list[str] = []
    with tempfile.TemporaryDirectory(prefix="aadr05_golden_") as tmp:
        stripped = Path(tmp)
        _copy_stripped_unit(root, unit_rel, stripped)
        for ac in golden_acs:
            ac_id = str(ac.get("ac_id") or "AC-GOLDEN")
            fix_path = root / str(ac.get("fixture_path") or "")
            if not fix_path.is_file():
                return {"status": "FAIL", "rule_id": "GOLDEN-MISMATCH", "location": str(ac.get("fixture_path") or unit_rel), "message": f"{ac_id} missing golden fixture file", "datasets_checked": checked, "executed_golden_ac_ids": ac_ids, "cell_mismatches": 1}
            cases = _load_cases(fix_path)
            ep = str(ac["callable_entrypoint"])
            for idx, case in enumerate(cases, start=1):
                cid = str(case.get("case_id") or f"c{idx}")
                try:
                    actual = _run_case_subprocess(stripped, ep, case.get("input"))
                except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
                    return {"status": "FAIL", "rule_id": "GOLDEN-MISMATCH", "location": f"{ac_id}#{cid}", "message": f"{ac_id}#{cid} execution error: {str(exc)[:180]}", "datasets_checked": checked, "executed_golden_ac_ids": ac_ids, "cell_mismatches": 1}
                diffs = [redact_golden_diff(d) for d in compare_golden_data(case.get("expected"), actual)]
                if diffs:
                    return {"status": "FAIL", "rule_id": "GOLDEN-MISMATCH", "location": f"{ac_id}#{cid}", "message": f"{ac_id}#{cid} mismatch: {diffs[0][:180]}", "datasets_checked": checked, "executed_golden_ac_ids": ac_ids, "cell_mismatches": len(diffs)}
            checked += 1
            ac_ids.append(ac_id)
    return {"status": "PASS", "datasets_checked": checked, "executed_golden_ac_ids": ac_ids, "cell_mismatches": 0}
