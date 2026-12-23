"""Tests for High-ROI harness hygiene gates, dynamic loader, and facade compatibility."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from harness import cli
from harness.checks import harness_hygiene, memory_lock, odoo19_structural
from harness.core.plugin_loader import ModuleContainmentError, load_module_from_path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_live_repo_passes_harness_hygiene() -> None:
    assert harness_hygiene.check_harness_sloc_cap(REPO_ROOT) == []
    assert harness_hygiene.check_single_dynamic_loader(REPO_ROOT) == []
    assert harness_hygiene.check_ruff_high_signal(REPO_ROOT) == []


def test_sloc_cap_rejects_oversized_file(tmp_path: Path) -> None:
    big = tmp_path / "harness" / "oversized.py"
    big.parent.mkdir(parents=True)
    big.write_text("\n".join(f"x_{i} = {i}" for i in range(1001)) + "\n", encoding="utf-8")
    viols = harness_hygiene.check_harness_sloc_cap(tmp_path)
    assert len(viols) == 1
    assert viols[0].rule_id == "HARNESS-SLOC-001"
    assert viols[0].path == "harness/oversized.py"


def test_single_loader_rejects_stray_spec_from_file_location(tmp_path: Path) -> None:
    stray = tmp_path / "harness" / "plugins" / "demo" / "bad.py"
    stray.parent.mkdir(parents=True)
    stray.write_text(
        "import importlib.util\nspec = importlib.util.spec_from_file_location('x', 'y.py')\n",
        encoding="utf-8",
    )
    viols = harness_hygiene.check_single_dynamic_loader(tmp_path)
    assert len(viols) == 1
    assert viols[0].rule_id == "HARNESS-LOADER-001"
    assert viols[0].path == "harness/plugins/demo/bad.py"


def test_load_module_from_path_enforces_containment(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("VALUE = 42\n", encoding="utf-8")
    with pytest.raises(ModuleContainmentError):
        load_module_from_path(outside, contain_within=allowed)


def test_load_module_from_path_supports_submodule_search_locations(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "dyn_pkg"
    pkg_dir.mkdir()
    init_py = pkg_dir / "__init__.py"
    init_py.write_text("TAG = 'ok'\n", encoding="utf-8")
    (pkg_dir / "helper.py").write_text("NUM = 7\n", encoding="utf-8")
    mod_name = "_test_dyn_pkg_hygiene"
    try:
        pkg = load_module_from_path(
            init_py,
            mod_name=mod_name,
            contain_within=pkg_dir,
            cache=True,
            submodule_search_locations=[str(pkg_dir)],
        )
        assert pkg.TAG == "ok"
        assert pkg.__path__ == [str(pkg_dir)]
        helper = load_module_from_path(
            pkg_dir / "helper.py",
            mod_name=f"{mod_name}.helper",
            contain_within=pkg_dir,
            cache=True,
        )
        assert helper.NUM == 7
    finally:
        import sys

        sys.modules.pop(f"{mod_name}.helper", None)
        sys.modules.pop(mod_name, None)


@pytest.mark.parametrize("has_tests", [False, True])
def test_premerge_gates_harness_hygiene_by_tests_harness_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    has_tests: bool,
) -> None:
    if has_tests:
        (tmp_path / "tests_harness").mkdir()
    monkeypatch.setattr(cli, "get_repo_root", lambda: tmp_path)
    monkeypatch.setattr(cli, "find_venv_bin", lambda name, _root: name)
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda cmd, **_kwargs: subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr=""),
    )
    args = cli.build_parser().parse_args(["premerge", "--json"])
    assert cli._cmd_premerge(args) == 0
    names = [step["step"] for step in json.loads(capsys.readouterr().out)["steps"]]
    assert ("harness-hygiene" in names) is has_tests
    if has_tests:
        assert names[0] == "pytest"
        assert names[1] == "harness-hygiene"


def test_facade_reexports_remain_compatible() -> None:
    assert callable(cli.main)
    assert callable(cli.build_parser)
    assert callable(cli._cmd_premerge)
    assert callable(memory_lock.approve_artifact)
    assert callable(memory_lock.check_memory_integrity)
    assert callable(memory_lock.validate_m3_acceptance_evidence)
    assert callable(memory_lock._check_approvals_ledger)
    assert callable(odoo19_structural.check_addons)
    assert callable(odoo19_structural.check_single_addon)
    assert callable(odoo19_structural.discover_addon_dirs)
    assert callable(odoo19_structural._extract_name_and_inherits)
    assert "Model" in odoo19_structural.ALL_MODEL_BASES


_SPLIT_SUBPACKAGE_PATHS = (
    "harness/cli_pkg/parsers.py",
    "harness/checks/memory_lock_pkg/m2_m3.py",
    "harness/checks/structural_pkg/runner.py",
    "harness/checks/check_types.py",
    "harness/checks/harness_hygiene.py",
)


def test_m2_arch_inputs_covers_split_subpackages() -> None:
    arch_inputs = memory_lock._m2_arch_inputs(REPO_ROOT, [])
    for rel_path in _SPLIT_SUBPACKAGE_PATHS:
        assert rel_path in arch_inputs


def test_install_manifest_covers_split_subpackages() -> None:
    from harness.installer import expand_install_manifest

    manifest_entries = expand_install_manifest(REPO_ROOT)
    for rel_path in _SPLIT_SUBPACKAGE_PATHS:
        assert rel_path in manifest_entries
