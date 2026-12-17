"""Strict peer to trusted-host IPC policy."""

import importlib.util
import json
import socket
import threading
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "harness/plugins/paseo-slp/scripts/host_ipc.py"


def load_ipc():
    spec = importlib.util.spec_from_file_location("t019_host_ipc", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def ipc(tmp_path):
    module = load_ipc()
    calls = []

    def search(request):
        calls.append(request)
        return {"mode": request["mode"], "path": request["path"], "text": "def f(): pass\n", "strip_comments": True, "strip_docstrings": True}

    return module.HostIPC(search, tmp_path / "handback.json", module.IPCPolicy("T019-A", "alpha")), calls


@pytest.mark.parametrize("mode", ["ast_outline", "code_stripped"])
def test_read_only_search_modes(ipc, mode):
    bridge, calls = ipc
    result = bridge.handle({"method": "code_search", "mode": mode, "path": "01_base/community/odoo/addons/base/models/res_partner.py"})
    assert result["status"] == 200
    assert result["result"]["text"] == "def f(): pass\n"
    assert calls == [{"mode": mode, "path": "01_base/community/odoo/addons/base/models/res_partner.py"}]


@pytest.mark.parametrize("method", ["approve", "verify-arch", "git", "sqlite", "read_file", "write_file", "verify", "harness"])
def test_other_methods_denied(ipc, method):
    bridge, calls = ipc
    assert bridge.handle({"method": method, "path": "harness/config.yaml"})["status"] == 403
    assert calls == []


@pytest.mark.parametrize("path", ["/etc/passwd", "C:/Windows/win.ini", "../beta/file.py", "harness/config.yaml", ".git/config", "02_modules/apps/alpha/file.py", "01_base/community/../../harness/config.yaml", "01_base/community/key.pem"])
def test_search_path_restricted_to_base_source(ipc, path):
    bridge, calls = ipc
    assert bridge.handle({"method": "code_search", "mode": "code_stripped", "path": path})["status"] == 403
    assert calls == []


def test_search_response_must_be_stripped_and_capped(tmp_path):
    module = load_ipc()
    request = {"method": "code_search", "mode": "code_stripped", "path": "01_base/community/odoo/release.py"}
    for response in [
        {"mode": request["mode"], "path": request["path"], "text": "secret", "strip_comments": False, "strip_docstrings": True},
        {"mode": request["mode"], "path": request["path"], "text": "x" * 129, "strip_comments": True, "strip_docstrings": True},
    ]:
        bridge = module.HostIPC(lambda _request, row=response: row, tmp_path / "handback.json", module.IPCPolicy("T019-A", "alpha", 128))
        assert bridge.handle(request)["status"] == 403


def test_search_exception_fails_closed(tmp_path):
    module = load_ipc()
    bridge = module.HostIPC(lambda _request: (_ for _ in ()).throw(OSError("secret")), tmp_path / "handback.json", module.IPCPolicy("T019-A", "alpha"))
    result = bridge.handle({"method": "code_search", "mode": "ast_outline", "path": "01_base/community/odoo/release.py"})
    assert result == {"status": 403, "error": "forbidden"}


def test_search_projects_callback_fields_and_caps_serialized_result(tmp_path):
    module = load_ipc()
    path = "01_base/community/odoo/release.py"
    response = {
        "mode": "code_stripped", "path": path, "text": "x", "strip_comments": True,
        "strip_docstrings": True, "host_secret": "NEVER_EXPOSE",
    }
    request = {"method": "code_search", "mode": "code_stripped", "path": path}
    bridge = module.HostIPC(lambda _: response, tmp_path / "handback.json", module.IPCPolicy("T019-A", "alpha"))
    result = bridge.handle(request)
    assert result["status"] == 200
    assert "NEVER_EXPOSE" not in json.dumps(result)
    assert set(result["result"]) == {"mode", "path", "text", "strip_comments", "strip_docstrings"}
    tight = module.HostIPC(lambda _: response, tmp_path / "other.json", module.IPCPolicy("T019-A", "alpha", 1))
    assert tight.handle(request)["status"] == 403


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="Unix sockets unavailable")
def test_unix_socket_serves_allowlisted_calls(tmp_path):
    module = load_ipc()
    sock_path = tmp_path / "ipc.sock"
    bridge = module.HostIPC(lambda _: {"mode": "ast_outline", "path": "01_base/community/odoo/release.py", "text": "def ok()", "strip_comments": True, "strip_docstrings": True}, tmp_path / "handback.json", module.IPCPolicy("T019-A", "alpha"))
    with module.HostIPCServer(sock_path, bridge) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.connect(str(sock_path))
            client.sendall(b'{"method":"git","path":".git/config"}\n')
            reply = client.makefile("rb").readline()
        assert json.loads(reply)["status"] == 403
        server.shutdown()
        thread.join(timeout=2)


def test_handback_is_write_once_and_exact_json(ipc, tmp_path):
    bridge, _ = ipc
    payload = {"schema_version": 1, "task_id": "T019-A", "target_unit": "alpha", "base_commit": "a" * 40, "status": "PASS", "changed_files": ["alpha/a.py"], "artifact_refs": []}
    assert bridge.handle({"method": "handback", "payload": payload}) == {"status": 200, "result": "received"}
    assert json.loads((tmp_path / "handback.json").read_text()) == payload
    assert bridge.handle({"method": "handback", "payload": payload})["status"] == 403


@pytest.mark.parametrize("field,value", [("task_id", "T019-B"), ("target_unit", "beta")])
def test_handback_rejects_wrong_server_identity(ipc, field, value):
    bridge, _ = ipc
    payload = {"schema_version": 1, "task_id": "T019-A", "target_unit": "alpha", "base_commit": "a" * 40, "status": "PASS", "changed_files": [], "artifact_refs": []}
    payload[field] = value
    assert bridge.handle({"method": "handback", "payload": payload})["status"] == 403


def test_rejects_extra_fields_oversize_and_external_path(ipc):
    bridge, _ = ipc
    assert bridge.handle({"method": "handback", "payload": {}, "path": "../other"})["status"] == 403
    assert bridge.handle({"method": "code_search", "mode": "symbol", "path": "01_base/community/odoo/release.py"})["status"] == 403
    assert bridge.handle({"method": "handback", "payload": {"blob": "x" * 1_048_577}})["status"] == 403
