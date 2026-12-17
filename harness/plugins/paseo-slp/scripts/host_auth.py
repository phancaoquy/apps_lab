"""Read the active Codex subscription session on the trusted host only."""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import time
from pathlib import Path

CODEX_SESSION_ENDPOINT = "https://chatgpt.com/backend-api/codex/responses"


class CodexSessionAuth:
    """Read the host's current token on each request; never copy it to a peer."""

    def __init__(self, auth_file: Path) -> None:
        self._auth_file = auth_file
        self._account_id: str | None = None

    def headers(self) -> dict[str, str]:
        try:
            data = json.loads(self._auth_file.read_text(encoding="utf-8"))
            tokens = data["tokens"]
            token = tokens["access_token"]
            account = tokens["account_id"]
        except (OSError, UnicodeError, KeyError, TypeError, ValueError) as exc:
            raise ValueError("Codex session unavailable") from exc
        if data.get("auth_mode") != "chatgpt" or not self._safe(token) or not self._safe(account):
            raise ValueError("Codex session is invalid")
        self._check_expiry(token)
        if self._account_id is None:
            self._account_id = account
        elif account != self._account_id:
            raise ValueError("Codex session account changed")
        return {"Authorization": f"Bearer {token}", "ChatGPT-Account-Id": account}

    @staticmethod
    def _safe(value: object) -> bool:
        return isinstance(value, str) and bool(value) and len(value) <= 16_384 and value.strip() == value and not any(char in value for char in "\r\n\x00")

    @staticmethod
    def _check_expiry(token: str) -> None:
        if token.count(".") != 2:
            return
        try:
            payload = token.split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
            expiry = claims["exp"]
        except (binascii.Error, UnicodeError, KeyError, TypeError, ValueError) as exc:
            raise ValueError("Codex session token is invalid") from exc
        if isinstance(expiry, bool) or not isinstance(expiry, (int, float)) or expiry <= time.time() + 60:
            raise ValueError("Codex session token expired")


def main(argv: list[str] | None = None) -> int:
    """Serve subscription inference; Codex owns refresh of its host auth file."""
    from host_proxy import ProxyLimits, ProxyPolicy, ProxyServer

    parser = argparse.ArgumentParser()
    parser.add_argument("--socket", required=True, type=Path)
    parser.add_argument("--auth-file", required=True, type=Path)
    parser.add_argument("--max-requests", type=int, default=100)
    parser.add_argument("--max-request-bytes", type=int, default=262_144)
    parser.add_argument("--max-response-bytes", type=int, default=524_288)
    parser.add_argument("--max-total-bytes", type=int, default=52_428_800)
    args = parser.parse_args(argv)
    source = CodexSessionAuth(args.auth_file)
    source.headers()
    policy = ProxyPolicy(
        endpoint=CODEX_SESSION_ENDPOINT,
        credentials=source.headers,
        limits=ProxyLimits(args.max_requests, args.max_request_bytes, args.max_response_bytes, args.max_total_bytes),
    )
    with ProxyServer(args.socket, policy) as server:
        server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
