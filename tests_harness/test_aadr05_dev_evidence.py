"""Tests for T-025a AADR-05 dev-pipeline precheck, UI-SEL-001, and Playwright VerifyEvidence."""

from __future__ import annotations

import importlib.util
import struct
import zlib
from pathlib import Path
from typing import Any

from harness.core.verify.full_tier import FullOptions
from harness.core.verify.runner import validate_aadr05_proved

REPO_ROOT = Path(__file__).resolve().parents[1]


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def _valid_png() -> bytes:
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _valid_webm() -> bytes:
    return b"\x1a\x45\xdf\xa3" + b"\x01\x00\x00\x00\x00\x00\x00\x1f" + b"\x42\x86\x81\x01" * 4


def _write_media(ctx: dict[str, Any], *, webm: bool = False) -> list[str]:
    ev = Path(str(ctx["repo_root"])) / ".harness" / "evidence" / str(ctx["task_id"])
    ev.mkdir(parents=True, exist_ok=True)
    png = ev / "AC-01.png"
    png.write_bytes(_valid_png())
    out = [png.as_posix()]
    if webm:
        vid = ev / "AC-01.webm"
        vid.write_bytes(_valid_webm())
        out.append(vid.as_posix())
    return out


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
        return {"screenshots": _write_media(_ctx), "console_errors": 0, "rpc_tracebacks": 0, "zero_horizontal_overflow": True}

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
        return {"screenshots": _write_media(_ctx), "console_errors": 0, "rpc_tracebacks": 0, "zero_horizontal_overflow": True, "wcag_violations_serious_critical": 0, "token_mismatches": 0, "measured_cls": 0.25}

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
        return {"screenshots": _write_media(_ctx), "console_errors": 0, "rpc_tracebacks": 0, "zero_horizontal_overflow": True, "wcag_violations_serious_critical": 0, "token_mismatches": 0, "measured_cls": 0.04, "p95_scroll_frame_ms": 34.5, "pixel_diff_pct": 2.4}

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


def _ui_ctx(tmp_path: Path, task: str, runner: Any, mode: str = "single_ui") -> dict[str, Any]:
    return {
        "repo_root": str(tmp_path), "task_id": task, "target_unit": "ui_mod",
        "ac_contract": {"ui_probe": {"mode": mode, "entry_target": "/web"}, "acceptance_criteria": [{"ac_id": "AC-01", "type": "ui_quantitative", "selector": ".o_calc_card"}]},
        "ui_probe_target": {"probe_profile": "smoke", "base_url": "http://127.0.0.1:8069", "target_url": "/web"},
        "reachability_fn": lambda _url: True, "probe_runner": runner,
    }


def _metrics() -> dict[str, Any]:
    return {"console_errors": 0, "rpc_tracebacks": 0, "zero_horizontal_overflow": True}


def test_stub_png_and_missing_screenshots_fail_ui_evidence_missing(tmp_path: Path) -> None:
    """Empty/8-byte stub PNGs and absent screenshots fail closed with UI-EVIDENCE-MISSING."""
    ve = _load_mod("scripts/verify_evidence.py", "_test_dp_verify_evidence")

    def _stub(ctx: dict[str, Any]) -> dict[str, Any]:
        paths = _write_media(ctx)
        Path(paths[0]).write_bytes(b"\x89PNG\r\n\x1a\n")
        return {"screenshots": paths, **_metrics()}

    def _empty(ctx: dict[str, Any]) -> dict[str, Any]:
        paths = _write_media(ctx)
        Path(paths[0]).write_bytes(b"")
        return {"screenshots": paths, **_metrics()}

    for task, runner in (("T-610", _stub), ("T-611", _empty), ("T-612", lambda _c: _metrics())):
        res = ve.run_verify_evidence(_ui_ctx(tmp_path, task, runner))
        assert res["status"] == "FAIL" and res["rule_id"] == "UI-EVIDENCE-MISSING", task


def test_stub_webm_fails_and_valid_webm_passes_for_full_flow(tmp_path: Path) -> None:
    """full_flow needs a real EBML .webm; the 4-byte WEBM stub is rejected."""
    ve = _load_mod("scripts/verify_evidence.py", "_test_dp_verify_evidence")

    def _stub_webm(ctx: dict[str, Any]) -> dict[str, Any]:
        paths = _write_media(ctx, webm=True)
        Path(paths[1]).write_bytes(b"WEBM")
        return {"screenshots": paths, **_metrics()}

    def _png_only(ctx: dict[str, Any]) -> dict[str, Any]:
        return {"screenshots": _write_media(ctx), **_metrics()}

    def _good(ctx: dict[str, Any]) -> dict[str, Any]:
        return {"screenshots": _write_media(ctx, webm=True), **_metrics()}

    for task, runner in (("T-620", _stub_webm), ("T-621", _png_only)):
        res = ve.run_verify_evidence(_ui_ctx(tmp_path, task, runner, "full_flow"))
        assert res["status"] == "FAIL" and res["rule_id"] == "UI-EVIDENCE-MISSING", task
    ok = ve.run_verify_evidence(_ui_ctx(tmp_path, "T-622", _good, "full_flow"))
    assert ok["status"] == "PASS" and ok["media_sha256"].startswith("sha256:")


def test_missing_rpc_tracebacks_metric_fails_closed(tmp_path: Path) -> None:
    """A probe that omits rpc_tracebacks (or other runtime metrics) fails with UI-PROBE-FAIL."""
    ve = _load_mod("scripts/verify_evidence.py", "_test_dp_verify_evidence")
    for i, key in enumerate(("rpc_tracebacks", "console_errors", "zero_horizontal_overflow")):

        def _runner(ctx: dict[str, Any], _k: str = key) -> dict[str, Any]:
            raw = {"screenshots": _write_media(ctx), **_metrics()}
            raw.pop(_k)
            return raw

        res = ve.run_verify_evidence(_ui_ctx(tmp_path, f"T-63{i}", _runner))
        assert res["status"] == "FAIL" and res["rule_id"] == "UI-PROBE-FAIL" and key in res["message"]

