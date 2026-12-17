"""The host broker owns Codex subscription auth, never the peer."""

import base64
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "harness/plugins/paseo-slp/scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(f"t019_{name}", ROOT / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


auth = load("host_auth")
proxy = load("host_proxy")


def session_file(tmp_path, *, mode="chatgpt", account="acct-1", access="host-session-secret"):
    path = tmp_path / "auth.json"
    path.write_text(json.dumps({"auth_mode": mode, "tokens": {"access_token": access, "account_id": account}}))
    return path


def test_active_session_headers_stay_on_host_and_follow_token_refresh(tmp_path):
    path = session_file(tmp_path)
    source = auth.CodexSessionAuth(path)
    assert source.headers() == {"Authorization": "Bearer host-session-secret", "ChatGPT-Account-Id": "acct-1"}
    session_file(tmp_path, access="refreshed-host-secret")
    assert source.headers()["Authorization"] == "Bearer refreshed-host-secret"


def test_session_rejects_expired_token_and_account_switch(tmp_path):
    expired = "x." + base64.urlsafe_b64encode(b'{"exp":1}').decode().rstrip("=") + ".x"
    source = auth.CodexSessionAuth(session_file(tmp_path, access=expired))
    with pytest.raises(ValueError, match="session"):
        source.headers()
    session_file(tmp_path, access="fresh-host-secret")
    assert source.headers()["ChatGPT-Account-Id"] == "acct-1"
    session_file(tmp_path, account="acct-2", access="fresh-host-secret")
    with pytest.raises(ValueError, match="session"):
        source.headers()


@pytest.mark.parametrize("mode,account,token", [("api", "acct-1", "secret"), ("chatgpt", "", "secret"), ("chatgpt", "acct-1", ""), ("chatgpt", "acct-1", "secret\nheader")])
def test_session_source_fails_closed_on_invalid_auth(tmp_path, mode, account, token):
    source = auth.CodexSessionAuth(session_file(tmp_path, mode=mode, account=account, access=token))
    with pytest.raises(ValueError, match="session"):
        source.headers()


def test_subscription_proxy_replaces_peer_auth_and_blocks_other_endpoints(tmp_path):
    source = auth.CodexSessionAuth(session_file(tmp_path))
    policy = proxy.ProxyPolicy(
        endpoint=auth.CODEX_SESSION_ENDPOINT,
        credentials=source.headers,
        limits=proxy.ProxyLimits(2, 512, 512, 2048),
        resolve=lambda _: ["8.8.8.8"],
    )
    forwarded = {}

    def send(endpoint, headers, body):
        forwarded.update(endpoint=endpoint, headers=headers, body=body)
        return 200, 'data: {"token":"host-session-secret"}\n\n'

    request = {"method": "POST", "url": auth.CODEX_SESSION_ENDPOINT, "headers": {"Authorization": "Bearer peer-override"}, "body": "{}"}
    response = policy.handle(request, send)
    assert forwarded["headers"]["Authorization"] == "Bearer host-session-secret"
    assert forwarded["headers"]["ChatGPT-Account-Id"] == "acct-1"
    assert "host-session-secret" not in response["body"]
    assert policy.handle({**request, "url": "https://169.254.169.254/latest"}, send)["status"] == 403


def test_subscription_endpoint_rejects_api_key_mode(tmp_path):
    source = auth.CodexSessionAuth(session_file(tmp_path))
    with pytest.raises(ValueError, match="session endpoint"):
        proxy.ProxyPolicy(
            endpoint="https://api.openai.com/v1/responses",
            credentials=source.headers,
            limits=proxy.ProxyLimits(1, 10, 10, 20),
        )
