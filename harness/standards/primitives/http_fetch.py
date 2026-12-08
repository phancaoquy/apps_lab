"""Thin HTTP primitive for crawling official Odoo and OCA standards docs."""

from __future__ import annotations

import urllib.request

USER_AGENT = "apps-lab-odoo-harness/2.0"


def fetch_url_text(url: str, timeout: int = 15) -> str:
    """Fetch UTF-8 text from an https/http documentation URL safely."""
    if not url.startswith(("https://", "http://")):
        raise ValueError(f"Unsupported URL scheme (expected http/https): {url!r}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return resp.read().decode("utf-8", errors="replace")
