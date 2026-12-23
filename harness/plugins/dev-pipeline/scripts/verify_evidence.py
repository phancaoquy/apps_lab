"""dev-pipeline VerifyEvidence hook: tiered smoke/full_design Playwright probes & composite media digest."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from harness.core.plugin_loader import load_module_from_path

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_WEBM_MAGIC = b"\x1a\x45\xdf\xa3"
_RPC_URL_MARKERS = ("/web/dataset/", "/jsonrpc")


class EvidenceError(ValueError):
    """Raised when UI evidence media is missing, stubbed, or structurally invalid."""


def _load_precheck() -> Any:
    p = Path(__file__).resolve().parent / "precheck.py"
    return load_module_from_path(
        p,
        mod_name="_aadr05_dev_precheck",
        contain_within=p.parent,
        cache=True,
    )


def _is_rpc_error_response(resp: Any) -> bool:
    status = int(resp.status)
    if status >= 500:
        return True
    if not any(m in str(resp.url) for m in _RPC_URL_MARKERS):
        return False
    try:
        body = resp.json()
    except Exception:  # noqa: BLE001 - non-JSON bodies are not JSON-RPC errors
        return False
    return isinstance(body, dict) and bool(body.get("error") or body.get("traceback"))


def _ui_ac_ids(contract: dict[str, Any]) -> list[str]:
    ids = [str(ac["ac_id"]) for ac in contract.get("acceptance_criteria", []) if ac.get("type") == "ui_quantitative"]
    return ids or ["AC-01"]


def _default_playwright_probe(ctx: dict[str, Any]) -> dict[str, Any]:
    target = ctx.get("ui_probe_target") or {}
    contract = ctx.get("ac_contract") or {}
    base_url = str(target.get("base_url") or "")
    entry = str(target.get("target_url") or (contract.get("ui_probe") or {}).get("entry_target") or "/")
    url = entry if entry.startswith("http") else f"{base_url.rstrip('/')}/{entry.lstrip('/')}"
    ui_mode = str((contract.get("ui_probe") or {}).get("mode") or "backend_only")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(f"Playwright unavailable for live VerifyEvidence: {exc}") from exc

    root = Path(str(ctx.get("repo_root") or ".")).resolve()
    ev_dir = root / ".harness" / "evidence" / str(ctx.get("task_id") or "T-LOCAL")
    ev_dir.mkdir(parents=True, exist_ok=True)
    console_errs: list[str] = []
    page_errs: list[str] = []
    rpc_errs: list[int] = []
    shots: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            ctx_kwargs: dict[str, Any] = {"record_video_dir": str(ev_dir)} if ui_mode == "full_flow" else {}
            context = browser.new_context(**ctx_kwargs)
            page = context.new_page()
            page.on("console", lambda msg: console_errs.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda exc: page_errs.append(str(exc)))
            page.on("response", lambda resp: rpc_errs.append(1) if _is_rpc_error_response(resp) else None)
            page.goto(url, wait_until="networkidle", timeout=20000)
            overflow = bool(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
            for ac_id in _ui_ac_ids(contract):
                png = ev_dir / f"{ac_id}.png"
                page.screenshot(path=str(png), full_page=True)
                shots.append(png.as_posix())
            video = page.video
            context.close()  # flushes the .webm to disk
            if video is not None:
                shots.append(Path(video.path()).as_posix())
            return {
                "screenshots": shots,
                "console_errors": len(console_errs) + len(page_errs),
                "rpc_tracebacks": len(rpc_errs),
                "zero_horizontal_overflow": overflow,
            }
        finally:
            browser.close()


def _validate_media_file(path: Path) -> str:
    """Return the media kind ('png' or 'webm') or raise EvidenceError for missing/stub/invalid files."""
    if not path.is_file():
        raise EvidenceError(f"Evidence file missing: {path.name}")
    data = path.read_bytes()
    suffix = path.suffix.lower()
    if suffix == ".png":
        if not (data.startswith(_PNG_MAGIC) and len(data) > 24 and b"IHDR" in data[:32]):
            raise EvidenceError(f"Invalid or stub PNG evidence: {path.name} ({len(data)} bytes)")
        return "png"
    if suffix == ".webm":
        if not (data.startswith(_WEBM_MAGIC) and len(data) > 16):
            raise EvidenceError(f"Invalid or stub WEBM evidence: {path.name} ({len(data)} bytes)")
        return "webm"
    raise EvidenceError(f"Unsupported evidence media type: {path.name}")


def _materialize_evidence(ev_dir: Path, contract: dict[str, Any], ui_mode: str, raw: dict[str, Any]) -> tuple[list[str], str]:
    """Validate probe-produced media (no fabrication) and return (shots, composite sha256 digest)."""
    ev_dir.mkdir(parents=True, exist_ok=True)
    shots: list[str] = [str(s) for s in (raw.get("screenshots") or [])]
    if not shots:
        raise EvidenceError("Probe returned no screenshots; evidence is mandatory for UI modes")
    base = ev_dir.parents[2] if len(ev_dir.parents) > 2 else ev_dir
    kinds: list[str] = []
    h = hashlib.sha256()
    resolved: list[Path] = []
    for s in shots:
        p = Path(s)
        resolved.append(p if p.is_absolute() else base / p)
    for p in resolved:
        kinds.append(_validate_media_file(p))
    if "png" not in kinds:
        raise EvidenceError("No valid PNG screenshot among evidence files")
    if ui_mode == "full_flow" and "webm" not in kinds:
        raise EvidenceError("full_flow requires at least one valid .webm recording")
    for p in sorted(resolved, key=lambda x: x.name):
        h.update(p.name.encode("utf-8"))
        h.update(p.read_bytes())
    return shots, f"sha256:{h.hexdigest()}"


def _evaluate_profile_metrics(profile: str, raw: dict[str, Any], shots: list[str]) -> tuple[dict[str, Any], str | None]:
    missing = [k for k in ("console_errors", "rpc_tracebacks", "zero_horizontal_overflow") if raw.get(k) is None]
    c_err = int(raw.get("console_errors") or 0)
    rpc_err = int(raw.get("rpc_tracebacks") or 0)
    ovf_raw = raw.get("zero_horizontal_overflow")
    no_ovf = bool(ovf_raw) if ovf_raw is not None else False
    err_msg: str | None = None
    if missing:
        err_msg = f"UI probe metrics missing (fail closed): {', '.join(missing)}"
    elif c_err > 0 or rpc_err > 0 or not no_ovf:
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
        "console_errors": None if raw.get("console_errors") is None else c_err,
        "rpc_tracebacks": None if raw.get("rpc_tracebacks") is None else rpc_err,
        "zero_horizontal_overflow": None if ovf_raw is None else no_ovf,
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
    try:
        shots, digest = _materialize_evidence(ev_dir, contract, ui_mode, raw)
    except EvidenceError as exc:
        return {"status": "FAIL", "exit_code": 1, "rule_id": "UI-EVIDENCE-MISSING", "message": str(exc), "precheck_passed": True, "evidence_dir": f".harness/evidence/{task_id}", "media_sha256": None, "ui_ux_metrics": None}
    rel_shots = [Path(s).relative_to(root).as_posix() if Path(s).is_absolute() and Path(s).is_relative_to(root) else s for s in shots]
    metrics, err = _evaluate_profile_metrics(profile, raw, rel_shots)
    if err:
        return {"status": "FAIL", "exit_code": 1, "rule_id": "UI-PROBE-FAIL", "message": err, "precheck_passed": True, "evidence_dir": f".harness/evidence/{task_id}", "media_sha256": digest, "ui_ux_metrics": metrics}
    return {"status": "PASS", "exit_code": 0, "precheck_passed": True, "evidence_dir": f".harness/evidence/{task_id}", "media_sha256": digest, "ui_ux_metrics": metrics}
