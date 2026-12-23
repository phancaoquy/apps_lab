"""ba-pipeline AADR-01 stage entrypoint (BA-OQ-001, work_kind diagrams, ac_contract, BA-LOCK-002)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from harness.checks.ba_diagram_gate import (
    DEFAULT_REQUIRED_DIAGRAMS_BY_KIND,
    check_open_questions,
    validate_mermaid_file,
)
from harness.core.plugin_loader import load_module_from_path

SCRIPTS_DIR = Path(__file__).resolve().parent


def _load_sibling(mod_name: str, filename: str) -> Any:
    return load_module_from_path(
        SCRIPTS_DIR / filename,
        mod_name=mod_name,
        contain_within=SCRIPTS_DIR,
        cache=False,
    )


_ac_check = _load_sibling("_ba_ac_contract_check", "ac_contract_check.py")
_lock_mod = _load_sibling("_ba_approval_lock", "approval_lock.py")
validate_ac_contract = _ac_check.validate_ac_contract
verify_approval_lock = _lock_mod.verify_approval_lock


def _check_diagrams(unit: str, spec_dir: Path, root: Path, work_kind: str) -> list[dict[str, Any]]:
    cfg = yaml.safe_load((root / "harness" / "config.yaml").read_text(encoding="utf-8")) or {}
    req_diags = (
        cfg.get("plugins", {})
        .get("ba_pipeline", {})
        .get("required_diagrams_by_kind", DEFAULT_REQUIRED_DIAGRAMS_BY_KIND)
        .get(work_kind, [])
    )
    errors: list[dict[str, Any]] = []
    for diag in req_diags:
        diag_path = spec_dir / str(diag)
        if not diag_path.is_file():
            errors.append(
                {
                    "rule_id": "BA-DIAG-001",
                    "severity": "ERROR",
                    "path": f"docs/02_specs/{unit}/{diag}",
                    "line": 1,
                    "message": f"Required diagram {diag!r} missing for work_kind={work_kind!r}.",
                }
            )
            continue
        for viol in validate_mermaid_file(diag_path, str(diag), root):
            if viol.severity == "ERROR":
                errors.append(viol.to_dict())
    return errors


def run_aadr01(context: dict[str, Any]) -> dict[str, Any]:
    """Execute generic AADR-01 checks deterministically; returns dict with exit_code & violations."""
    root = Path(str(context["repo_root"])).resolve()
    unit = str(context["unit"])
    require_lock = bool(context.get("require_lock", False))
    active_task_id = str(context["active_task_id"]) if context.get("active_task_id") else None

    spec_dir = root / "docs" / "02_specs" / unit
    ac_path = spec_dir / "ac_contract.json"
    if not ac_path.is_file():
        return {
            "passed": False,
            "exit_code": 2,
            "unit": unit,
            "violations": [
                {
                    "rule_id": "BA-SCHEMA-001",
                    "severity": "ERROR",
                    "path": f"docs/02_specs/{unit}/ac_contract.json",
                    "line": 1,
                    "message": "Missing ac_contract.json",
                }
            ],
        }

    violations: list[dict[str, Any]] = [
        v.to_dict() for v in check_open_questions(unit, root) if v.severity == "ERROR"
    ]
    ac_errs = validate_ac_contract(ac_path, root, active_task_id=active_task_id)
    violations.extend(ac_errs)
    if any(v["rule_id"] == "BA-SCHEMA-001" for v in ac_errs):
        return {"passed": False, "exit_code": 2, "unit": unit, "violations": violations}

    contract = json.loads(ac_path.read_text(encoding="utf-8"))
    violations.extend(_check_diagrams(unit, spec_dir, root, str(contract["work_kind"])))

    lock_rc, lock_errs = verify_approval_lock(
        unit,
        root,
        require_lock=require_lock,
        active_task_id=active_task_id,
    )
    violations.extend(lock_errs)
    if violations:
        exit_code = 10 if (lock_rc == 10 and len(violations) == len(lock_errs)) else 1
        return {"passed": False, "exit_code": exit_code, "unit": unit, "violations": violations}
    return {"passed": True, "exit_code": 0, "unit": unit, "violations": []}
