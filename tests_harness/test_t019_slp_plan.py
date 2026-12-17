"""T-019 preview on a disposable profile through the public CLI."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml

from harness.cli import main
from harness.core.plugin_loader import load_enabled_plugins

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def profile(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text(
        "[project]\nname = 'slp-test'\n", encoding="utf-8"
    )
    schema_dir = tmp_path / "harness/core/schemas"
    schema_dir.mkdir(parents=True)
    shutil.copyfile(
        ROOT / "harness/core/schemas/plugin.v1.json", schema_dir / "plugin.v1.json"
    )
    shutil.copytree(
        ROOT / "harness/plugins/paseo-slp", tmp_path / "harness/plugins/paseo-slp"
    )
    (tmp_path / "harness/config.yaml").write_text(
        "enabled_plugins: [paseo-slp]\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _task(task_id, target_unit, depends_on=(), unit_path=None):
    return {
        "task_id": task_id,
        "target_unit": target_unit,
        "unit_path": unit_path or f"modules/{target_unit}",
        "depends_on": list(depends_on),
    }


def _request(path, tasks, *, completed=(), occupied=(), max_peers=2):
    path.write_text(
        json.dumps(
            {
                "tasks": tasks,
                "completed_tasks": list(completed),
                "occupied_units": list(occupied),
                "max_peers": max_peers,
            }
        ),
        encoding="utf-8",
    )


def test_preview_is_repeatable_and_respects_locks_dependencies_and_capacity(
    profile, capsys
):
    path = profile / "request.json"
    tasks = [
        _task("T-1", "alpha"),
        _task("T-2", "alpha"),
        _task("T-3", "beta", ["T-1"]),
        _task("T-4", "gamma"),
        _task("T-5", "delta"),
        _task("T-6", "epsilon"),
    ]
    _request(path, tasks, occupied=["GAMMA"])
    assert main(["slp", "plan", str(path)]) == 0
    first = capsys.readouterr().out
    _request(path, list(reversed(tasks)), occupied=["GAMMA"])
    assert main(["slp", "plan", str(path)]) == 0
    assert capsys.readouterr().out == first
    result = json.loads(first)
    assert result["mode"] == "preview"
    assert [row["task_id"] for row in result["assignments"]] == ["T-1", "T-5"]
    assert [row["reason"] for row in result["pending"]] == [
        "unit_occupied",
        "dependency_pending",
        "unit_occupied",
        "peer_limit",
    ]
    assert not (profile / ".harness").exists()
    assert not (profile / ".git").exists()


@pytest.mark.parametrize(
    ("tasks", "error"),
    [
        ([_task("T-1", "alpha", ["T-2"]), _task("T-2", "beta", ["T-1"])], "Cyclic"),
        ([_task("T-1", "alpha", ["T-2"])], "Unknown dependencies"),
        ([_task("T-1", "alpha"), _task("T-1", "alpha")], "Duplicate task ID"),
        ([_task("T-1", "alpha", unit_path="../alpha")], "repository-relative"),
        (
            [
                _task("T-1", "alpha"),
                _task("T-2", "beta", unit_path="modules/ALPHA/subdir"),
            ],
            "Overlapping units",
        ),
    ],
)
def test_preview_refuses_an_invalid_plan(profile, capsys, tasks, error):
    path = profile / "request.json"
    _request(path, tasks)
    assert main(["slp", "plan", str(path)]) == 2
    assert error in json.loads(capsys.readouterr().out)["message"]


def test_local_profile_enables_s3_plugins_while_stage2_is_deferred():
    enabled = {plugin.plugin_id for plugin in load_enabled_plugins(ROOT)}
    config = yaml.safe_load((ROOT / "harness/config.yaml").read_text(encoding="utf-8"))
    assert {"paseo-slp", "doc-pipeline"} <= enabled
    assert config["stage2"]["enabled"] is False
