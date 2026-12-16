"""Tests for T-025b AADR-05 odoo-stack DebugRepro, VerifyFull (@odoo/hoot, AC-11, AC-12), VerifyTeardown, VerifyValidate."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_odoo_mod(rel: str, key: str) -> Any:
    p = REPO_ROOT / "harness" / "plugins" / "odoo-stack" / rel
    spec = importlib.util.spec_from_file_location(key, str(p))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_addon(tmp_path: Path, name: str = "sale_ext") -> tuple[Path, Path]:
    root = tmp_path / "repo"
    unit = root / "02_modules" / "custom" / name
    (unit / "models").mkdir(parents=True)
    (unit / "tests" / "golden").mkdir(parents=True)
    (unit / "tests" / "ac").mkdir(parents=True)
    (unit / "static" / "tests").mkdir(parents=True)
    (root / "docs" / "02_specs" / name).mkdir(parents=True)
    (unit / "__manifest__.py").write_text("{'name': 'Sale Ext', 'version': '19.0.1.0.0', 'depends': ['base']}\n", encoding="utf-8")
    return root, unit


def test_ac03_verify_full_hoot_populates_stack_unit_and_teardown(tmp_path: Path) -> None:
    """AADR-05:AC-03: VerifyFull runs @odoo/hoot populating stack_unit and emits full_design probe_profile for owl_scss."""
    runner = _load_odoo_mod("scripts/verify_pkg/runner.py", "_test_vpkg_runner")
    vv = _load_odoo_mod("scripts/verify_validate.py", "_test_vpkg_vv")
    root, unit = _make_addon(tmp_path)
    (unit / "static" / "tests" / "card.test.js").write_text("test('ok', () => {});\n", encoding="utf-8")
    contract = {
        "target_unit": "sale_ext",
        "target_unit_path": "02_modules/custom/sale_ext",
        "ui_probe": {"mode": "single_ui"},
        "acceptance_criteria": [{"ac_id": "AC-01", "type": "stack_unit", "test_node": "static/tests/card.test.js::Card::ok"}],
        "stack_extensions": {"odoo_stack": {"ui_tier": "owl_scss"}},
    }
    artifacts: dict[str, Any] = {}
    res = runner.run_verify_full(
        {
            "repo_root": str(root),
            "target_unit": "sale_ext",
            "task_id": "T-701",
            "ac_contract": contract,
            "verify_full_artifacts": artifacts,
            "hoot_runner": lambda _ctx: {"passed": 1, "failed": 0, "skipped": 0, "errors": 0, "passed_nodes": ["static/tests/card.test.js::Card::ok"]},
        }
    )
    assert res["status"] == "PASS" and res["stack_unit"] == {"passed": 1, "failed": 0, "skipped": 0, "errors": 0}
    assert artifacts["ui_probe_target"]["probe_profile"] == "full_design"
    td = runner.run_verify_teardown({"teardown_handle": artifacts["teardown_handle"]})
    assert td["orphaned_dbs"] == 0

    bad_proof = {
        "quantitative_proof": {"stack_unit": res["stack_unit"], "ui_ux_metrics": {"probe_profile": "smoke"}},
        "stack_extensions": {"odoo_stack": {"ui_tier": "owl_scss", "design_contract_sha256": "sha256:" + "a" * 64}},
    }
    assert vv.run_verify_validate({"repo_root": str(root), "target_unit": "sale_ext", "proof_state": bad_proof, "ac_contract": contract})


def test_ac11_orm_golden_runner_redacts_and_fails_on_mismatch(tmp_path: Path) -> None:
    """AADR-05:AC-11: ORM stack_entrypoint golden_fixture strips blackbox tests and flags TEST-GAMING-003 on mismatch."""
    runner = _load_odoo_mod("scripts/verify_pkg/runner.py", "_test_vpkg_runner")
    root, unit = _make_addon(tmp_path)
    (unit / "tests" / "golden" / "ac05.json").write_text(
        json.dumps({"cases": [{"case_id": "orm1", "input": {"qty": 2}, "expected": {"total": 88888}}]}),
        encoding="utf-8",
    )
    contract = {
        "target_unit": "sale_ext",
        "target_unit_path": "02_modules/custom/sale_ext",
        "ui_probe": {"mode": "backend_only"},
        "acceptance_criteria": [
            {"ac_id": "AC-05", "type": "golden_fixture", "fixture_path": "02_modules/custom/sale_ext/tests/golden/ac05.json", "stack_entrypoint": "sale.ext:compute"}
        ],
        "stack_extensions": {"odoo_stack": {"ui_tier": "none"}},
    }
    res = runner.run_verify_full(
        {
            "repo_root": str(root),
            "target_unit": "sale_ext",
            "ac_contract": contract,
            "verify_full_artifacts": {},
            "orm_golden_runner": lambda stripped, _ep, _inp: (
                {"total": 99} if not (stripped / "tests" / "golden").exists() else {"total": 88888}
            ),
        }
    )
    assert res["status"] == "FAIL" and res["rule_id"] == "TEST-GAMING-003"
    assert "88888" not in json.dumps(res)


def test_ac12_migration_seed_invariant_and_initial_uninstalled(tmp_path: Path) -> None:
    """AADR-05:AC-12: Enforces per-model pre_upgrade_seed.json + post>=pre>=1 + 0 NULLs; initial_uninstalled sets None."""
    mig = _load_odoo_mod("scripts/verify_pkg/migration_check.py", "_test_vpkg_mig")
    root, unit = _make_addon(tmp_path)
    mig_dir = unit / "migrations" / "19.0.2.0.0"
    mig_dir.mkdir(parents=True)
    (mig_dir / "pre-migrate.py").write_text("def migrate(cr, version):\n    pass\n", encoding="utf-8")

    # 1. initial_uninstalled -> migrations_checked: None
    init_res = mig.run_migration_check(
        {
            "repo_root": str(root), "target_unit": "sale_ext", "target_env": "staging",
            "deploy_receipts": [{"receipt_seq": 1, "target_unit": "sale_ext", "target_env": "staging", "status": "ROLLED_BACK", "rollback_target_version": None}],
        }
    )
    assert init_res["status"] == "PASS" and init_res["migrations_checked"] is None

    # 2. major diff missing pre_upgrade_seed.json -> exit 2
    ctx_base = {
        "repo_root": str(root), "target_unit": "sale_ext", "target_env": "staging", "unit_dir": unit,
        "deploy_receipts": [{"receipt_seq": 1, "target_unit": "sale_ext", "target_env": "staging", "status": "DEPLOYED", "deployed_version": "19.0.1.0.0"}],
        "new_version": "19.0.2.0.0",
        "schema_diff": {"is_major": True, "affected_models": ["sale.order"], "new_required_columns": ["sale.order.x_tag"]},
    }
    miss = mig.run_migration_check(ctx_base)
    assert miss["exit_code"] == 2

    # 3. With seed + NULL check failure -> migrations_checked False; with 0 NULLs + post>=pre -> True
    (unit / "tests" / "ac" / "pre_upgrade_seed.json").write_text(json.dumps({"models": {"sale.order": [{"name": "S1"}]}}), encoding="utf-8")
    fail_null = mig.run_migration_check({**ctx_base, "upgrade_runner": lambda _c: {"pre_counts": {"sale.order": 1}, "post_counts": {"sale.order": 1}, "null_counts": {"sale.order.x_tag": 1}}})
    assert fail_null["status"] == "FAIL" and fail_null["migrations_checked"] is False
    ok = mig.run_migration_check({**ctx_base, "upgrade_runner": lambda _c: {"pre_counts": {"sale.order": 1}, "post_counts": {"sale.order": 2}, "null_counts": {"sale.order.x_tag": 0}}})
    assert ok["status"] == "PASS" and ok["migrations_checked"] is True
    assert not any(m.startswith("odoo") or "odoo_stack" in m for m in sys.modules)
