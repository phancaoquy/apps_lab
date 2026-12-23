"""Lead accepts only scoped, current, host-verified T-019 peer handbacks."""

import hashlib
import importlib.util
import os
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "harness/plugins/paseo-slp/scripts/handback.py"
)


def _module():
    spec = importlib.util.spec_from_file_location("t019_handback", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _case(tmp_path):
    unit = "02_modules/apps/alpha"
    path = tmp_path / unit / "models" / "alpha.py"
    path.parent.mkdir(parents=True)
    path.write_text("old\n", encoding="utf-8")
    baseline = {
        path.relative_to(tmp_path).as_posix(): hashlib.sha256(b"old\n").hexdigest()
    }
    path.write_text("new\n", encoding="utf-8")
    handback = {
        "schema_version": 1,
        "task_id": "T-019-A",
        "target_unit": "alpha",
        "base_commit": "a" * 40,
        "status": "PASS",
        "changed_files": [f"{unit}/models/alpha.py"],
        "artifact_refs": [],
    }
    expected = {
        "task_id": "T-019-A",
        "target_unit": "alpha",
        "base_commit": "a" * 40,
        "unit_path": unit,
        "files": baseline,
    }
    return expected, handback


def test_valid_handback_requires_trusted_verify(tmp_path):
    expected, handback = _case(tmp_path)
    verify = lambda target: (
        0,
        {"status": "PASS", "remaining_goals": 0, "scope": target},
    )
    assert _module().accept_handback(tmp_path, handback, expected, verify) == "ACCEPTED"


def test_trusted_verify_must_report_exact_scope(tmp_path):
    expected, handback = _case(tmp_path)
    verify = lambda _: (0, {"status": "PASS", "remaining_goals": 0, "scope": "beta"})
    with pytest.raises(ValueError, match="omitted target"):
        _module().accept_handback(tmp_path, handback, expected, verify)


@pytest.mark.parametrize(
    "field,value",
    [
        ("base_commit", "b" * 40),
        ("task_id", "T-019-B"),
        ("target_unit", "beta"),
        ("status", "FAIL"),
    ],
)
def test_wrong_identity_or_status_is_rejected(tmp_path, field, value):
    expected, handback = _case(tmp_path)
    handback[field] = value
    with pytest.raises(ValueError):
        _module().accept_handback(tmp_path, handback, expected, lambda _: None)


def test_out_of_scope_file_is_rejected(tmp_path):
    expected, handback = _case(tmp_path)
    other = tmp_path / "02_modules/apps/beta/models/beta.py"
    other.parent.mkdir(parents=True)
    other.write_text("escape\n", encoding="utf-8")
    handback["changed_files"].append(other.relative_to(tmp_path).as_posix())
    with pytest.raises(ValueError, match="scope"):
        _module().accept_handback(tmp_path, handback, expected, lambda _: None)


def test_out_of_scope_empty_directory_is_rejected(tmp_path):
    expected, handback = _case(tmp_path)
    (tmp_path / "sibling").mkdir()
    with pytest.raises(ValueError, match="scope"):
        _module().accept_handback(tmp_path, handback, expected, lambda _: None)


@pytest.mark.parametrize(
    "relative",
    ["APPROVED.lock", "tests/golden/case.json", "tests/ac/case.json"],
)
def test_protected_reported_paths_are_rejected(tmp_path, relative):
    expected, handback = _case(tmp_path)
    handback["changed_files"] = [f"{expected['unit_path']}/{relative}"]
    with pytest.raises(ValueError, match="scope"):
        _module().accept_handback(tmp_path, handback, expected, lambda _: None)


@pytest.mark.parametrize("relative", ["tests/golden", "tests/ac"])
def test_protected_peer_directories_are_rejected(tmp_path, relative):
    expected, _handback = _case(tmp_path)
    directory = tmp_path / expected["unit_path"] / relative
    directory.mkdir(parents=True)
    with pytest.raises(ValueError, match="protected peer directory"):
        _module()._current_files(tmp_path, expected["unit_path"])


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO unavailable")
def test_special_peer_file_is_rejected(tmp_path):
    expected, handback = _case(tmp_path)
    os.mkfifo(tmp_path / expected["unit_path"] / "unexpected.fifo")
    with pytest.raises(ValueError, match="special"):
        _module().accept_handback(tmp_path, handback, expected, lambda _: None)


def test_failed_trusted_verify_is_rejected(tmp_path):
    expected, handback = _case(tmp_path)
    verify = lambda _: (1, {"status": "FAIL", "remaining_goals": 1})
    with pytest.raises(ValueError, match="verify"):
        _module().accept_handback(tmp_path, handback, expected, verify)


def test_extra_handback_field_is_rejected(tmp_path):
    expected, handback = _case(tmp_path)
    handback["extra"] = "not permitted"
    with pytest.raises(ValueError, match="fields"):
        _module().accept_handback(tmp_path, handback, expected, lambda _: None)


@pytest.mark.parametrize(
    "field,value", [("changed_files", [None]), ("artifact_refs", [42])]
)
def test_malformed_path_fields_are_rejected(tmp_path, field, value):
    expected, handback = _case(tmp_path)
    handback[field] = value
    with pytest.raises(ValueError, match="scope"):
        _module().accept_handback(tmp_path, handback, expected, lambda _: None)
