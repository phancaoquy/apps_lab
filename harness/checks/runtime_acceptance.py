"""Stage 2 runtime acceptance helpers: golden-fixture diffs and CDP smoke."""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from harness.checks.odoo19_structural import Violation

XML_ID_RE = re.compile(r"^[a-z0-9_]+\.[A-Za-z0-9_]+$")


@dataclass(frozen=True)
class CdpSmokeOptions:
    """Configuration options for CDP feature-map smoke execution."""

    odoo_url: str = "http://127.0.0.1:8069"
    db_name: str = "odoo_test"
    login: str = "admin"
    password: str = ""
    chrome_port: int = 9222
    out_dir: Path | None = None
    timeout_sec: int = 30


def _compare_dicts(
    expected: dict[str, Any], actual: dict[str, Any], path: str
) -> list[str]:
    diffs: list[str] = []
    for key in sorted(set(expected) | set(actual)):
        child = f"{path}.{key}"
        if key not in expected:
            diffs.append(f"{child}: unexpected extra key {actual[key]!r}")
        elif key not in actual:
            diffs.append(f"{child}: missing expected key {expected[key]!r}")
        else:
            diffs.extend(compare_golden_data(expected[key], actual[key], child))
    return diffs


def _compare_lists(expected: list[Any], actual: list[Any], path: str) -> list[str]:
    diffs: list[str] = []
    if len(expected) != len(actual):
        diffs.append(
            f"{path}: list length expected {len(expected)} != actual {len(actual)}"
        )
    for idx, (exp_item, act_item) in enumerate(zip(expected, actual, strict=False)):
        diffs.extend(compare_golden_data(exp_item, act_item, f"{path}[{idx}]"))
    return diffs


def compare_golden_data(expected: Any, actual: Any, path: str = "$") -> list[str]:
    """Compare expected vs actual JSON structures and return pinpoint diffs."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        return _compare_dicts(expected, actual, path)
    if isinstance(expected, list) and isinstance(actual, list):
        return _compare_lists(expected, actual, path)
    if isinstance(expected, bool) or isinstance(actual, bool):
        if type(expected) is not type(actual) or expected != actual:
            return [f"{path}: expected {expected!r} != actual {actual!r}"]
        return []
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        if expected != actual:
            return [f"{path}: expected {expected!r} != actual {actual!r}"]
        return []
    if type(expected) is not type(actual) or expected != actual:
        return [f"{path}: expected {expected!r} != actual {actual!r}"]
    return []


def compare_golden_json_files(expected_path: Path, actual_path: Path) -> list[str]:
    """Load two JSON files and return pinpoint differences between them."""
    if not expected_path.is_file():
        return [f"$: missing expected fixture file {expected_path}"]
    if not actual_path.is_file():
        return [f"$: missing actual output file {actual_path}"]
    try:
        expected = json.loads(expected_path.read_text(encoding="utf-8"))
        actual = json.loads(actual_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"$: unable to parse JSON fixture/output: {exc}"]
    return compare_golden_data(expected, actual, "$")


def _validate_route(route: object, idx: int, rel: str) -> list[Violation]:
    if not isinstance(route, dict):
        return [
            Violation(
                "ACCEPT-MAP-001",
                "ERROR",
                rel,
                1,
                f"Route[{idx}] must be a JSON object.",
            )
        ]
    action_id = str(route.get("action_xml_id", "")).strip()
    selector = str(route.get("expected_selector", "")).strip()
    violations: list[Violation] = []
    if not XML_ID_RE.match(action_id):
        violations.append(
            Violation(
                rule_id="ACCEPT-MAP-001",
                severity="ERROR",
                path=rel,
                line=1,
                message=(
                    f"Route[{idx}] has invalid action_xml_id {action_id!r}; "
                    "expected '<module>.<xml_id>'."
                ),
            )
        )
    if not selector:
        violations.append(
            Violation(
                rule_id="ACCEPT-MAP-001",
                severity="ERROR",
                path=rel,
                line=1,
                message=f"Route[{idx}] is missing non-empty 'expected_selector'.",
            )
        )
    return violations


def validate_feature_map(feature_map_path: Path) -> list[Violation]:
    """Validate canonical xml_id feature_map.json schema for CDP smoke checks."""
    rel = feature_map_path.as_posix()
    if not feature_map_path.is_file():
        return [
            Violation("ACCEPT-MAP-001", "ERROR", rel, 1, "Feature map JSON not found.")
        ]
    try:
        data = json.loads(feature_map_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [Violation("ACCEPT-MAP-001", "ERROR", rel, 1, f"Invalid JSON: {exc}")]

    if not isinstance(data, dict) or not str(data.get("module", "")).strip():
        return [
            Violation(
                "ACCEPT-MAP-001",
                "ERROR",
                rel,
                1,
                "Feature map requires non-empty 'module'.",
            )
        ]
    routes = data.get("routes")
    if not isinstance(routes, list) or not routes:
        return [
            Violation(
                "ACCEPT-MAP-001",
                "ERROR",
                rel,
                1,
                "Feature map requires non-empty 'routes' list.",
            )
        ]
    violations: list[Violation] = []
    for idx, route in enumerate(routes):
        violations.extend(_validate_route(route, idx, rel))
    return violations


def _http_request(
    base_url: str,
    path: str,
    body: bytes | None = None,
    cookie: str | None = None,
) -> tuple[int, dict[str, str], bytes]:
    parsed = urlsplit(base_url)
    conn_cls = (
        http.client.HTTPSConnection
        if parsed.scheme == "https"
        else http.client.HTTPConnection
    )
    headers: dict[str, str] = {}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if cookie:
        headers["Cookie"] = f"session_id={cookie}"
    conn = conn_cls(parsed.hostname or "127.0.0.1", port=parsed.port, timeout=15)
    try:
        method = "POST" if body is not None else "GET"
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        raw_headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, raw_headers, resp.read()
    finally:
        conn.close()


def _extract_session_cookie(set_cookie: str) -> str | None:
    match = re.search(r"\bsession_id=([^;]+)", set_cookie)
    return match.group(1) if match else None


def _jsonrpc_call(
    base_url: str,
    path: str,
    params: dict[str, Any],
    cookie: str | None = None,
) -> tuple[Any, str | None]:
    body_obj = {"jsonrpc": "2.0", "method": "call", "params": params, "id": 1}
    payload = json.dumps(body_obj).encode("utf-8")
    status, headers, raw = _http_request(base_url, path, body=payload, cookie=cookie)
    if status >= 400:
        raise RuntimeError(f"HTTP {status} from Odoo JSON-RPC {path}")
    data = json.loads(raw.decode("utf-8"))
    if "error" in data:
        raise RuntimeError(f"JSON-RPC error on {path}: {data['error']}")
    return data.get("result"), _extract_session_cookie(headers.get("set-cookie", ""))


def _cdp_websocket_url(chrome_port: int) -> str:
    status, _, raw = _http_request(f"http://127.0.0.1:{chrome_port}", "/json")
    if status >= 400:
        raise RuntimeError(f"Chrome DevTools HTTP {status} on port {chrome_port}")
    targets = json.loads(raw.decode("utf-8"))
    for target in targets:
        if target.get("type") == "page" and target.get("webSocketDebuggerUrl"):
            return str(target["webSocketDebuggerUrl"])
    raise RuntimeError(f"No CDP page target found on port {chrome_port}")


class _CdpClient:
    def __init__(self, ws_url: str) -> None:
        import websocket

        self._ws = websocket.create_connection(ws_url, timeout=15)
        self._msg_id = 0
        self.console_errors: list[dict[str, Any]] = []
        self.exceptions: list[dict[str, Any]] = []
        self.network_failures: list[dict[str, Any]] = []

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._msg_id += 1
        cid = self._msg_id
        self._ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
        while True:
            evt = json.loads(self._ws.recv())
            if evt.get("id") == cid:
                if "error" in evt:
                    raise RuntimeError(f"CDP {method} failed: {evt['error']}")
                return dict(evt.get("result", {}))
            self._record_event(evt)

    def _record_event(self, evt: dict[str, Any]) -> None:
        method = evt.get("method")
        params = evt.get("params", {})
        if (
            method == "Log.entryAdded"
            and params.get("entry", {}).get("level") == "error"
        ):
            self.console_errors.append(params["entry"])
        elif method == "Runtime.consoleAPICalled" and params.get("type") == "error":
            self.console_errors.append(params)
        elif method == "Runtime.exceptionThrown":
            self.exceptions.append(params)
        elif method == "Network.responseReceived":
            resp = params.get("response", {})
            if int(resp.get("status", 200)) >= 400:
                self.network_failures.append(
                    {"url": resp.get("url"), "status": resp.get("status")}
                )

    def close(self) -> None:
        self._ws.close()


def _resolve_route_url(
    opts: CdpSmokeOptions, cookie: str, route: dict[str, Any]
) -> str:
    mod, xml_name = str(route["action_xml_id"]).split(".", 1)
    records, _ = _jsonrpc_call(
        opts.odoo_url,
        "/web/dataset/call_kw/ir.model.data/search_read",
        {
            "model": "ir.model.data",
            "method": "search_read",
            "args": [[["module", "=", mod], ["name", "=", xml_name]]],
            "kwargs": {"fields": ["res_id"]},
        },
        cookie=cookie,
    )
    if not records:
        raise RuntimeError(f"Missing ir.model.data for {route['action_xml_id']!r}")
    return f"{opts.odoo_url.rstrip('/')}/odoo/action-{records[0]['res_id']}"


def run_cdp_smoke(feature_map_path: Path, opts: CdpSmokeOptions) -> dict[str, Any]:
    """Verify canonical xml_id UI routes through Headless Chrome CDP."""
    viols = validate_feature_map(feature_map_path)
    if viols:
        raise ValueError("; ".join(v.format_line() for v in viols))
    fmap = json.loads(feature_map_path.read_text(encoding="utf-8"))
    secret = opts.password or os.environ.get("ODOO_TEST_PASSWORD", "")
    auth, cookie = _jsonrpc_call(
        opts.odoo_url,
        "/web/session/authenticate",
        {"db": opts.db_name, "login": opts.login, "password": secret},
    )
    if not auth or not auth.get("uid") or not cookie:
        raise RuntimeError("Odoo authentication failed for CDP smoke runner")

    route = fmap["routes"][0]
    target_url = _resolve_route_url(opts, cookie, route)
    cdp = _CdpClient(_cdp_websocket_url(opts.chrome_port))
    try:
        for domain in ("Page", "Runtime", "Log", "Network"):
            cdp.call(f"{domain}.enable")
        cookie_params = {"name": "session_id", "value": cookie, "url": opts.odoo_url}
        cdp.call("Network.setCookie", cookie_params)
        cdp.call("Page.navigate", {"url": target_url})
        selector = str(route["expected_selector"])
        rendered = _wait_for_selector(cdp, selector, opts.timeout_sec)
        shot = cdp.call("Page.captureScreenshot", {"format": "png"})
    finally:
        cdp.close()

    screenshot_bytes = base64.b64decode(shot["data"])
    if opts.out_dir is not None:
        opts.out_dir.mkdir(parents=True, exist_ok=True)
        (opts.out_dir / f"{fmap['module']}_cdp.png").write_bytes(screenshot_bytes)
    return {
        "module": fmap["module"],
        "url": target_url,
        "rendered": rendered,
        "screenshot_bytes": len(screenshot_bytes),
        "console_errors": cdp.console_errors,
        "exceptions": cdp.exceptions,
        "network_failures": cdp.network_failures,
    }


def _wait_for_selector(cdp: _CdpClient, selector: str, timeout_sec: int) -> bool:
    deadline = time.time() + timeout_sec
    expr = f"Boolean(document.querySelector({json.dumps(selector)}))"
    waiter = threading.Event()
    while time.time() < deadline:
        res = cdp.call("Runtime.evaluate", {"expression": expr, "returnByValue": True})
        if res.get("result", {}).get("value") is True:
            return True
        waiter.wait(0.5)
    return False
