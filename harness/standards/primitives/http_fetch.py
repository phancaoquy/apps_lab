"""Thin HTTP primitive for crawling official Odoo and OCA standards docs."""

from __future__ import annotations

import http.client
from urllib.parse import urljoin, urlsplit

USER_AGENT = "apps-lab-odoo-harness/2.0"
MAX_REDIRECTS = 5


def _fetch_once(url: str, timeout: int) -> tuple[int, str | None, bytes]:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(f"Unsupported URL scheme (expected http/https): {url!r}")
    target = parsed.path or "/"
    if parsed.query:
        target = f"{target}?{parsed.query}"
    conn_cls = (
        http.client.HTTPSConnection
        if parsed.scheme == "https"
        else http.client.HTTPConnection
    )
    conn = conn_cls(parsed.hostname, port=parsed.port, timeout=timeout)
    try:
        conn.request("GET", target, headers={"User-Agent": USER_AGENT})
        resp = conn.getresponse()
        body = resp.read()
        location = resp.getheader("Location")
        return resp.status, location, body
    finally:
        conn.close()


def fetch_url_text(url: str, timeout: int = 15) -> str:
    """Fetch UTF-8 text from an https/http documentation URL safely."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        status, location, body = _fetch_once(current, timeout)
        if status in {301, 302, 303, 307, 308} and location:
            current = urljoin(current, location)
            continue
        if status >= 400:
            raise OSError(f"HTTP {status} fetching {current!r}")
        return body.decode("utf-8", errors="replace")
    raise OSError(f"Too many redirects fetching {url!r}")
