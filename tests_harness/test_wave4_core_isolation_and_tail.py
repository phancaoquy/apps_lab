"""Wave 4 core isolation and plugin tail contracts."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from jsonschema import Draft202012Validator

from harness.core.fsm.engine import stage_allowed_skills
from harness.core.fsm.resume import TaskRun
from harness.core.verify.fast_tier import resolve_unit_dir

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_harness_has_no_sys_path_mutation() -> None:
    matches = [path for path in (REPO_ROOT / "harness").rglob("*.py") if "sys.path" in path.read_text(encoding="utf-8")]
    assert matches == []


def test_core_and_cedar_have_no_stack_literals() -> None:
    for rel in (
        "harness/core/debug_gate.py", "harness/core/verify/fast_tier.py",
        "harness/core/fsm/resume.py", "harness/core/checks/anti_gaming.py",
    ):
        source = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "02_modules" not in source
        assert "ba-pipeline" not in source
    for rel in ("harness/plugins/verifiers/cedar_policy/run.py", "harness/plugins/verifiers/cedar_policy/vectors.py"):
        source = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "odoo-stack" not in source
        assert "odoo" not in source


def test_unit_path_glob_and_ba_kind(tmp_path: Path, monkeypatch) -> None:
    from harness.core.fsm import resume
    from harness.core.verify import fast_tier

    (tmp_path / "harness/plugins").mkdir(parents=True)
    (tmp_path / "harness/config.yaml").write_text("plugins: {}\n", encoding="utf-8")
    unit = tmp_path / "packages" / "sample"
    unit.mkdir(parents=True)
    stack = SimpleNamespace(plugin_id="any-stack", manifest={"unit_path_globs": ["packages/*"], "kind": "stack"})
    ba = SimpleNamespace(plugin_id="custom-ba", manifest={"kind": "ba"})
    monkeypatch.setattr(fast_tier, "load_enabled_plugins", lambda root: [stack])
    assert resolve_unit_dir(tmp_path, "sample", None) == unit.resolve()

    run = TaskRun(tmp_path, tmp_path, tmp_path, "sample", "T-W4")
    monkeypatch.setattr(resume, "load_enabled_plugins", lambda root: [ba])
    monkeypatch.setattr(resume, "_invoke_plugin_event", lambda *args, **kwargs: [{"plugin_id": "custom-ba", "exit_code": 0}])
    assert run.hook("AADR-01") == (0, [])
    monkeypatch.setattr(resume, "_invoke_plugin_event", lambda *args, **kwargs: [{"plugin_id": "other", "exit_code": 0}])
    code, failures = run.hook("AADR-01")
    assert code == 2
    assert "enabled BA validation provider" in failures[0]["message"]


def test_stack_manifest_contract_and_skills() -> None:
    schema = json.loads((REPO_ROOT / "harness/core/schemas/plugin.v1.json").read_text(encoding="utf-8"))
    manifest = json.loads((REPO_ROOT / "harness/plugins/odoo-stack/plugin.json").read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(manifest)
    for key in ("stage_skills", "run_feedback_globs", "release_allowlist_globs", "cedar_vectors"):
        assert manifest[key]
    assert {"odoo-auto-develop", "odoo-testing", "odoo-ui-design", "odoo-report-design"}.issubset(
        stage_allowed_skills(REPO_ROOT, "AADR04_EXEC_LOOP")
    )


def test_live_probes_are_outside_test_tree() -> None:
    assert list((REPO_ROOT / "tests_harness").glob("probe_s3_*.py")) == []
