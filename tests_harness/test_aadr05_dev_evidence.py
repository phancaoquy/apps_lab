"""Tests for T-025a AADR-05 dev-pipeline precheck, UI-SEL-001, and Playwright VerifyEvidence."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from harness.core.verify.full_tier import FullOptions
from harness.core.verify.runner import validate_aadr05_proved

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_mod(rel: str, key: str) -> Any:
    p = REPO_ROOT / "harness" / "plugins" / "dev-pipeline" / rel
    spec = importlib.util.spec_from_file_location(key, str(p))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_ac05_ui_sel_001_rejects_positional_selectors() -> None:
    """AADR-05:AC-05: Reject :nth-child, :nth-of-type, and positional XPath [n]; allow semantic selectors."""
    pc = _load_mod("scripts/precheck.py", "_test_dp_precheck")
    bad = pc.check_ui_selectors(["div:nth-child(3)", "//div[2]", "tr:nth-of-type(1)"])
    assert len(bad) == 3 and all(v["rule_id"] == "UI-SEL-001" for v in bad)
    assert pc.check_ui_selectors(["[name='amount']", ".o_demo_header", "//field[@name='partner_id']"]) == []


def test_ac04_backend_only_skips_precheck_and_evidence(tmp_path: Path) -> None:
    """AADR-05:AC-04: backend_only skips precheck and returns null evidence/metrics."""
    ve = _load_mod("scripts/verify_evidence.py", "_test_dp_verify_evidence")
    res = ve.run_verify_evidence(
        {
            "repo_root": str(tmp_path),
            "task_id": "T-601",
            "target_unit": "calc_unit",
            "ac_contract": {"ui_probe": {"mode": "backend_only"}, "acceptance_criteria": []},
        }
    )
    assert res["status"] == "PASS" and res["exit_code"] == 0
    assert res["precheck_passed"] is None and res["evidence_dir"] is None and res["media_sha256"] is None and res["ui_ux_metrics"] is None


def test_ac07_ac10_full_design_and_smoke_profiles_with_warn_telemetry(tmp_path: Path) -> None:
    """AADR-05:AC-07/AC-10: smoke leaves CLS/WCAG null; full_design enforces CLS<=0.1/WCAG=0 and keeps scroll/pixel WARN-only."""
    ve = _load_mod("scripts/verify_evidence.py", "_test_dp_verify_evidence")
    contract_smoke = {
        "ui_probe": {"mode": "single_ui", "entry_target": "/web"},
        "acceptance_criteria": [{"ac_id": "AC-01", "type": "ui_quantitative", "selector": ".o_calc_card"}],
    }

    def _smoke_runner(_ctx: dict[str, Any]) -> dict[str, Any]:
        return {"console_errors": 0, "rpc_tracebacks": 0, "zero_horizontal_overflow": True}

    ok_smoke = ve.run_verify_evidence(
        {
            "repo_root": str(tmp_path), "task_id": "T-602", "target_unit": "ui_mod",
            "ac_contract": contract_smoke,
            "ui_probe_target": {"probe_profile": "smoke", "base_url": "http://127.0.0.1:8069", "target_url": "/web"},
            "reachability_fn": lambda _url: True, "probe_runner": _smoke_runner,
        }
    )
    assert ok_smoke["status"] == "PASS" and ok_smoke["precheck_passed"] is True
    assert (tmp_path / ".harness" / "evidence" / "T-602" / "AC-01.png").is_file()
    sm_m = ok_smoke["ui_ux_metrics"]
    assert sm_m["probe_profile"] == "smoke" and sm_m["measured_cls"] is None and sm_m["wcag_violations_serious_critical"] is None

    def _bad_cls(_ctx: dict[str, Any]) -> dict[str, Any]:
        return {"console_errors": 0, "rpc_tracebacks": 0, "zero_horizontal_overflow": True, "wcag_violations_serious_critical": 0, "token_mismatches": 0, "measured_cls": 0.25}

    fail_fd = ve.run_verify_evidence(
        {
            "repo_root": str(tmp_path), "task_id": "T-603", "target_unit": "ui_mod",
            "ac_contract": contract_smoke,
            "ui_probe_target": {"probe_profile": "full_design", "base_url": "http://127.0.0.1:8069", "target_url": "/web"},
            "reachability_fn": lambda _url: True, "probe_runner": _bad_cls,
        }
    )
    assert fail_fd["status"] == "FAIL" and fail_fd["exit_code"] == 1

    def _warn_only(_ctx: dict[str, Any]) -> dict[str, Any]:
        return {"console_errors": 0, "rpc_tracebacks": 0, "zero_horizontal_overflow": True, "wcag_violations_serious_critical": 0, "token_mismatches": 0, "measured_cls": 0.04, "p95_scroll_frame_ms": 34.5, "pixel_diff_pct": 2.4}

    ok_fd = ve.run_verify_evidence(
        {
            "repo_root": str(tmp_path), "task_id": "T-604", "target_unit": "ui_mod",
            "ac_contract": contract_smoke,
            "ui_probe_target": {"probe_profile": "full_design", "base_url": "http://127.0.0.1:8069", "target_url": "/web"},
            "reachability_fn": lambda _url: True, "probe_runner": _warn_only,
        }
    )
    assert ok_fd["status"] == "PASS" and ok_fd["ui_ux_metrics"]["telemetry_warn_only"]["p95_scroll_frame_ms"] == 34.5
    assert callable(FullOptions) and callable(validate_aadr05_proved)
