"""Wave 3 cleanup and active plugin config contracts."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from types import SimpleNamespace

import yaml

from harness.checks.ac_lint import check_ac_quality
from harness.checks.ba_diagram_gate import (
    check_ba_gate,
    check_open_questions,
    collect_lock_targets,
    detect_spec_kind,
)
from harness.checks.spec_check import check_spec_for_addon
from harness.config import (
    DEFAULT_HARNESS_CONFIG,
    get_base_dir,
    get_effective_edition,
    get_enterprise_dir,
)
from harness.core.checks.anti_gaming import check_lean_sorry
from harness.core.checks.loc_budget import (
    DiffCheckOptions,
    check_diff_loc,
    check_feature_loc,
)
from harness.core.debug_gate import (
    debug_propose,
    debug_repro,
    debug_start,
    debug_verify,
    list_debug_sessions,
)
from harness.core.plugin_loader import scan_core_imports
from harness.runner import _GateContext, _gate_spec_traceability
from harness.standards import get_effective_odoo_version

REPO_ROOT = Path(__file__).resolve().parents[1]
LEGACY_TOP_LEVEL = {
    "odoo", "architecture", "anti_slop", "inner_loop", "pre_commit",
    "code_organization", "ba_gate", "ac_quality", "risk", "english_ste100",
    "evidence", "staging", "deploy",
}
DELETED = (
    "harness/plugins/verifiers/cedar_policy/schema_merge.py",
    "harness/plugins/paseo-slp/worker/bridge_opencode.py",
    "harness/plugins/paseo-slp/worker/Dockerfile.opencode",
    ".paseo-slp/s3-opencode-manifest.json",
    "harness/checks/anti_gaming.py",
    "harness/checks/loc_budget.py",
    "harness/checks/debug_gate.py",
)


def test_legacy_config_sections_are_absent() -> None:
    cfg = yaml.safe_load((REPO_ROOT / "harness/config.yaml").read_text(encoding="utf-8"))
    for item in (cfg, DEFAULT_HARNESS_CONFIG):
        assert not LEGACY_TOP_LEVEL.intersection(item)
        assert not {"identity_source", "hash_spec_md", "nodes"}.intersection(item["hitl"])
        assert "locked_artifact_types" not in item["memory_integrity"]
        assert item["stage2"] == {"enabled": False}
        assert "stages" not in item["pipeline"]
        assert "agent_forbidden_commands" not in item["hitl"]
        assert item["plugins"]["odoo_stack"]["version"] == "auto"
        assert item["plugins"]["ba_pipeline"]["required_diagrams_by_kind"]["data_only"] == ["erd.mmd"]


def test_legacy_odoo_settings_are_ignored(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("ODOO_EDITION", raising=False)
    base = tmp_path / "01_base"
    (base / "community").mkdir(parents=True)
    (base / "enterprise").mkdir()
    cfg = {
        "odoo": {"edition": "enterprise", "base_dir": "wrong", "enterprise_dir": "wrong", "version": "18.0"},
        "plugins": {"odoo_stack": {"edition": "community", "core_base_dir": "01_base", "version": "19.0"}},
    }
    assert get_effective_edition(tmp_path, cfg) == "community"
    assert get_base_dir(tmp_path, cfg) == base / "community"
    assert get_enterprise_dir(tmp_path, cfg) == base / "enterprise"
    assert get_effective_odoo_version(tmp_path, cfg) == "19.0"


def test_deleted_files_and_stale_references_are_absent() -> None:
    assert all(not (REPO_ROOT / rel).exists() for rel in DELETED)
    assert "load_sibling" not in (
        REPO_ROOT / "harness/plugins/odoo-stack/dep_pkg/base_integrity.py"
    ).read_text(encoding="utf-8")
    for rel in ("harness/plugins/paseo-slp/scripts/probe_dsh_live.py", "scripts/probes/probe_s3_dsh_peer.py"):
        assert "/mnt/c/Users/caoqu" not in (REPO_ROOT / rel).read_text(encoding="utf-8")
    protocol = (REPO_ROOT / ".paseo-slp/workspace-protocol.md").read_text(encoding="utf-8")
    assert "debug propose" not in protocol
    resources = (REPO_ROOT / "RESOURCES.md").read_text(encoding="utf-8")
    for raw in re.findall(r"\]\(([^)]+)\)", resources):
        target = raw.split("#", 1)[0]
        if target and not re.match(r"^[a-z]+://", target):
            assert (REPO_ROOT / target).is_file(), target


def test_canonical_spec_precedes_flat_spec(tmp_path: Path) -> None:
    specs = tmp_path / "docs/02_specs"
    canonical = specs / "demo" / "demo.md"
    canonical.parent.mkdir(parents=True)
    canonical.write_text(
        "# Demo\nKind: bugfix\n## Problem Statement\nA defect.\n"
        "## Module Scope\nDemo.\n## Security & Multi-Company\nNone.\n"
        "## Acceptance Criteria\n- [ ] **AC-01**: Given a user, when they act, then the system responds.\n",
        encoding="utf-8", newline="\n",
    )
    (specs / "demo.md").write_text("Kind: workflow\n## Open Questions\n- [ ] [OQ] unresolved\n", encoding="utf-8", newline="\n")
    addon = tmp_path / "02_modules/custom/demo"
    (addon / "tests").mkdir(parents=True)
    (addon / "tests/test_demo.py").write_text("# AC-01\ndef test_demo():\n    assert True\n", encoding="utf-8", newline="\n")
    assert detect_spec_kind("demo", tmp_path) == "bugfix"
    assert check_open_questions("demo", tmp_path) == []
    assert check_ba_gate("demo", tmp_path, require_lock=False) == []
    assert any(path == canonical for _, path in collect_lock_targets("demo", tmp_path))
    assert check_spec_for_addon("demo", addon, repo_root=tmp_path) == []
    report = check_ac_quality("demo", tmp_path)
    assert report.spec_path == "docs/02_specs/demo/demo.md"
    ctx = _GateContext(tmp_path, [addon], [str(addon)], False, sys.executable)
    gate = _gate_spec_traceability(ctx)
    assert gate.passed and not gate.skipped


def test_canonical_lock_precedes_legacy_lock(tmp_path: Path, monkeypatch) -> None:
    spec_dir = tmp_path / "docs/02_specs/demo"
    spec_dir.mkdir(parents=True)
    (spec_dir / "demo.md").write_text("Kind: bugfix\n", encoding="utf-8", newline="\n")
    (spec_dir / "approval_lock.json").write_text("{}\n", encoding="utf-8", newline="\n")
    (spec_dir / "ac_contract.json").write_text("{}\n", encoding="utf-8", newline="\n")
    (spec_dir / "APPROVED.lock").write_text("legacy\n", encoding="utf-8", newline="\n")
    calls: list[str] = []

    def fake_loader(*_args, **_kwargs):
        def verify(unit, _root, *, require_lock):
            assert require_lock is True
            calls.append(unit)
            return 1, [{"rule_id": "BA-LOCK-002", "severity": "ERROR", "path": "canonical", "line": 1, "message": "invalid"}]

        return SimpleNamespace(verify_approval_lock=verify)

    monkeypatch.setattr("harness.core.plugin_loader.load_module_from_path", fake_loader)
    violations = check_ba_gate("demo", tmp_path)
    assert calls == ["demo"]
    assert any(v.rule_id == "BA-LOCK-002" and v.path == "canonical" for v in violations)


def test_core_checks_and_debug_session(tmp_path: Path) -> None:
    assert scan_core_imports(REPO_ROOT) == []
    addon = tmp_path / "02_modules/custom/demo"
    addon.mkdir(parents=True)
    (addon / "model.py").write_text("def broken():\n    pass\n", encoding="utf-8", newline="\n")
    assert any(v["rule_id"].startswith("LEAN-SORRY") for v in check_lean_sorry(addon, repo_root=tmp_path))
    diff = "diff --git a/a.py b/a.py\n+++ b/a.py\n+value = 1\n"
    assert check_diff_loc(tmp_path, options=DiffCheckOptions(diff_text=diff)).added_loc == 1
    assert check_feature_loc(addon, tmp_path).mode == "feature"
    repro = tmp_path / "repro.py"
    repro.write_text("raise SystemExit(1)\n", encoding="utf-8", newline="\n")
    debug_start(tmp_path, "BUG-1", module="demo", details=(["AC-01"], "Repro fails"))
    debug_repro(tmp_path, "BUG-1", cmd=f"{Path(sys.executable).as_posix()} repro.py")
    debug_propose(tmp_path, "BUG-1", root_cause="Bad value", fix_plan="Fix value", impact_summary={})
    repro.write_text("raise SystemExit(0)\n", encoding="utf-8", newline="\n")
    assert debug_verify(tmp_path, "BUG-1")["status"] == "RESOLVED"
    assert len(list_debug_sessions(tmp_path)) == 1
