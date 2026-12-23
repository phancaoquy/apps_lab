"""dev-pipeline PLUG-004 precheck() and UI-SEL-001 semantic selector validation."""

from __future__ import annotations

import http.client
import re
from typing import Any
from urllib.parse import urlsplit

_POS_CSS_RE = re.compile(r":nth-(?:child|of-type)\s*\(", re.IGNORECASE)
_POS_XPATH_RE = re.compile(r"\[\s*\d+\s*\]")


def _extract_selectors(contract: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for ac in contract.get("acceptance_criteria", []):
        for key in ("selector", "ui_selector"):
            if ac.get(key):
                found.append(str(ac[key]))
        for key in ("selectors", "ui_selectors"):
            for s in ac.get(key) or []:
                found.append(str(s))
    return found


def check_ui_selectors(selectors: list[str]) -> list[dict[str, str]]:
    """Enforce UI-SEL-001: reject :nth-child, :nth-of-type, and positional XPath [n]."""
    viols: list[dict[str, str]] = []
    for sel in selectors:
        if _POS_CSS_RE.search(sel) or _POS_XPATH_RE.search(sel):
            viols.append({"rule_id": "UI-SEL-001", "selector": sel, "message": f"Positional selector forbidden: {sel}"})
    return viols


def _http_reachable(url: str) -> bool:
    """Fail closed: only an HTTP 200 on an http(s) URL with a hostname counts as reachable."""
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if parsed.scheme not in {"http", "https"} or not host:
            return False
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        return False
    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    conn = conn_cls(host, port, timeout=5)
    try:
        conn.request("GET", (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else ""))
        return conn.getresponse().status == 200
    except (http.client.HTTPException, OSError, ValueError):
        return False
    finally:
        conn.close()


def run_precheck(ctx: dict[str, Any]) -> dict[str, Any]:
    """Run PLUG-004 precheck before UI Playwright probing; skip cleanly on backend_only."""
    contract = ctx.get("ac_contract") or {}
    ui_probe = contract.get("ui_probe") or {}
    ui_mode = str(ui_probe.get("mode") or "backend_only")
    if ui_mode == "backend_only":
        return {"status": "SKIP", "exit_code": 0, "precheck_passed": None}

    sel_viols = check_ui_selectors(_extract_selectors(contract))
    if sel_viols:
        return {"status": "FAIL", "exit_code": 1, "precheck_passed": False, "rule_id": "UI-SEL-001", "message": sel_viols[0]["message"], "violations": sel_viols}

    target = ctx.get("ui_probe_target") or {}
    base_url = str(target.get("base_url") or "")
    entry = str(target.get("target_url") or ui_probe.get("entry_target") or "/")
    probe_url = entry if entry.startswith("http") else (f"{base_url.rstrip('/')}/{entry.lstrip('/')}" if base_url else "")
    reach_fn = ctx.get("reachability_fn") or _http_reachable
    if probe_url and not bool(reach_fn(probe_url)):
        return {"status": "FAIL", "exit_code": 1, "precheck_passed": False, "rule_id": "PRECHECK-UNREACHABLE", "message": f"UI target unreachable: {probe_url}"}
    return {"status": "PASS", "exit_code": 0, "precheck_passed": True}
