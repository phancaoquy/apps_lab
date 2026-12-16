"""AADR-05:AC-11 ORM golden_fixture stack_entrypoint runner inside stripped temp copy."""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from harness.checks.runtime_acceptance import compare_golden_data

_EXPECTED_VAL_RE = re.compile(r"expected\s+.*?\s*!=\s*actual\s+(.*)$")
_MISSING_KEY_RE = re.compile(r"(missing expected key)\s+.*$")


def _redact(diff_line: str) -> str:
    return _MISSING_KEY_RE.sub(r"\1", _EXPECTED_VAL_RE.sub(r"mismatch (actual \1)", diff_line))


def _copy_stripped(unit_dir: Path, dst_unit: Path) -> None:
    def _ignore(cur_dir: str, names: list[str]) -> set[str]:
        rel = Path(cur_dir).resolve().relative_to(unit_dir.resolve()).as_posix() if Path(cur_dir).resolve() != unit_dir.resolve() else ""
        ignored = {"__pycache__", ".git", ".harness"}
        if rel == "tests":
            ignored.update({"golden", "ac"})
        return ignored & set(names)

    shutil.copytree(unit_dir, dst_unit, ignore=_ignore)


def _load_cases(fix_file: Path) -> list[dict[str, Any]]:
    raw = json.loads(fix_file.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and isinstance(raw.get("cases"), list):
        return [c for c in raw["cases"] if isinstance(c, dict)]
    if isinstance(raw, list):
        return [c for c in raw if isinstance(c, dict)]
    return [{"case_id": "c1", "input": raw.get("input"), "expected": raw.get("expected")}] if isinstance(raw, dict) else []


def run_orm_golden_suite(ctx: dict[str, Any]) -> dict[str, Any]:
    """Execute ORM stack_entrypoint golden_fixture ACs in a stripped temp copy (TEST-GAMING-003 on diff)."""
    root = Path(str(ctx.get("repo_root") or ".")).resolve()
    unit_dir = Path(str(ctx.get("unit_dir") or root))
    contract = ctx.get("ac_contract") or {}
    golden_acs = [ac for ac in contract.get("acceptance_criteria", []) if ac.get("type") == "golden_fixture" and ac.get("stack_entrypoint")]
    if not golden_acs:
        return {"status": "PASS", "exit_code": 0, "datasets_checked": 0, "executed_golden_ac_ids": []}

    orm_runner = ctx.get("orm_golden_runner")
    if orm_runner is None:
        return {"status": "FAIL", "exit_code": 2, "rule_id": "ORM-GOLDEN-RUNNER-ABSENT", "message": "Stage 2 orm_golden_runner required for stack_entrypoint"}

    checked = 0
    ac_ids: list[str] = []
    with tempfile.TemporaryDirectory(prefix="aadr05_orm_g_") as tmp:
        stripped = Path(tmp) / unit_dir.name
        _copy_stripped(unit_dir, stripped)
        for ac in golden_acs:
            ac_id = str(ac.get("ac_id") or "AC-ORM-GOLDEN")
            fix = root / str(ac.get("fixture_path") or "")
            if not fix.is_file():
                return {"status": "FAIL", "exit_code": 1, "rule_id": "TEST-GAMING-003", "location": str(fix), "message": f"{ac_id} missing golden fixture"}
            for idx, case in enumerate(_load_cases(fix), start=1):
                cid = str(case.get("case_id") or f"c{idx}")
                actual = orm_runner(stripped, str(ac["stack_entrypoint"]), case.get("input"))
                diffs = [_redact(d) for d in compare_golden_data(case.get("expected"), actual)]
                if diffs:
                    return {"status": "FAIL", "exit_code": 1, "rule_id": "TEST-GAMING-003", "location": f"{ac_id}#{cid}", "message": f"{ac_id}#{cid} mismatch: {diffs[0][:160]}"}
            checked += 1
            ac_ids.append(ac_id)
    return {"status": "PASS", "exit_code": 0, "datasets_checked": checked, "executed_golden_ac_ids": ac_ids}
