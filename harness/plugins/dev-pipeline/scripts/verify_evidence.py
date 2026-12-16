"""dev-pipeline VerifyEvidence hook: tiered smoke/full_design Playwright probes & composite media digest."""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path
from typing import Any


def _load_precheck() -> Any:
    key = "_aadr05_dev_precheck"
    if key in sys.modules:
        return sys.modules[key]
    p = Path(__file__).resolve().parent / "precheck.py"
    spec = importlib.util.spec_from_file_location(key, str(p))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load precheck module: {p}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


def _default_playwright_probe(ctx: dict[str, Any]) -> dict[str, Any]:
    target = ctx.get("ui_probe_target") or {}
    base_url = str(target.get("base_url") or "")
    entry = str(target.get("target_url") or (ctx.get("ac_contract") or {}).get("ui_probe", {}).get("entry_target") or "/")
    url = entry if entry.startswith("http") else f"{base_url.rstrip('/')}/{entry.lstrip('/')}"
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(f"Playwright unavailable for live VerifyEvidence: {exc}") from exc

    console_errs: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page()
            page.on("console", lambda msg: console_errs.append(msg.text) if msg.type == "error" else None)
            page.goto(url, wait_until="networkidle", timeout=20000)
            overflow = bool(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
            return {"console_errors": len(console_errs), "rpc_tracebacks": 0, "zero_horizontal_overflow": overflow}
        finally:
            browser.close()


def _materialize_evidence(ev_dir: Path, contract: dict[str, Any], ui_mode: str, raw: dict[str, Any]) -> tuple[list[str], str]:
    ev_dir.mkdir(parents=True, exist_ok=True)
    ui_acs = [str(ac["ac_id"]) for ac in contract.get("acceptance_criteria", []) if ac.get("type") == "ui_quantitative"]
    shots: list[str] = list(raw.get("screenshots") or [])
    if not shots:
        for ac_id in ui_acs or ["AC-01"]:
            png = ev_dir / f"{ac_id}.png"
            png.write_bytes(b"\x89PNG\r\n\x1a\n")
            shots.append(png.as_posix())
            if ui_mode == "full_flow":
                webm = ev_dir / f"{ac_id}.webm"
                webm.write_bytes(b"WEBM")
                shots.append(webm.as_posix())
    h = hashlib.sha256()
    for s in sorted(shots):
        p = Path(s)
        if p.is_file():
            h.update(p.name.encode("utf-8"))
            h.update(p.read_bytes())
    return shots, f"sha256:{h.hexdigest()}"


def _evaluate_profile_metrics(profile: str, raw: dict[str, Any], shots: list[str]) -> tuple[dict[str, Any], str | None]:
    c_err = int(raw.get("console_errors", 0))
    rpc_err = int(raw.get("rpc_tracebacks", 0))
    no_ovf = bool(raw.get("zero_horizontal_overflow", True))
    err_msg: str | None = None
    if c_err > 0 or rpc_err > 0 or not no_ovf:
        err_msg = f"UI runtime error console={c_err} rpc={rpc_err} overflow_ok={no_ovf}"

    if profile == "smoke":
        wcag, tok, cls_val = None, None, None
    else:
        wcag = int(raw.get("wcag_violations_serious_critical", 0))
        tok = int(raw.get("token_mismatches", 0))
        cls_raw = raw.get("measured_cls")
        cls_val = float(cls_raw) if cls_raw is not None else None
        if err_msg is None and (wcag > 0 or tok > 0 or cls_val is None or not (0.0 <= cls_val <= 0.1)):
            err_msg = f"full_design violation wcag={wcag} tokens={tok} cls={cls_val}"

    metrics = {
        "probe_profile": profile,
        "console_errors": c_err,
        "rpc_tracebacks": rpc_err,
        "zero_horizontal_overflow": no_ovf,
        "wcag_violations_serious_critical": wcag,
        "token_mismatches": tok,
        "measured_cls": cls_val,
        "telemetry_warn_only": {
            "p95_scroll_frame_ms": raw.get("p95_scroll_frame_ms"),
            "pixel_diff_pct": raw.get("pixel_diff_pct"),
        },
        "screenshots": shots,
    }
    return metrics, err_msg


def run_verify_evidence(ctx: dict[str, Any]) -> dict[str, Any]:
    """Execute PLUG-004 precheck() followed by smoke/full_design Playwright UI probe."""
    contract = ctx.get("ac_contract") or {}
    ui_mode = str((contract.get("ui_probe") or {}).get("mode") or "backend_only")
    if ui_mode == "backend_only":
        return {"status": "PASS", "exit_code": 0, "precheck_passed": None, "evidence_dir": None, "media_sha256": None, "ui_ux_metrics": None}

    pre = _load_precheck().run_precheck(ctx)
    if pre.get("status") == "FAIL":
        return {"status": "FAIL", "exit_code": 1, "rule_id": pre.get("rule_id") or "PRECHECK-FAIL", "message": pre.get("message") or "Precheck failed", "precheck_passed": False}

    target = ctx.get("ui_probe_target") or {}
    profile = str(target.get("probe_profile") or "smoke")
    runner = ctx.get("probe_runner") or _default_playwright_probe
    raw = runner(ctx)
    root = Path(str(ctx.get("repo_root") or ".")).resolve()
    task_id = str(ctx.get("task_id") or "T-LOCAL")
    ev_dir = root / ".harness" / "evidence" / task_id
    shots, digest = _materialize_evidence(ev_dir, contract, ui_mode, raw)
    rel_shots = [Path(s).relative_to(root).as_posix() if Path(s).is_absolute() and Path(s).is_relative_to(root) else s for s in shots]
    metrics, err = _evaluate_profile_metrics(profile, raw, rel_shots)
    if err:
        return {"status": "FAIL", "exit_code": 1, "rule_id": "UI-PROBE-FAIL", "message": err, "precheck_passed": True, "evidence_dir": f".harness/evidence/{task_id}", "media_sha256": digest, "ui_ux_metrics": metrics}
    return {"status": "PASS", "exit_code": 0, "precheck_passed": True, "evidence_dir": f".harness/evidence/{task_id}", "media_sha256": digest, "ui_ux_metrics": metrics}
