"""Host-only credential sources for Codex subscription and OpenCode API-key peers."""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path

import yaml

CODEX_SESSION_ENDPOINT = "https://chatgpt.com/backend-api/codex/responses"
OPENROUTER_CHAT_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
DEEPSEEK_MESSAGES_ENDPOINT = "https://api.deepseek.com/anthropic/v1/messages"
DEEPSEEK_SENTINEL_KEY = "s3-dsh-inert-sentinel-do-not-forward"


def _is_safe_secret_value(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and len(value) <= 16_384
        and value.strip() == value
        and not any(char in value for char in "\r\n\x00")
    )


def make_codex_cli_refresher(
    command: tuple[str, ...] = ("codex", "login", "status"),
    *,
    timeout_seconds: int = 30,
) -> Callable[[Path], None]:
    """Create a host-only refresher callable invoking the pinned Codex CLI."""
    if not isinstance(command, (tuple, list)) or not command:
        raise ValueError("refresher command must be a non-empty sequence")
    if any(not isinstance(part, str) or not part for part in command):
        raise ValueError("refresher command entries must be non-empty strings")
    if type(timeout_seconds) is not int or timeout_seconds <= 0:
        raise ValueError("refresher timeout must be a positive integer")
    cmd_list = list(command)

    def _refresh(_auth_file: Path) -> None:
        subprocess.run(
            cmd_list,
            check=True,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )

    return _refresh


class CodexSessionAuth:
    """Read host Codex auth JSON on demand and optionally refresh expired tokens."""

    def __init__(
        self,
        auth_file: Path,
        *,
        refresher: Callable[[Path], None] | None = None,
        refresh_cooldown_seconds: int = 30,
    ) -> None:
        if type(refresh_cooldown_seconds) is not int or refresh_cooldown_seconds < 0:
            raise ValueError("refresh cooldown must be a non-negative integer")
        self._auth_file = auth_file
        self._refresher = refresher
        self._refresh_cooldown_seconds = refresh_cooldown_seconds
        self._account_id: str | None = None
        self._lock = threading.Lock()
        self._last_refresh_at = float("-inf")

    def _read_session(self) -> tuple[str, str]:
        try:
            data = json.loads(self._auth_file.read_text(encoding="utf-8"))
            tokens = data["tokens"]
            token = tokens["access_token"]
            account = tokens["account_id"]
        except (OSError, UnicodeError, KeyError, TypeError, ValueError) as exc:
            raise ValueError("Codex session unavailable") from exc
        if data.get("auth_mode") != "chatgpt" or not self._safe(token) or not self._safe(account):
            raise ValueError("Codex session is invalid")
        return token, account

    def _refresh_locked(self, expected_account: str) -> tuple[str, str]:
        if self._refresher is None:
            raise ValueError("Codex session token expired")
        now = time.monotonic()
        if now - self._last_refresh_at < self._refresh_cooldown_seconds:
            raise ValueError("Codex session refresh cooldown active")
        self._last_refresh_at = now
        try:
            self._refresher(self._auth_file)
        except Exception as exc:
            raise ValueError("Codex session refresh failed") from exc
        token, account = self._read_session()
        if account != expected_account:
            raise ValueError("Codex session account changed")
        if self._is_expired(token):
            raise ValueError("Codex session token expired")
        return token, account

    def headers(self) -> dict[str, str]:
        """Return validated Bearer + account headers, refreshing on expiry if enabled."""
        with self._lock:
            token, account = self._read_session()
            if self._is_expired(token):
                token, account = self._refresh_locked(self._account_id or account)
            if self._account_id is None:
                self._account_id = account
            elif account != self._account_id:
                raise ValueError("Codex session account changed")
            return {"Authorization": f"Bearer {token}", "ChatGPT-Account-Id": account}

    @staticmethod
    def _safe(value: object) -> bool:
        return _is_safe_secret_value(value)

    @staticmethod
    def _is_expired(token: str) -> bool:
        if token.count(".") != 2:
            return False
        try:
            payload = token.split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
            expiry = claims["exp"]
            if isinstance(expiry, bool):
                raise TypeError("Codex session token is invalid")
            return float(expiry) <= time.time() + 60
        except (binascii.Error, UnicodeError, KeyError, TypeError, ValueError) as exc:
            raise ValueError("Codex session token is invalid") from exc


class OpenCodeAuth:
    """Read host OpenCode API-key provider credentials without exposing them to peers."""

    def __init__(self, auth_file: Path, *, provider: str = "openrouter") -> None:
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError("OpenCode provider name is required")
        self._auth_file = auth_file
        self._provider = provider.strip()

    def api_key(self) -> str:
        """Return the validated API key string for the configured provider."""
        try:
            data = json.loads(self._auth_file.read_text(encoding="utf-8"))
            entry = data[self._provider]
            key_type = entry["type"]
            key = entry["key"]
        except (OSError, UnicodeError, KeyError, TypeError, ValueError) as exc:
            raise ValueError("OpenCode credentials unavailable") from exc
        if key_type != "api" or not _is_safe_secret_value(key):
            raise ValueError("OpenCode credentials are invalid")
        return key


class DeepSeekAuth:
    """Read a DeepSeek key on the trusted host for each dispatch."""

    def __init__(
        self, auth_file: Path | None = None, *, env: Mapping[str, str] | None = None,
    ) -> None:
        self._auth_file = auth_file
        self._env = os.environ if env is None else env

    def _file_key(self) -> object:
        if self._auth_file is None or self._auth_file.is_symlink():
            raise ValueError("credential file missing or linked")
        suffix = self._auth_file.suffix.lower()
        content = self._auth_file.read_text(encoding="utf-8")
        if suffix in {".yaml", ".yml"}:
            data = yaml.safe_load(content)
            if not isinstance(data, dict):
                raise ValueError("invalid credential mapping")
            refs = data.get("refs")
            if isinstance(refs, dict) and "DEEPSEEK_API_KEY" in refs:
                return refs["DEEPSEEK_API_KEY"]
            return data.get("DEEPSEEK_API_KEY")
        if suffix == ".json":
            data = json.loads(content)
            if not isinstance(data, dict):
                raise ValueError("invalid credential mapping")
            return data.get("DEEPSEEK_API_KEY", data.get("api_key"))
        if suffix == ".env":
            entries = [
                line.partition("=")[2] for line in content.splitlines()
                if line.startswith("DEEPSEEK_API_KEY=")
            ]
            if len(entries) != 1:
                raise ValueError("missing or duplicate key")
            return entries[0]
        raise ValueError("unsupported credential file")

    def api_key(self) -> str:
        """Return a validated key without exposing it in errors."""
        try:
            key = (
                self._env.get("DEEPSEEK_API_KEY")
                if self._auth_file is None
                else self._file_key()
            )
        except (OSError, UnicodeError, TypeError, ValueError, yaml.YAMLError):
            raise ValueError("DeepSeek credentials unavailable") from None
        if not _is_safe_secret_value(key) or key == DEEPSEEK_SENTINEL_KEY:
            raise ValueError("DeepSeek credentials are invalid")
        return key


def main(argv: list[str] | None = None) -> int:
    """Run the standalone host Codex session Unix proxy."""
    from host_proxy import ProxyLimits, ProxyPolicy, ProxyServer

    parser = argparse.ArgumentParser()
    parser.add_argument("--socket", required=True, type=Path)
    parser.add_argument("--auth-file", required=True, type=Path)
    parser.add_argument("--enable-session-refresh", action="store_true")
    parser.add_argument("--max-requests", type=int, default=100)
    parser.add_argument("--max-request-bytes", type=int, default=262_144)
    parser.add_argument("--max-response-bytes", type=int, default=524_288)
    parser.add_argument("--max-total-bytes", type=int, default=52_428_800)
    args = parser.parse_args(argv)
    refresher = make_codex_cli_refresher() if args.enable_session_refresh else None
    source = CodexSessionAuth(args.auth_file, refresher=refresher)
    source.headers()
    policy = ProxyPolicy(
        endpoint=CODEX_SESSION_ENDPOINT,
        credentials=source.headers,
        limits=ProxyLimits(
            args.max_requests,
            args.max_request_bytes,
            args.max_response_bytes,
            args.max_total_bytes,
        ),
    )
    with ProxyServer(args.socket, policy) as server:
        server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
