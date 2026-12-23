"""Trusted verification must see peer edits in a separate pinned checkout."""

import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "harness/plugins/paseo-slp/scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(
        f"t019_{name}", SCRIPTS / f"{name}.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


candidate = load("candidate")
staging = load("staging")
handback_module = load("handback")


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def peer_case(tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    git(repo, "init")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.invalid")
    unit = "02_modules/apps/alpha"
    source = repo / unit / "models" / "alpha.py"
    source.parent.mkdir(parents=True)
    source.write_text("VALUE = 1\n", encoding="utf-8")
    for relative in (
        "approval_lock.json",
        "tests/golden/case.json",
        "tests/ac/case.json",
    ):
        protected = repo / unit / relative
        protected.parent.mkdir(parents=True, exist_ok=True)
        protected.write_text("locked\n", encoding="utf-8")
    (repo / "README.md").write_text("trusted host\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "base")
    commit = git(repo, "rev-parse", "HEAD")
    peer = tmp_path / "peer"
    receipt = staging.stage_peer(repo, commit, unit, peer)
    edited = peer / unit / "models" / "alpha.py"
    edited.write_text("VALUE = 2\n", encoding="utf-8")
    expected = {**receipt, "task_id": "T019-A", "target_unit": "alpha"}
    handback = {
        "schema_version": 1,
        "task_id": "T019-A",
        "target_unit": "alpha",
        "base_commit": commit,
        "status": "PASS",
        "changed_files": [f"{unit}/models/alpha.py"],
        "artifact_refs": [],
    }
    return repo, peer, expected, handback


def test_trusted_candidate_sees_peer_edit_without_changing_source(peer_case):
    repo, peer, expected, handback = peer_case

    def verify(target):
        def inspect(tree, unit):
            assert unit == target
            assert (tree / "README.md").read_text() == "trusted host\n"
            assert (
                tree / expected["unit_path"] / "models/alpha.py"
            ).read_text() == "VALUE = 2\n"
            for relative in (
                "approval_lock.json",
                "tests/golden/case.json",
                "tests/ac/case.json",
            ):
                assert (
                    tree / expected["unit_path"] / relative
                ).read_text() == "locked\n"
            assert git(tree, "rev-parse", "HEAD") == expected["base_commit"]
            return 0, {"status": "PASS", "scope": target, "remaining_goals": 0}

        return candidate.verify_candidate(repo, peer, expected, inspect)

    assert (
        handback_module.accept_handback(peer, handback, expected, verify) == "ACCEPTED"
    )
    assert (
        repo / expected["unit_path"] / "models/alpha.py"
    ).read_text() == "VALUE = 1\n"


def test_candidate_rejects_peer_file_outside_unit_before_verify(peer_case):
    repo, peer, expected, _handback = peer_case
    extra = peer / "other.txt"
    extra.write_text("escape", encoding="utf-8")
    with pytest.raises(ValueError, match="scope"):
        candidate.verify_candidate(
            repo, peer, expected, lambda *_: pytest.fail("verified")
        )


@pytest.mark.parametrize(
    "relative", ["approval_lock.json", "tests/golden/case.json", "tests/ac/case.json"]
)
def test_candidate_rejects_protected_peer_files(peer_case, relative):
    repo, peer, expected, _handback = peer_case
    protected = peer / expected["unit_path"] / relative
    protected.parent.mkdir(parents=True, exist_ok=True)
    protected.write_text("tampered\n", encoding="utf-8")
    with pytest.raises(ValueError, match="protected fixture"):
        candidate.verify_candidate(
            repo, peer, expected, lambda *_: pytest.fail("verified")
        )


@pytest.mark.parametrize("relative", ["tests/golden", "tests/ac"])
def test_candidate_rejects_protected_peer_directories(peer_case, relative):
    repo, peer, expected, _handback = peer_case
    (peer / expected["unit_path"] / relative).mkdir(parents=True, exist_ok=True)
    with pytest.raises(ValueError, match="protected fixture"):
        candidate.verify_candidate(
            repo, peer, expected, lambda *_: pytest.fail("verified")
        )


def test_candidate_caps_peer_bytes_before_verify(peer_case, monkeypatch):
    repo, peer, expected, _handback = peer_case
    monkeypatch.setattr(candidate, "MAX_PEER_BYTES", 4)
    with pytest.raises(ValueError, match="byte cap"):
        candidate.verify_candidate(
            repo, peer, expected, lambda *_: pytest.fail("verified")
        )


def test_candidate_rejects_tampered_baseline_receipt(peer_case):
    repo, peer, expected, _handback = peer_case
    expected["files"][f"{expected['unit_path']}/models/alpha.py"] = hashlib.sha256(
        b"wrong"
    ).hexdigest()
    with pytest.raises(ValueError, match="baseline"):
        candidate.verify_candidate(
            repo, peer, expected, lambda *_: pytest.fail("verified")
        )


def test_scoped_verify_uses_disposable_checkout_and_goal_proof(tmp_path, monkeypatch):
    calls = []

    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(
            returncode=0,
            stdout='{"status":"PASS","scope":"alpha","remaining_goals":0}\n',
        )

    monkeypatch.setattr(candidate.subprocess, "run", fake_run)
    code, proof = candidate.run_scoped_verify(tmp_path, "alpha")
    assert code == 0 and proof["scope"] == "alpha"
    assert calls[0][1]["cwd"] == tmp_path
    assert calls[0][0][-4:] == ["--scoped", "--fail-fast", "--format", "goal"]


def test_agy_scoped_verify_uses_trusted_host_node_tools(tmp_path, monkeypatch):
    trusted = tmp_path / "trusted"
    node_bin = trusted / "node_modules" / ".bin"
    node_bin.mkdir(parents=True)
    executable = "prettier.cmd" if candidate.os.name == "nt" else "prettier"
    (node_bin / executable).write_text("tool", encoding="utf-8")
    calls = []

    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(
            returncode=0,
            stdout='{"status":"PASS","scope":"alpha","remaining_goals":0}\n',
        )

    monkeypatch.setattr(candidate.subprocess, "run", fake_run)
    code, proof = candidate.run_scoped_verify(tmp_path, "alpha", tool_root=trusted)
    assert code == 0 and proof["remaining_goals"] == 0
    assert calls[0][1]["env"]["NODE_PATH"] == str(trusted / "node_modules")
    assert calls[0][1]["env"]["PATH"].split(candidate.os.pathsep)[0] == str(node_bin)


def test_scoped_verify_rejects_missing_goal_json(tmp_path, monkeypatch):
    monkeypatch.setattr(
        candidate.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=2, stdout=""),
    )
    with pytest.raises(ValueError, match="goal JSON"):
        candidate.run_scoped_verify(tmp_path, "alpha")


def test_trusted_acceptance_verifies_peer_edits_in_candidate(peer_case, monkeypatch):
    repo, peer, expected, handback = peer_case
    monkeypatch.syspath_prepend(str(SCRIPTS))
    trusted = load("trusted_run")

    def verify(tree, unit):
        assert unit == "alpha"
        assert (
            tree / expected["unit_path"] / "models/alpha.py"
        ).read_text() == "VALUE = 2\n"
        return 0, {"status": "PASS", "scope": unit, "remaining_goals": 0}

    monkeypatch.setattr(trusted, "run_scoped_verify", verify)
    assert trusted.accept_staged_handback(repo, peer, expected, handback) == "ACCEPTED"


def test_trusted_acceptance_rejects_wrong_task(peer_case, monkeypatch):
    repo, peer, expected, handback = peer_case
    monkeypatch.syspath_prepend(str(SCRIPTS))
    trusted = load("trusted_run")
    expected["task_id"] = "T019-B"
    with pytest.raises(ValueError, match="wrong task"):
        trusted.accept_staged_handback(repo, peer, expected, handback)


@pytest.mark.parametrize("publish", [False, True])
def test_host_run_waits_for_dispatch_then_verifies_candidate(
    peer_case, monkeypatch, publish
):
    repo, _peer, expected, handback = peer_case
    monkeypatch.syspath_prepend(str(SCRIPTS))
    runner = load("run_peer")
    import trusted_run

    class FakeAuth:
        def __init__(self, _path):
            pass

        def headers(self):
            return {"Authorization": "Bearer test", "ChatGPT-Account-Id": "test"}

    class FakeServer:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def serve_forever(self):
            pass

        def shutdown(self):
            pass

    def dispatch(_pin, peer, socket_dir, request, *, timeout_seconds=None):
        assert timeout_seconds is None or timeout_seconds > 0
        assert request["stage_receipt"]["base_commit"] == expected["base_commit"]
        assert socket_dir.is_dir()
        (peer / expected["unit_path"] / "models/alpha.py").write_text("VALUE = 2\n")
        (socket_dir.parent / "handback.json").write_text(json.dumps(handback))
        return request["name"]

    def verify(tree, unit):
        assert (
            tree / expected["unit_path"] / "models/alpha.py"
        ).read_text() == "VALUE = 2\n"
        return 0, {"status": "PASS", "scope": unit, "remaining_goals": 0}

    monkeypatch.setattr(runner, "CodexSessionAuth", FakeAuth)
    monkeypatch.setattr(runner, "ProxyServer", lambda *_args: FakeServer())
    monkeypatch.setattr(runner, "HostIPCServer", lambda *_args: FakeServer())
    monkeypatch.setattr(runner, "dispatch_worker", dispatch)
    monkeypatch.setattr(trusted_run, "run_scoped_verify", verify)
    output = runner.run_codex_peer(
        repo,
        runner.CodexHostConfig(
            {
                "worker_image_id": "fixture",
                "adapter": "codex",
                "worker_cli_spec": "@openai/codex@0.155.1",
            },
            Path("unused"),
        ),
        {
            "task_id": "T019-A",
            "target_unit": "alpha",
            "unit_path": expected["unit_path"],
            "base_commit": expected["base_commit"],
            "model": "fixture",
            "prompt": "fixture",
            "publish_to_worktree": publish,
        },
        lambda query: query,
    )
    assert output["status"] == "ACCEPTED"
    assert output["trusted_scoped_verify"] == "PASS"
    assert (repo / expected["unit_path"] / "models/alpha.py").read_text() == (
        "VALUE = 2\n" if publish else "VALUE = 1\n"
    )


def test_candidate_tmp_dir_override_and_rejects_missing(
    peer_case, tmp_path, monkeypatch
):
    repo, peer, expected, _handback = peer_case
    custom_tmp = tmp_path / "cand-tmp"
    custom_tmp.mkdir()
    monkeypatch.setenv("S3_CANDIDATE_TMPDIR", str(custom_tmp))
    seen = {}

    def verify(tree, unit):
        seen["parent"] = tree.parent.parent.resolve()
        return 0, {"status": "PASS", "scope": unit, "remaining_goals": 0}

    code, _proof = candidate.verify_candidate(repo, peer, expected, verify)
    assert code == 0 and seen["parent"] == custom_tmp.resolve()
    monkeypatch.setenv("S3_CANDIDATE_TMPDIR", str(tmp_path / "missing"))
    with pytest.raises(ValueError, match="candidate temp directory"):
        candidate.verify_candidate(repo, peer, expected, verify)
