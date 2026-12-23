"""Wave 2 (v60) P1 fail-closed regression tests covering items 1-14."""

from __future__ import annotations

import ast
import json
import struct
import subprocess
import threading
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
import z3

from harness import installer as installer_mod
from harness import projects as projects_mod
from harness.cli_pkg.fsm_review_ops import _run_stage_validate
from harness.core import outer_fence
from harness.core.fsm import recovery
from harness.core.fsm.engine import FsmStartOpts, fsm_start
from harness.core.fsm.store import StateStore
from harness.core.plugin_loader import load_module_from_path
from harness.core.validate_contract import bridge_validator as bv
from harness.core.validate_contract import load_schema_registry, validate_stage_chain
from harness.core.validate_contract import stage_chain as sc
from harness.core.verify import full_tier
from harness.core.verify.full_tier import FullOptions
from harness.hooks import post_edit_lint, session_start, stop_gate
from harness.installer import (
    PROVENANCE_REL,
    InstallOptions,
    _sha256_bytes,
    expand_install_manifest,
    install_or_update,
)
from harness.plugins.verifiers.z3_smt import policy_solver
from harness.projects import ProjectEntry, register_project, sync_projects
from harness.standards import sync as standards_sync

REPO_ROOT = Path(__file__).resolve().parents[1]
DEV_SCRIPTS = REPO_ROOT / "harness" / "plugins" / "dev-pipeline" / "scripts"
ZERO = "sha256:" + "0" * 64


# ===========================================================================
# Part A (Items 1-2): precheck.py & verify_evidence.py
# ===========================================================================
def _load_dev_script(name: str) -> Any:
    return load_module_from_path(
        DEV_SCRIPTS / f"{name}.py",
        mod_name=f"_w2a_{name}",
        contain_within=DEV_SCRIPTS,
    )


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def _png() -> bytes:
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00")) + _chunk(b"IEND", b"")


def _webm() -> bytes:
    return b"\x1a\x45\xdf\xa3" + b"\x01\x00\x00\x00\x00\x00\x00\x1f" + b"\x42\x86\x81\x01" * 4


class _ReachHandler(BaseHTTPRequestHandler):
    seen: list[str] = []

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        _ReachHandler.seen.append(self.path)
        if self.path.startswith("/ok"):
            self.send_response(200)
        elif self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", "/ok")
        elif self.path.startswith("/err"):
            self.send_response(500)
        else:
            self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args: Any) -> None:
        return


@contextmanager
def _reach_server() -> Iterator[str]:
    srv = HTTPServer(("127.0.0.1", 0), _ReachHandler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)


def test_extract_selectors_reads_canonical_ui_selectors() -> None:
    pc = _load_dev_script("precheck")
    contract = {
        "acceptance_criteria": [
            {
                "ac_id": "AC-01",
                "ui_selectors": ["tr:nth-child(2)", "[name='a']"],
                "selector": ".x",
                "selectors": ["//div[3]"],
                "ui_selector": ".y",
            }
        ]
    }
    found = pc._extract_selectors(contract)
    assert set(found) == {"tr:nth-child(2)", "[name='a']", ".x", "//div[3]", ".y"}
    assert {v["selector"] for v in pc.check_ui_selectors(found)} == {"tr:nth-child(2)", "//div[3]"}


def test_run_precheck_rejects_positional_ui_selectors_array() -> None:
    pc = _load_dev_script("precheck")
    ctx = {
        "ac_contract": {
            "ui_probe": {"mode": "single_ui"},
            "acceptance_criteria": [{"ac_id": "AC-01", "ui_selectors": ["li:nth-of-type(1)"]}],
        }
    }
    res = pc.run_precheck(ctx)
    assert res["status"] == "FAIL" and res["rule_id"] == "UI-SEL-001"


def test_http_reachable_only_200_passes() -> None:
    pc = _load_dev_script("precheck")
    with _reach_server() as base:
        assert pc._http_reachable(f"{base}/ok") is True
        assert pc._http_reachable(f"{base}/redirect") is False
        assert pc._http_reachable(f"{base}/missing") is False
        assert pc._http_reachable(f"{base}/err") is False


def test_http_reachable_sends_query_string() -> None:
    pc = _load_dev_script("precheck")
    _ReachHandler.seen.clear()
    with _reach_server() as base:
        assert pc._http_reachable(f"{base}/ok?db=demo&x=1") is True
    assert "/ok?db=demo&x=1" in _ReachHandler.seen


@pytest.mark.parametrize(
    "url",
    [
        "ftp://127.0.0.1/x",
        "file:///etc/passwd",
        "http:///nohost",
        "",
        "127.0.0.1:8069/web",
        "http://127.0.0.1:notaport/",
    ],
)
def test_http_reachable_fails_closed_on_bad_urls(url: str) -> None:
    assert _load_dev_script("precheck")._http_reachable(url) is False


def test_http_reachable_fails_closed_on_connection_refused() -> None:
    with _reach_server() as base:
        pass
    assert _load_dev_script("precheck")._http_reachable(f"{base}/ok") is False


def test_validate_media_file_png_and_webm(tmp_path: Path) -> None:
    ve = _load_dev_script("verify_evidence")
    good_png, good_webm = tmp_path / "a.png", tmp_path / "a.webm"
    good_png.write_bytes(_png())
    good_webm.write_bytes(_webm())
    assert ve._validate_media_file(good_png) == "png"
    assert ve._validate_media_file(good_webm) == "webm"
    bad = {
        "stub.png": b"\x89PNG\r\n\x1a\n",
        "empty.png": b"",
        "noihdr.png": b"\x89PNG\r\n\x1a\n" + b"x" * 40,
        "stub.webm": b"WEBM",
        "short.webm": b"\x1a\x45\xdf\xa3" + b"\x00" * 8,
        "wrongmagic.webm": b"x" * 64,
        "clip.gif": b"GIF89a" + b"x" * 40,
    }
    for name, data in bad.items():
        path = tmp_path / name
        path.write_bytes(data)
        with pytest.raises(ve.EvidenceError):
            ve._validate_media_file(path)
    with pytest.raises(ve.EvidenceError):
        ve._validate_media_file(tmp_path / "absent.png")


def test_materialize_evidence_never_fabricates(tmp_path: Path) -> None:
    ve = _load_dev_script("verify_evidence")
    ev = tmp_path / ".harness" / "evidence" / "T-1"
    contract = {"acceptance_criteria": [{"ac_id": "AC-01", "type": "ui_quantitative"}]}
    with pytest.raises(ve.EvidenceError):
        ve._materialize_evidence(ev, contract, "single_ui", {})
    assert not list(ev.glob("*"))
    with pytest.raises(ve.EvidenceError):
        ve._materialize_evidence(ev, contract, "single_ui", {"screenshots": [(ev / "ghost.png").as_posix()]})
    png = ev / "AC-01.png"
    png.write_bytes(_png())
    shots, digest = ve._materialize_evidence(ev, contract, "single_ui", {"screenshots": [png.as_posix()]})
    assert shots == [png.as_posix()] and digest.startswith("sha256:")
    with pytest.raises(ve.EvidenceError):
        ve._materialize_evidence(ev, contract, "full_flow", {"screenshots": [png.as_posix()]})
    webm = ev / "AC-01.webm"
    webm.write_bytes(_webm())
    _, digest2 = ve._materialize_evidence(ev, contract, "full_flow", {"screenshots": [png.as_posix(), webm.as_posix()]})
    assert digest2 != digest


def test_run_verify_evidence_fails_on_stub_media_and_passes_on_valid(tmp_path: Path) -> None:
    ve = _load_dev_script("verify_evidence")
    metrics = {"console_errors": 0, "rpc_tracebacks": 0, "zero_horizontal_overflow": True}

    def _ctx(task: str, runner: Any) -> dict[str, Any]:
        return {
            "repo_root": str(tmp_path),
            "task_id": task,
            "ac_contract": {
                "ui_probe": {"mode": "single_ui", "entry_target": "/web"},
                "acceptance_criteria": [{"ac_id": "AC-01", "type": "ui_quantitative"}],
            },
            "ui_probe_target": {"probe_profile": "smoke", "base_url": "http://127.0.0.1:8069", "target_url": "/web"},
            "reachability_fn": lambda _u: True,
            "probe_runner": runner,
        }

    def _runner(data: bytes) -> Any:
        def _run(ctx: dict[str, Any]) -> dict[str, Any]:
            ev = tmp_path / ".harness" / "evidence" / ctx["task_id"]
            ev.mkdir(parents=True, exist_ok=True)
            (ev / "AC-01.png").write_bytes(data)
            return {"screenshots": [(ev / "AC-01.png").as_posix()], **metrics}

        return _run

    bad = ve.run_verify_evidence(_ctx("T-A1", _runner(b"\x89PNG\r\n\x1a\n")))
    assert bad["status"] == "FAIL" and bad["exit_code"] == 1 and bad["rule_id"] == "UI-EVIDENCE-MISSING"
    good = ve.run_verify_evidence(_ctx("T-A2", _runner(_png())))
    assert good["status"] == "PASS" and good["ui_ux_metrics"]["screenshots"] == [".harness/evidence/T-A2/AC-01.png"]


def test_evaluate_profile_metrics_fail_closed_on_missing_metrics() -> None:
    ve = _load_dev_script("verify_evidence")
    full = {"console_errors": 0, "rpc_tracebacks": 0, "zero_horizontal_overflow": True}
    _, err = ve._evaluate_profile_metrics("smoke", full, ["x.png"])
    assert err is None
    for key in full:
        raw = {k: v for k, v in full.items() if k != key}
        _, err = ve._evaluate_profile_metrics("smoke", raw, ["x.png"])
        assert err is not None and key in err
    _, err = ve._evaluate_profile_metrics("smoke", {**full, "rpc_tracebacks": 2}, ["x.png"])
    assert err is not None and "rpc=2" in err
    _, err = ve._evaluate_profile_metrics("smoke", {**full, "zero_horizontal_overflow": False}, ["x.png"])
    assert err is not None


def test_rpc_error_response_classifier() -> None:
    ve = _load_dev_script("verify_evidence")

    class _Resp:
        def __init__(self, url: str, status: int, body: Any) -> None:
            self.url, self.status, self._body = url, status, body

        def json(self) -> Any:
            if isinstance(self._body, Exception):
                raise self._body
            return self._body

    assert ve._is_rpc_error_response(_Resp("http://h/x", 503, None)) is True
    assert ve._is_rpc_error_response(_Resp("http://h/web/dataset/call_kw", 200, {"error": {"message": "boom"}})) is True
    assert ve._is_rpc_error_response(_Resp("http://h/jsonrpc", 200, {"traceback": "Traceback..."})) is True
    assert ve._is_rpc_error_response(_Resp("http://h/web/dataset/call_kw", 200, {"result": 1})) is False
    assert ve._is_rpc_error_response(_Resp("http://h/web/dataset/call_kw", 200, ValueError("not json"))) is False
    assert ve._is_rpc_error_response(_Resp("http://h/other", 200, {"error": "x"})) is False


# ===========================================================================
# Part B (Items 3-4): fsm_review_ops._run_stage_validate, stage_chain, bridge_validator
# ===========================================================================
def _chain_fixture(
    tmp_path: Path,
    *,
    commit_sha: str = "a" * 40,
    approved: str = "a" * 40,
    passed: int = 1,
) -> Path:
    run_dir = tmp_path / "runs"
    run_dir.mkdir()
    proof = {
        "schema_version": 1,
        "task_id": "T-1",
        "commit_sha": commit_sha,
        "approval_lock_sha256": ZERO,
        "dep_manifest_sha256": None,
        "static_gate_sha256": ZERO,
        "precheck_passed": None,
        "evidence_dir": None,
        "media_sha256": None,
        "status": "PROVED",
        "idempotency": {"runs_executed": 2, "run_diff_empty": True, "orphaned_dbs": 0},
        "quantitative_proof": {
            "unit_ac": {"passed": passed, "failed": 0, "skipped": 0, "errors": 0},
            "stack_unit": None,
            "passed_test_nodes": ["t::a"],
            "property_invariants": {"examples_tested": 0, "executed_property_ac_ids": [], "counterexamples": 0},
            "golden_fixtures": {"datasets_checked": 0, "executed_golden_ac_ids": [], "cell_mismatches": 0},
            "ui_ux_metrics": None,
        },
        "stack_extensions": {},
    }
    proof_path = run_dir / "proof_state.json"
    proof_path.write_text(json.dumps(proof), encoding="utf-8")
    decision = {
        "schema_version": 1,
        "task_id": "T-1",
        "review_round": 1,
        "decision": "APPROVED",
        "approved_worktree_sha": approved,
        "proof_state_sha256": sc.sha256_file(proof_path),
        "qa_post_code_sha256": None,
        "release_approved": True,
        "approved_target_version": None,
        "required_artifacts_present": True,
        "manual_test_completed": True,
        "rejection_feedback": None,
        "decided_by": "alice",
        "decided_at": "2026-12-16T00:00:00Z",
        "stack_extensions": {},
    }
    (run_dir / "review_decision.r1.json").write_text(json.dumps(decision), encoding="utf-8")
    return run_dir


def _chain_errors(run_dir: Path, **kwargs: Any) -> list[str]:
    return validate_stage_chain(run_dir, load_schema_registry(REPO_ROOT), **kwargs)


def test_stage_chain_accepts_consistent_proof_and_decision(tmp_path: Path) -> None:
    assert _chain_errors(_chain_fixture(tmp_path)) == []


def test_stage_chain_rejects_commit_sha_mismatch(tmp_path: Path) -> None:
    run_dir = _chain_fixture(tmp_path, commit_sha="b" * 40, approved="a" * 40)
    assert any("commit_sha" in e and "approved_worktree_sha" in e for e in _chain_errors(run_dir))


def test_stage_chain_rejects_zero_passed(tmp_path: Path) -> None:
    run_dir = _chain_fixture(tmp_path, passed=0)
    assert any("at least 1 passed" in e for e in _chain_errors(run_dir))


def test_stage_chain_verifies_signature_when_repo_root_given(tmp_path: Path) -> None:
    run_dir = _chain_fixture(tmp_path)
    repo = tmp_path / "repo"
    (repo / ".github").mkdir(parents=True)
    key = tmp_path / "key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True, capture_output=True)
    pub = key.with_suffix(".pub").read_text(encoding="utf-8").strip()
    (repo / ".github" / "allowed_signers").write_text(
        f'alice namespaces="odoo-harness-review" {pub}\n', encoding="utf-8", newline="\n"
    )
    dec = run_dir / "review_decision.r1.json"
    assert any("Missing detached SSH signature" in e for e in _chain_errors(run_dir, repo_root=repo))
    assert _chain_errors(run_dir) == []
    subprocess.run(
        ["ssh-keygen", "-Y", "sign", "-f", str(key), "-n", "odoo-harness-review", str(dec)],
        check=True,
        capture_output=True,
    )
    assert _chain_errors(run_dir, repo_root=repo) == []
    assert _chain_errors(run_dir, allowed_signers=repo / ".github" / "allowed_signers") == []
    Path(f"{dec}.sig").write_bytes(b"tampered")
    assert any("Invalid SSH signature" in e for e in _chain_errors(run_dir, repo_root=repo))


def test_check_git_bridge_treats_unavailable_drift_as_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_git(_root: Path, *args: str) -> str | None:
        if args[0] == "rev-parse":
            return "W"
        if args[0] == "diff" and ".." in args[2] and not args[2].endswith("^1..M"):
            return None if args[2] == "W..M" else ""
        return ""

    monkeypatch.setattr(bv, "_git_out", fake_git)
    ctx = bv.BridgeInput("T-1", "u1", "src/u1", "staging", "M", None)
    assert any("unavailable" in e for e in bv._check_git_bridge(Path("."), ctx, "W"))


def test_check_git_bridge_empty_drift_is_clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bv, "_git_out", lambda _r, *a: "W" if a[0] == "rev-parse" else "")
    ctx = bv.BridgeInput("T-1", "u1", "src/u1", "staging", "M", None)
    assert bv._check_git_bridge(Path("."), ctx, "W") == []


class _FakeStageStore:
    def __init__(self, task: dict[str, Any] | None) -> None:
        self.task = task

    def find_task_for_unit(self, _unit: str) -> dict[str, Any] | None:
        return self.task


def _stage_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    task: dict[str, Any] | None,
    contract: dict[str, Any] | None,
) -> list[str]:
    calls: list[str] = []
    store = _FakeStageStore(task)
    monkeypatch.setattr(StateStore, "from_repo", classmethod(lambda _cls, _root: store))

    def no_plugins(*_a: Any, **_k: Any) -> list[Any]:
        calls.append("plugin_loader")
        return []

    monkeypatch.setattr("harness.core.plugin_loader.load_enabled_plugins", no_plugins)
    monkeypatch.setattr("harness.core.validate_contract.validate_dual_sha_bridge", lambda *_a, **_k: calls.append("bridge") or [])
    monkeypatch.setattr("harness.core.validate_contract.validate_post_deploy", lambda *_a, **_k: calls.append("post_deploy") or [])
    if contract is not None:
        spec = tmp_path / "docs" / "02_specs" / "u1"
        spec.mkdir(parents=True)
        (spec / "ac_contract.json").write_text(json.dumps(contract), encoding="utf-8")
    return calls


_STAGE_TASK = {"task_id": "T-1", "merged_main_sha": "m" * 40, "target_env": "staging", "release_commit_sha": None}
_STAGE_WS = {"write_scope": {"target_unit_path": "src/u1"}}


def test_stage_aadr07_bridge_dispatches_explicitly(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls = _stage_env(monkeypatch, tmp_path, dict(_STAGE_TASK), _STAGE_WS)
    assert _run_stage_validate(tmp_path, "AADR-07-bridge", "u1") == 0
    assert calls == ["bridge"]


def test_stage_aadr07_dispatches_post_deploy_not_plugin(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls = _stage_env(monkeypatch, tmp_path, dict(_STAGE_TASK), {"target_unit_path": "src/u1"})
    assert _run_stage_validate(tmp_path, "AADR-07", "u1") == 0
    assert calls == ["post_deploy"]


@pytest.mark.parametrize("stage", ["AADR-07-bridge", "AADR-07"])
def test_stage_bridge_fails_closed_on_missing_inputs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stage: str) -> None:
    calls = _stage_env(monkeypatch, tmp_path, None, _STAGE_WS)
    assert _run_stage_validate(tmp_path, stage, "u1") == 1
    assert _run_stage_validate(tmp_path, stage, None) == 1
    store = _FakeStageStore({**_STAGE_TASK, "merged_main_sha": None})
    monkeypatch.setattr(StateStore, "from_repo", classmethod(lambda _cls, _root: store))
    assert _run_stage_validate(tmp_path, stage, "u1") == 1
    store.task = dict(_STAGE_TASK)
    (tmp_path / "docs" / "02_specs" / "u1" / "ac_contract.json").write_text("{}", encoding="utf-8")
    assert _run_stage_validate(tmp_path, stage, "u1") == 1
    (tmp_path / "docs" / "02_specs" / "u1" / "ac_contract.json").unlink()
    assert _run_stage_validate(tmp_path, stage, "u1") == 1
    assert calls == []


def test_stage_bridge_returns_1_when_validator_reports_errors(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _stage_env(monkeypatch, tmp_path, dict(_STAGE_TASK), _STAGE_WS)
    monkeypatch.setattr("harness.core.validate_contract.validate_dual_sha_bridge", lambda *_a, **_k: ["boom"])
    assert _run_stage_validate(tmp_path, "AADR-07-bridge", "u1") == 1


def test_generic_stage_with_zero_handlers_fails_closed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls = _stage_env(monkeypatch, tmp_path, None, None)
    monkeypatch.setattr("harness.core.plugin_loader.ordered_handlers", lambda *_a, **_k: [])
    assert _run_stage_validate(tmp_path, "AADR-99", None) == 1
    assert calls == ["plugin_loader"]


# ===========================================================================
# Part C (Items 5-7): recovery, outer_fence, full_tier
# ===========================================================================
def _git_out(root: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True, encoding="utf-8")
    return proc.stdout.strip()


def _init_git(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _git_out(root, "init", "-b", "main")
    _git_out(root, "config", "user.email", "dev@example.com")
    _git_out(root, "config", "user.name", "Dev")
    _git_out(root, "config", "core.autocrlf", "false")


def _commit_file(root: Path, rel: str, text: str, msg: str) -> str:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    _git_out(root, "add", "-A")
    _git_out(root, "commit", "-m", msg)
    return _git_out(root, "rev-parse", "HEAD")


def _fsm_repo(tmp_path: Path) -> Path:
    import shutil

    root = tmp_path / "repo"
    (root / "docs" / "05_workflows" / "agentic_arch").mkdir(parents=True)
    (root / "docs" / "02_specs" / "u1").mkdir(parents=True)
    (root / "src" / "u1").mkdir(parents=True)
    shutil.copytree(REPO_ROOT / "harness", root / "harness")
    shutil.copy2(
        REPO_ROOT / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd",
        root / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd",
    )
    _init_git(root)
    (root / ".gitignore").write_text(".harness/\n__pycache__/\n", encoding="utf-8", newline="\n")
    _commit_file(root, "src/u1/__init__.py", "X = 1\n", "base")
    return root


def _abort_ready_task(tmp_path: Path, tid: str) -> tuple[Path, str, str]:
    root = _fsm_repo(tmp_path)
    pre_m = _git_out(root, "rev-parse", "HEAD")
    tip = _commit_file(root, "src/u1/merged.py", "Y = 2\n", "merge-ish")
    _git_out(root, "tag", "v-merge")
    fsm_start(root, tid, FsmStartOpts(target_unit="u1", create_worktree=False))
    StateStore.from_repo(root).update_task(tid, pre_merge_main_sha=pre_m, expected_git_tag="v-merge", merged_main_sha=tip)
    return root, pre_m, tip


def test_abort_resets_main_deletes_tag_and_clears_db(tmp_path: Path) -> None:
    root, pre_m, _tip = _abort_ready_task(tmp_path, "T-C01")
    res = recovery.fsm_abort(root, "T-C01")
    assert res["exit_code"] == 0 and res["state"] == "ABORTED"
    assert _git_out(root, "rev-parse", "HEAD") == pre_m
    assert _git_out(root, "tag", "-l", "v-merge") == ""
    task = StateStore.from_repo(root).get_task("T-C01") or {}
    assert task.get("pre_merge_main_sha") is None and task.get("expected_git_tag") is None


def test_abort_keep_main_preserves_tag_and_head(tmp_path: Path) -> None:
    root, _pre_m, tip = _abort_ready_task(tmp_path, "T-C02")
    res = recovery.fsm_abort(root, "T-C02", keep_main=True, by_user="alice")
    assert res["exit_code"] == 0
    assert _git_out(root, "rev-parse", "HEAD") == tip
    assert _git_out(root, "tag", "-l", "v-merge") == "v-merge"


def test_abort_reset_failure_returns_2_without_clearing_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, pre_m, tip = _abort_ready_task(tmp_path, "T-C03")
    real_git = recovery._git

    def fake_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
        if args[:2] == ("reset", "--hard"):
            return subprocess.CompletedProcess(["git", *args], 1, "", "boom")
        return real_git(cwd, *args)

    monkeypatch.setattr(recovery, "_git", fake_git)
    res = recovery.fsm_abort(root, "T-C03")
    assert res["exit_code"] == 2 and res["status"] == "GUARD_MISMATCH"
    task = StateStore.from_repo(root).get_task("T-C03") or {}
    assert task["pre_merge_main_sha"] == pre_m and task["expected_git_tag"] == "v-merge"
    assert _git_out(root, "rev-parse", "HEAD") == tip
    assert _git_out(root, "tag", "-l", "v-merge") == "v-merge"


def test_reconcile_acquires_merge_train_lock_only_when_pre_merge_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Path] = []

    @contextmanager
    def fake_lock(repo_root: Path, timeout_sec: float = 30.0) -> Any:
        calls.append(repo_root)
        yield repo_root

    monkeypatch.setattr(recovery, "merge_train_lock", fake_lock)
    root = tmp_path / "r"
    root.mkdir()
    assert recovery._reconcile_main_on_abort(root, {"task_id": "T", "pre_merge_main_sha": None}, keep_main=False, default_branch="main") == 0
    assert calls == []

    class _RecStore:
        updated: dict[str, Any] = {}

        def update_task(self, tid: str, **kw: Any) -> None:
            _RecStore.updated = {"tid": tid, **kw}

    monkeypatch.setattr(recovery.StateStore, "from_repo", classmethod(lambda cls, r: _RecStore()))
    assert recovery._reconcile_main_on_abort(root, {"task_id": "T", "pre_merge_main_sha": "abc"}, keep_main=True, default_branch="main") == 0
    assert calls == [root] and _RecStore.updated["pre_merge_main_sha"] is None


def test_reconcile_head_parent_failure_treated_as_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "solo"
    _init_git(root)
    head = _commit_file(root, "a.txt", "1\n", "root")
    other = "0" * 40

    class _NoopStore:
        def update_task(self, tid: str, **kw: Any) -> None:
            return None

    monkeypatch.setattr(recovery.StateStore, "from_repo", classmethod(lambda cls, r: _NoopStore()))
    assert recovery._reconcile_main_on_abort(root, {"task_id": "T", "pre_merge_main_sha": other}, keep_main=False, default_branch="main") == 2
    assert recovery._reconcile_main_on_abort(root, {"task_id": "T", "pre_merge_main_sha": head}, keep_main=False, default_branch="main") == 0


def test_reconcile_wrong_branch_returns_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "solo"
    _init_git(root)
    head = _commit_file(root, "a.txt", "1\n", "root")
    monkeypatch.setattr(recovery.StateStore, "from_repo", classmethod(lambda cls, r: pytest.fail("must not touch DB")))
    assert recovery._reconcile_main_on_abort(root, {"task_id": "T", "pre_merge_main_sha": head}, keep_main=False, default_branch="release") == 2


def test_config_default_branch_reads_git_section(tmp_path: Path) -> None:
    assert recovery._config_default_branch(tmp_path) == "main"
    (tmp_path / "harness").mkdir()
    (tmp_path / "harness" / "config.yaml").write_text('git:\n  default_branch: "19.0"\n', encoding="utf-8", newline="\n")
    assert recovery._config_default_branch(tmp_path) == "19.0"
    (tmp_path / "harness" / "config.yaml").write_text("git: {}\n", encoding="utf-8", newline="\n")
    assert recovery._config_default_branch(tmp_path) == "main"


def test_unlock_tamper_abort_on_either_lock_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _fsm_repo(tmp_path)
    (root / "HARNESS_LOCK.sha256").write_text("", encoding="utf-8", newline="\n")
    monkeypatch.delenv("ODOO_HARNESS_AGENT", raising=False)
    opts = recovery.UnlockOpts(by_user="alice")

    monkeypatch.setattr(recovery, "verify_harness_lock_file", lambda r: [])
    monkeypatch.setattr(recovery, "check_harness_write_lock", lambda r: [])
    with pytest.raises(KeyError):
        recovery.fsm_unlock(root, "T-NOPE", opts)

    monkeypatch.setattr(recovery, "check_harness_write_lock", lambda r: ["violation"])
    res = recovery.fsm_unlock(root, "T-NOPE", opts)
    assert res["status"] == "TAMPER_ABORT" and res["exit_code"] == 30

    monkeypatch.setattr(recovery, "check_harness_write_lock", lambda r: [])
    monkeypatch.setattr(recovery, "verify_harness_lock_file", lambda r: ["violation"])
    assert recovery.fsm_unlock(root, "T-NOPE", opts)["status"] == "TAMPER_ABORT"


def test_unlock_skips_lock_checks_without_lock_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _fsm_repo(tmp_path)
    monkeypatch.delenv("ODOO_HARNESS_AGENT", raising=False)
    monkeypatch.setattr(recovery, "check_harness_write_lock", lambda r: ["violation"])
    with pytest.raises(KeyError):
        recovery.fsm_unlock(root, "T-NOPE", recovery.UnlockOpts(by_user="alice"))


def test_fence_status_captures_rename_both_paths(tmp_path: Path) -> None:
    root = tmp_path / "fence"
    _init_git(root)
    base = _commit_file(root, "old/secret.txt", "s\n", "base")
    (root / "unit").mkdir()
    _git_out(root, "mv", "old/secret.txt", "unit/moved.txt")
    changed = outer_fence._git_changed_and_untracked(root, base)
    assert "old/secret.txt" in changed and "unit/moved.txt" in changed


def test_fence_status_captures_all_porcelain_codes_and_ignores_ignored(tmp_path: Path) -> None:
    root = tmp_path / "fence"
    _init_git(root)
    (root / ".gitignore").write_text("ignored.txt\n", encoding="utf-8", newline="\n")
    for name in ("a.txt", "b.txt", "c.txt", "d.txt"):
        (root / name).write_text(f"{name[0]}\n", encoding="utf-8", newline="\n")
    _git_out(root, "add", "-A")
    _git_out(root, "commit", "-m", "base")
    base = _git_out(root, "rev-parse", "HEAD")
    (root / "a.txt").write_text("a2\n", encoding="utf-8", newline="\n")
    _git_out(root, "add", "a.txt")
    (root / "a.txt").write_text("a3\n", encoding="utf-8", newline="\n")
    (root / "b.txt").unlink()
    _git_out(root, "rm", "c.txt")
    (root / "d.txt").write_text("d2\n", encoding="utf-8", newline="\n")
    (root / "new_staged.txt").write_text("n\n", encoding="utf-8", newline="\n")
    _git_out(root, "add", "new_staged.txt")
    (root / "new_staged.txt").write_text("n2\n", encoding="utf-8", newline="\n")
    (root / "untracked dir").mkdir()
    (root / "untracked dir" / "x y.txt").write_text("u\n", encoding="utf-8", newline="\n")
    (root / "ignored.txt").write_text("i\n", encoding="utf-8", newline="\n")
    changed = outer_fence._git_changed_and_untracked(root, base)
    assert {"a.txt", "b.txt", "c.txt", "d.txt", "new_staged.txt", "untracked dir/x y.txt"} <= set(changed)
    assert "ignored.txt" not in changed


def test_fence_git_failure_raises_and_run_fence_fails_closed(tmp_path: Path) -> None:
    root = tmp_path / "fence"
    _init_git(root)
    _commit_file(root, "unit/a.txt", "a\n", "base")
    bad_base = "f" * 40
    with pytest.raises(RuntimeError):
        outer_fence._git_changed_and_untracked(root, bad_base)
    res = outer_fence.run_outer_fence(root, "T-FENCE", bad_base, "unit", reset_on_violation=False)
    assert res["status"] == "TAMPER_ABORT" and res["exit_code"] == 30
    assert res["rule_id"] == "FENCE-GIT-ERROR" and res["changed_files"] == []
    assert res["violations"][0]["rule_id"] == "FENCE-GIT-ERROR" and res["violations"][0]["message"]


def test_fence_not_a_git_repo_fails_closed(tmp_path: Path) -> None:
    root = tmp_path / "plain"
    root.mkdir()
    res = outer_fence.run_outer_fence(root, "T-FENCE", "HEAD", "unit", reset_on_violation=False)
    assert res["rule_id"] == "FENCE-GIT-ERROR" and res["exit_code"] == 30


def test_fence_rename_out_of_forbidden_path_is_flagged(tmp_path: Path) -> None:
    root = tmp_path / "fence"
    _init_git(root)
    base = _commit_file(root, ".github/workflow.yml", "x\n", "base")
    (root / "unit").mkdir()
    _git_out(root, "mv", ".github/workflow.yml", "unit/workflow.yml")
    res = outer_fence.run_outer_fence(root, "T-FENCE", base, "unit", reset_on_violation=False)
    assert res["status"] == "TAMPER_ABORT" and res["rule_id"] == "FENCE-SCOPE-001"
    assert any(v.get("path") == ".github/workflow.yml" for v in res["violations"])


def test_fence_in_scope_change_has_no_scope_violation(tmp_path: Path) -> None:
    root = tmp_path / "fence"
    _init_git(root)
    base = _commit_file(root, "unit/a.txt", "a\n", "base")
    (root / "unit" / "a.txt").write_text("a2\n", encoding="utf-8", newline="\n")
    assert outer_fence._git_changed_and_untracked(root, base) == ["unit/a.txt"]


class _PipelineHooks:
    def __init__(self, *, full: Any = None, teardown: Any = None) -> None:
        self.full = full
        self.teardown = teardown
        self.events: list[str] = []

    def __call__(self, plugins: list[Any], event: str, ctx: dict[str, Any]) -> list[dict[str, Any]]:
        self.events.append(event)
        behavior = self.full if event == "VerifyFull" else self.teardown if event == "VerifyTeardown" else None
        if isinstance(behavior, Exception):
            raise behavior
        return list(behavior or [])


def _pipeline(tmp_path: Path, hooks: _PipelineHooks, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], dict[str, Any] | None]:
    monkeypatch.setattr(full_tier, "_invoke_event", hooks)
    return full_tier._execute_plugin_pipeline(tmp_path, "u1", {"ui_probe": {"mode": "backend_only"}}, FullOptions(task_id="T-FT"))


def test_full_tier_clean_pipeline_passes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hooks = _PipelineHooks(full=[{"status": "PASS"}], teardown=[{"orphaned_dbs": 0}])
    state, fail = _pipeline(tmp_path, hooks, monkeypatch)
    assert fail is None and state["teardown_observed"] is True
    assert hooks.events == ["VerifyFull", "VerifyTeardown"]


def test_full_tier_primary_exception_is_not_swallowed_and_teardown_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hooks = _PipelineHooks(full=ZeroDivisionError("primary boom"), teardown=[{"orphaned_dbs": 0}])
    with pytest.raises(ZeroDivisionError, match="primary boom"):
        _pipeline(tmp_path, hooks, monkeypatch)
    assert "VerifyTeardown" in hooks.events


def test_full_tier_primary_exception_survives_teardown_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hooks = _PipelineHooks(full=ZeroDivisionError("primary boom"), teardown=[{"status": "FAIL", "message": "td"}])
    with pytest.raises(ZeroDivisionError, match="primary boom"):
        _pipeline(tmp_path, hooks, monkeypatch)


def test_full_tier_primary_fail_is_returned_when_teardown_ok(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hooks = _PipelineHooks(full=[{"status": "FAIL", "rule_id": "X-FAIL", "message": "m"}], teardown=[{"orphaned_dbs": 0}])
    _state, fail = _pipeline(tmp_path, hooks, monkeypatch)
    assert fail is not None and fail["active_goal"]["rule_id"] == "X-FAIL"


def test_full_tier_teardown_failure_returns_teardown_unproved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hooks = _PipelineHooks(full=[{"status": "PASS"}], teardown=[{"status": "FAIL", "message": "db leaked"}])
    _state, fail = _pipeline(tmp_path, hooks, monkeypatch)
    assert fail is not None and fail["active_goal"]["rule_id"] == "TEARDOWN-UNPROVED"
    assert "db leaked" in fail["active_goal"]["message"]


def test_full_tier_teardown_failure_overrides_primary_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hooks = _PipelineHooks(full=[{"status": "FAIL", "rule_id": "X-FAIL"}], teardown=OSError("cannot clean"))
    _state, fail = _pipeline(tmp_path, hooks, monkeypatch)
    assert fail is not None and fail["active_goal"]["rule_id"] == "TEARDOWN-UNPROVED"


def test_full_tier_has_no_return_inside_finally() -> None:
    tree = ast.parse((REPO_ROOT / "harness" / "core" / "verify" / "full_tier.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Try):
            assert not [n for stmt in node.finalbody for n in ast.walk(stmt) if isinstance(n, ast.Return)]


# ===========================================================================
# Part D (Items 8-11): migration_check, standards/sync, i18n_sync, policy_solver
# ===========================================================================
def _load_migration_check() -> Any:
    path = REPO_ROOT / "harness" / "plugins" / "odoo-stack" / "scripts" / "verify_pkg" / "migration_check.py"
    return load_module_from_path(path, mod_name="_w2d_migration_check", contain_within=path.parent)


def _load_i18n_sync() -> Any:
    path = REPO_ROOT / "harness" / "plugins" / "odoo-i18n" / "scripts" / "i18n_sync.py"
    return load_module_from_path(path, mod_name="_w2d_i18n_sync", contain_within=path.parent)


def test_migration_check_reads_runs_receipts_and_ignores_legacy_ledger(tmp_path: Path) -> None:
    mig = _load_migration_check()
    # Legacy banned ledger must be ignored completely.
    (tmp_path / ".harness").mkdir(parents=True)
    (tmp_path / ".harness" / "deploy_ledger.jsonl").write_text(
        json.dumps({"receipt_seq": 99, "target_unit": "u1", "target_env": "staging", "status": "DEPLOYED", "deployed_version": "19.0.9.0.0"}) + "\n",
        encoding="utf-8",
    )
    assert mig.resolve_baseline_version({"target_unit": "u1", "target_env": "staging"}, tmp_path) == (None, 0)

    r1 = tmp_path / ".harness" / "runs" / "T-1" / "deploy_receipt.staging.json"
    r2 = tmp_path / ".harness" / "runs" / "T-2" / "deploy_receipt.staging.json"
    r1.parent.mkdir(parents=True)
    r2.parent.mkdir(parents=True)
    r1.write_text(
        json.dumps({"receipt_seq": 1, "target_unit": "u1", "target_env": "staging", "status": "DEPLOYED", "deployed_version": "19.0.1.0.0"}),
        encoding="utf-8",
    )
    r2.write_text(
        json.dumps({"receipt_seq": 2, "target_unit": "u1", "target_env": "staging", "status": "DEPLOYED", "deployed_version": "19.0.2.0.0"}),
        encoding="utf-8",
    )
    assert mig.resolve_baseline_version({"target_unit": "u1", "target_env": "staging"}, tmp_path) == ("19.0.2.0.0", 0)

    r3 = tmp_path / ".harness" / "runs" / "T-3" / "deploy_receipt.staging.json"
    r3.parent.mkdir(parents=True)
    r3.write_text(
        json.dumps({"receipt_seq": 3, "target_unit": "u1", "target_env": "staging", "status": "ROLLED_BACK", "rollback_target_version": "19.0.1.0.0"}),
        encoding="utf-8",
    )
    assert mig.resolve_baseline_version({"target_unit": "u1", "target_env": "staging"}, tmp_path) == ("19.0.1.0.0", 0)

    r4 = tmp_path / ".harness" / "runs" / "T-4" / "deploy_receipt.staging.json"
    r4.parent.mkdir(parents=True)
    r4.write_text(
        json.dumps({"receipt_seq": 4, "target_unit": "u1", "target_env": "staging", "status": "ROLLBACK_FAILED"}),
        encoding="utf-8",
    )
    assert mig.resolve_baseline_version({"target_unit": "u1", "target_env": "staging"}, tmp_path) == (None, 2)


@pytest.mark.parametrize("bad_body", ["{not-json", '["not-a-dict"]'])
def test_migration_check_fails_closed_on_malformed_receipt(tmp_path: Path, bad_body: str) -> None:
    mig = _load_migration_check()
    bad = tmp_path / ".harness" / "runs" / "T-BAD" / "deploy_receipt.staging.json"
    bad.parent.mkdir(parents=True)
    bad.write_text(bad_body, encoding="utf-8")
    assert mig.resolve_baseline_version({"target_unit": "u1", "target_env": "staging"}, tmp_path) == (None, 2)


def test_crawl_standards_rejects_invalid_sid_and_allows_valid(tmp_path: Path) -> None:
    vroot = tmp_path / "harness" / "standards" / "versions" / "19.0"
    (vroot / "references").mkdir(parents=True)
    sources = {
        "version": "19.0",
        "sources": [
            {"id": "../escape", "url": "https://example.invalid/bad1"},
            {"id": "a/b", "url": "https://example.invalid/bad2"},
            {"id": ".hidden", "url": "https://example.invalid/bad3"},
            {"id": "backend_orm", "url": "https://example.invalid/ok"},
        ],
        "snapshots": {},
    }
    (vroot / "sources.yaml").write_text(yaml.safe_dump(sources, sort_keys=False), encoding="utf-8", newline="\n")
    summary = standards_sync.crawl_standards_references(
        "19.0",
        tmp_path,
        opts=standards_sync.SyncOptions(version="19.0", offline=False, crawl=True),
        fetcher=lambda _url, _timeout: "<html><body>models.Constraint</body></html>",
    )
    assert summary.fetched == 1
    assert set(summary.failed) == {"../escape", "a/b", ".hidden"}
    assert (vroot / "references" / "backend_orm.txt").is_file()
    assert not (vroot / "escape.txt").exists()


def test_update_config_odoo_version_preserves_top_level_version(tmp_path: Path) -> None:
    cfg = tmp_path / "harness" / "config.yaml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(
        'version: "2.0-pipeline"\n\nplugins:\n  odoo_stack:\n    version: "18.0"\n',
        encoding="utf-8",
        newline="\n",
    )
    assert standards_sync.update_config_odoo_version(tmp_path, "19.0") is True
    loaded = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    assert loaded["version"] == "2.0-pipeline"
    assert loaded["plugins"]["odoo_stack"]["version"] == "19.0"
    assert standards_sync.update_config_odoo_version(tmp_path, "19.0") is False

    cfg.write_text('version: "2.0-pipeline"\n\nplugins:\n  odoo_stack:\n    version: "auto"\n', encoding="utf-8", newline="\n")
    assert standards_sync.update_config_odoo_version(tmp_path, "19.0") is False
    assert yaml.safe_load(cfg.read_text(encoding="utf-8"))["version"] == "2.0-pipeline"

    cfg.write_text(
        'version: "2.0-pipeline"\n\nplugins:\n  ba_pipeline:\n    version: "18.0"\n',
        encoding="utf-8",
        newline="\n",
    )
    assert standards_sync.update_config_odoo_version(tmp_path, "19.0") is False
    assert yaml.safe_load(cfg.read_text(encoding="utf-8"))["version"] == "2.0-pipeline"


def test_i18n_sync_supports_apps_and_rejects_traversal(tmp_path: Path) -> None:
    sync_mod = _load_i18n_sync()
    apps_addon = tmp_path / "02_modules" / "apps" / "my_app"
    (apps_addon / "models").mkdir(parents=True)
    (apps_addon / "models" / "m.py").write_text('from odoo import _\nX = _("App Label")\n', encoding="utf-8")
    res = sync_mod.sync_i18n(tmp_path, "my_app", locales=["vi_VN"])
    assert res["status"] == "SYNCED"
    assert "App Label" in (apps_addon / "i18n" / "my_app.pot").read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="invalid target_unit"):
        sync_mod.sync_i18n(tmp_path, "../evil", locales=["vi_VN"])
    with pytest.raises(ValueError, match="invalid task_id"):
        sync_mod.sync_i18n(tmp_path, "my_app", locales=["vi_VN"], task_id="../evil")


def test_i18n_sync_scopes_pot_diff_to_matching_task(tmp_path: Path) -> None:
    sync_mod = _load_i18n_sync()
    addon = tmp_path / "02_modules" / "custom" / "unit_a"
    (addon / "models").mkdir(parents=True)
    (addon / "models" / "m.py").write_text('from odoo import _\nX = _("Own")\n', encoding="utf-8")

    own_run = tmp_path / ".harness" / "runs" / "T-A"
    other_run = tmp_path / ".harness" / "runs" / "T-B"
    own_run.mkdir(parents=True)
    other_run.mkdir(parents=True)
    (own_run / "i18n_pot_diff.txt").write_text("MISSING_MSGID: FromTaskA\n", encoding="utf-8")
    (own_run / "i18n_report.json").write_text(json.dumps({"target_unit": "unit_a"}), encoding="utf-8")
    (other_run / "i18n_pot_diff.txt").write_text("MISSING_MSGID: FromOtherUnit\n", encoding="utf-8")
    (other_run / "i18n_report.json").write_text(json.dumps({"target_unit": "unit_b"}), encoding="utf-8")

    sync_mod.sync_i18n(tmp_path, "unit_a", locales=["vi_VN"], task_id="T-A")
    pot_explicit = (addon / "i18n" / "unit_a.pot").read_text(encoding="utf-8")
    assert "FromTaskA" in pot_explicit and "FromOtherUnit" not in pot_explicit

    # Fresh run without explicit task_id matches only i18n_report.json with target_unit == unit_a.
    (addon / "i18n" / "unit_a.pot").unlink()
    sync_mod.sync_i18n(tmp_path, "unit_a", locales=["vi_VN"])
    pot_auto = (addon / "i18n" / "unit_a.pot").read_text(encoding="utf-8")
    assert "FromTaskA" in pot_auto and "FromOtherUnit" not in pot_auto


def test_i18n_plugin_manifest_and_policy_solver_mutating_paths() -> None:
    manifest = json.loads((REPO_ROOT / "harness" / "plugins" / "odoo-i18n" / "plugin.json").read_text(encoding="utf-8"))
    sync_rule = next(r for r in manifest["allowed_commands"] if "i18n sync" in r.get("allow_subcommand", []))
    assert sync_rule["scoped_mutating"] is True
    assert sync_rule["allow_unit_arg"] is True
    assert sync_rule["mutating_paths"]
    assert "require_paths" not in sync_rule and "allow_paths" not in sync_rule

    solver = z3.Solver()
    ok_rules = [
        {"cmd": "odoo-harness", "allow_flags": ["--json"], "scoped_mutating": True, "mutating_paths": ["u/i18n/*.po"]}
    ]
    assert policy_solver._check_command_rules(ok_rules, z3, solver) == []

    bad_rules = [
        {"cmd": "bad-empty", "allow_flags": [], "scoped_mutating": True},
        {"cmd": "bad-brace", "allow_flags": [], "scoped_mutating": True, "mutating_paths": ["u/{a,b}.po"]},
    ]
    errs = policy_solver._check_command_rules(bad_rules, z3, solver)
    assert any("bad-empty" in e and "bad_mutating=True" in e for e in errs)
    assert any("bad-brace" in e and "u/{a,b}.po" in e for e in errs)

    hooks = {"odoo-guardrails": {"PreToolUse": [{"matcher": "write_file|edit_file|read_file|run_command"}]}}
    overlap_rules = [{"cmd": "ov", "scoped_mutating": True, "mutating_paths": ["secret/**"]}]
    ov_errs = policy_solver._check_hooks_and_write_scope(hooks, overlap_rules, ["secret/**"], (z3, solver))
    assert any("write_scope_overlap" in e and "secret/**" in e for e in ov_errs)


# ===========================================================================
# Part E (Items 12-14): install manifest, mutated hashes, plugins, hook root
# ===========================================================================
DOCKER_PROD_FILES = (
    "docker/.env.example",
    "docker/odoo.prod.conf.template",
    "docker/RUNBOOK.md",
    "docker/scripts/backup.sh",
    "docker/scripts/rollback.sh",
    "docker/scripts/upgrade.sh",
)
HOOK_MODULES = (stop_gate, post_edit_lint, session_start)
MUTATED_RELS = ("harness/config.yaml", ".pylintrc-mandatory", ".pylintrc", "pyproject.toml")


def _hook_id(module: object) -> str:
    return module.__name__.rsplit(".", 1)[-1]


def test_install_files_txt_lists_prod_docker_assets_with_lf() -> None:
    raw = (REPO_ROOT / "scripts" / "harness-install-files.txt").read_bytes()
    assert b"\r" not in raw
    listed = set(raw.decode("utf-8").splitlines())
    assert set(DOCKER_PROD_FILES) <= listed


def test_expand_install_manifest_resolves_prod_docker_assets() -> None:
    manifest = expand_install_manifest(REPO_ROOT)
    for rel in DOCKER_PROD_FILES:
        assert (REPO_ROOT / rel).is_file()
        assert rel in manifest


def test_install_manifest_without_prod_entries_omits_them(tmp_path: Path) -> None:
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "harness-install-files.txt").write_text("AGENTS.md\n", encoding="utf-8", newline="\n")
    (tmp_path / "AGENTS.md").write_text("# A\n", encoding="utf-8", newline="\n")
    manifest = expand_install_manifest(tmp_path)
    assert not set(DOCKER_PROD_FILES) & set(manifest)


def test_install_copies_prod_docker_assets_to_consumer(tmp_path: Path) -> None:
    target = tmp_path / "consumer"
    report = install_or_update(REPO_ROOT, target)
    assert report.ok
    for rel in DOCKER_PROD_FILES:
        assert (target / rel).is_file()
    assert b"\r" not in (target / "docker/scripts/backup.sh").read_bytes()


def test_install_manifest_hash_matches_mutated_files_on_disk(tmp_path: Path) -> None:
    target = tmp_path / "consumer"
    report = install_or_update(REPO_ROOT, target, opts=InstallOptions(odoo_version="17.0"))
    assert report.ok
    files = json.loads((target / PROVENANCE_REL).read_text(encoding="utf-8"))["files"]
    checked = [rel for rel in MUTATED_RELS if rel in files and (target / rel).is_file()]
    assert "harness/config.yaml" in checked
    assert "pyproject.toml" in checked
    for rel in checked:
        assert files[rel] == _sha256_bytes((target / rel).read_bytes()), rel


def test_update_after_install_reports_no_conflicts_for_mutated_files(tmp_path: Path) -> None:
    target = tmp_path / "consumer"
    install_or_update(REPO_ROOT, target, opts=InstallOptions(odoo_version="17.0"))
    again = install_or_update(
        REPO_ROOT, target, opts=InstallOptions(odoo_version="17.0", is_update=True)
    )
    assert again.ok
    assert not set(MUTATED_RELS) & set(again.conflicts)


def test_refresh_mutated_manifest_skips_conflicts_missing_and_untracked(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("new\n", encoding="utf-8", newline="\n")
    (tmp_path / ".pylintrc").write_text("conflict-content\n", encoding="utf-8", newline="\n")
    manifest = {
        "pyproject.toml": "stale",
        ".pylintrc": "stale",
        "harness/config.yaml": "stale",
    }
    installer_mod._refresh_mutated_manifest(tmp_path, manifest, [".pylintrc"])
    assert manifest["pyproject.toml"] == _sha256_bytes(b"new\n")
    assert manifest[".pylintrc"] == "stale"
    assert manifest["harness/config.yaml"] == "stale"
    assert ".pylintrc-mandatory" not in manifest


def test_sync_projects_forwards_plugins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    reg = tmp_path / "projects.yaml"
    register_project(ProjectEntry(name="p1", path=str(proj), version="19.0"), registry_path=reg)
    seen: list[InstallOptions] = []

    def fake_install(source_root: Path, target_root: Path, *, opts: InstallOptions | None = None):
        assert opts is not None
        seen.append(opts)
        return SimpleNamespace(ok=True, to_dict=lambda: {})

    monkeypatch.setattr(projects_mod, "install_or_update", fake_install)
    results = sync_projects(
        tmp_path,
        opts=InstallOptions(mode="merge", is_update=True, plugins=("odoo-stack", "agy")),
        registry_path=reg,
    )
    assert all(r.ok for r in results)
    assert [o.plugins for o in seen] == [("odoo-stack", "agy")]
    assert seen[0].odoo_version == "19.0"


def test_sync_projects_default_plugins_stay_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    reg = tmp_path / "projects.yaml"
    register_project(ProjectEntry(name="p1", path=str(proj)), registry_path=reg)
    seen: list[InstallOptions] = []

    def fake_install(source_root: Path, target_root: Path, *, opts: InstallOptions | None = None):
        assert opts is not None
        seen.append(opts)
        return SimpleNamespace(ok=True, to_dict=lambda: {})

    monkeypatch.setattr(projects_mod, "install_or_update", fake_install)
    sync_projects(tmp_path, registry_path=reg)
    assert [o.plugins for o in seen] == [None]


@pytest.mark.parametrize("module", HOOK_MODULES, ids=_hook_id)
def test_hook_repo_root_resolves_from_cwd_config_yaml(
    module: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "harness").mkdir()
    (tmp_path / "harness" / "config.yaml").write_text("{}\n", encoding="utf-8", newline="\n")
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    monkeypatch.chdir(nested)
    assert module._repo_root() == tmp_path.resolve()


@pytest.mark.parametrize("module", HOOK_MODULES, ids=_hook_id)
def test_hook_repo_root_resolves_from_cwd_hooks_json(
    module: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents" / "hooks.json").write_text("{}\n", encoding="utf-8", newline="\n")
    nested = tmp_path / "x"
    nested.mkdir()
    monkeypatch.chdir(nested)
    assert module._repo_root() == tmp_path.resolve()


@pytest.mark.parametrize("module", HOOK_MODULES, ids=_hook_id)
def test_hook_repo_root_falls_back_to_source_checkout(
    module: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.chdir(empty)
    expected = Path(module.__file__).resolve().parents[2]
    assert module._repo_root() == expected
