"""Tests for LOC limits and low-level Python/Odoo + JS/OWL organization rules."""

from __future__ import annotations

import subprocess
from pathlib import Path

from harness.checks.odoo19_structural import check_addons
from harness.core.checks.loc_budget import (
    DiffCheckOptions,
    check_diff_loc,
    check_feature_loc,
)
from harness.runner import (
    _chunk_file_args,
    find_node_bin,
    find_venv_bin,
    run_static_gates,
)
from harness.scaffold import scaffold_module

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_addon(tmp_path: Path, name: str = "demo_org") -> Path:
    return scaffold_module(
        name,
        tier="custom",
        target_root=tmp_path,
        repo_root=REPO_ROOT,
    )


def _rule_ids(addon_dir: Path, *, severity: str | None = None) -> set[str]:
    viols = check_addons([addon_dir], repo_root=REPO_ROOT)
    return {
        v.rule_id for v in viols if severity is None or v.severity == severity
    }


def test_python_low_level_limits_and_exemptions(tmp_path: Path) -> None:
    """Enforce fn/class SLOC, inheritance, depth, params, and domain/ purity."""
    addon = _make_addon(tmp_path)
    long_body = "\n".join(f"        x_{i} = {i}" for i in range(62))
    class_methods = "\n".join(
        f"    def helper_{i}(self):\n        return {i}" for i in range(155)
    )
    models_file = addon / "models" / "demo_org.py"
    models_file.write_text(
        "from odoo import api, models\n\n\n"
        "class MixinOne:\n    pass\n\n\n"
        "class MixinTwo:\n    pass\n\n\n"
        "class MultiInherit(MixinOne, MixinTwo):\n    pass\n\n\n"
        "class HugeModel(models.Model):\n"
        '    _name = "demo.huge"\n'
        '    _description = "Huge Model"\n\n'
        "    def too_long(self):\n"
        f"{long_body}\n"
        "        return x_0\n\n"
        "    def too_deep(self, items):\n"
        "        if items:\n"
        "            for item in items:\n"
        "                if item:\n"
        "                    if item > 1:\n"
        "                        return item\n"
        "        return 0\n\n"
        "    def flat_elif_ok(self, code):\n"
        "        if code == 1:\n"
        "            return 'a'\n"
        "        elif code == 2:\n"
        "            return 'b'\n"
        "        elif code == 3:\n"
        "            return 'c'\n"
        "        elif code == 4:\n"
        "            return 'd'\n"
        "        return 'z'\n\n"
        "    def too_many_params(self, a, b, c, d):\n"
        "        return a + b + c + d\n\n"
        "    @api.model\n"
        "    def search_read(self, domain=None, fields=None, offset=0, limit=None):\n"
        "        return super().search_read(domain=domain, fields=fields)\n\n"
        f"{class_methods}\n",
        encoding="utf-8",
    )

    domain_dir = addon / "domain"
    domain_dir.mkdir()
    (domain_dir / "bad_rules.py").write_text(
        "from datetime import datetime\n"
        "import odoo\n\n"
        "def compute_bad(rec):\n"
        "    now = datetime.now()\n"
        "    return rec.env, rec.sudo(), odoo, now\n",
        encoding="utf-8",
    )

    viols = check_addons([addon], repo_root=REPO_ROOT)
    by_rule = {v.rule_id for v in viols}
    assert {
        "CODE-ORG-PY-001",
        "CODE-ORG-PY-002",
        "CODE-ORG-PY-003",
        "CODE-ORG-PY-004",
        "CODE-ORG-PY-005",
        "CODE-ORG-PY-006",
    }.issubset(by_rule)
    assert not any(
        v.rule_id == "CODE-ORG-PY-004" and "flat_elif_ok" in v.message for v in viols
    )
    assert not any(
        v.rule_id == "CODE-ORG-PY-005" and "search_read" in v.message for v in viols
    )


def test_ruff_enforces_low_level_limits_and_banned_apis(tmp_path: Path) -> None:
    """Verify .ruff.toml catches C901, PLR0912, PLR0913, PLR0915, and TID251."""
    bad_py = tmp_path / "bad_module.py"
    stmts = "\n".join(f"    v_{i} = {i}" for i in range(38))
    bad_py.write_text(
        "import requests\n\n"
        "def overloaded(a, b, c, d, e):\n"
        "    requests.get('https://example.com', timeout=5)\n"
        f"{stmts}\n"
        "    return a + b + c + d + e + v_0\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            find_venv_bin("ruff", REPO_ROOT),
            "check",
            "--config",
            str(REPO_ROOT / ".ruff.toml"),
            str(bad_py),
        ],
        cwd=str(REPO_ROOT),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
    )
    assert proc.returncode != 0
    assert "TID251" in proc.stdout
    assert "PLR0913" in proc.stdout
    assert "PLR0915" in proc.stdout


def _run_eslint_stdin(rel_path: str, source: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            find_node_bin("eslint", REPO_ROOT),
            "--config",
            str(REPO_ROOT / "eslint.config.cjs"),
            "--stdin",
            "--stdin-filename",
            rel_path,
        ],
        input=source,
        cwd=str(REPO_ROOT),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
    )


def test_js_owl_organization_and_real_eslint(tmp_path: Path) -> None:
    """Verify code_org.py and eslint.config.cjs enforce JS/OWL rules."""
    addon = _make_addon(tmp_path)
    (addon / "static" / "src" / "domain").mkdir(parents=True)
    (addon / "static" / "src" / "components").mkdir(parents=True)

    bad_domain_src = (
        'import {Component} from "@odoo/owl";\n'
        "export function impure(x) {\n"
        "  const now = Date.now();\n"
        "  window.alert(x);\n"
        "  return fetch('/api') + now + Component.name;\n"
        "}\n"
    )
    (addon / "static" / "src" / "domain" / "bad_domain.js").write_text(
        bad_domain_src,
        encoding="utf-8",
    )

    huge_methods = "\n".join(f"  m{i}() {{ return {i}; }}" for i in range(310))
    bad_panel_src = (
        'import {Component, useService} from "@odoo/owl";\n'
        "// TODO: remove workaround\n"
        "export class BadPanel extends Component {\n"
        "  setup() {\n"
        '    this.rpc = useService("rpc");\n'
        "    this.props.title = 'mutated';\n"
        "    document.body.innerHTML = '<p>x</p>';\n"
        "  }\n"
        "  tooComplex(a, b, c, d) {\n"
        "    if (a) { if (b) { if (c) { if (d) { return 1; } } } }\n"
        "    return fetch('/bad');\n"
        "  }\n"
        f"{huge_methods}\n"
        "}\n"
        "export class SecondPanel extends Component {}\n"
    )
    (addon / "static" / "src" / "components" / "bad_panel.js").write_text(
        bad_panel_src,
        encoding="utf-8",
    )

    rules = _rule_ids(addon, severity="ERROR")
    assert {
        "CODE-ORG-JS-001",
        "CODE-ORG-JS-002",
        "CODE-ORG-JS-003",
        "CODE-ORG-JS-004",
        "CODE-ORG-JS-005",
    }.issubset(rules)

    domain_proc = _run_eslint_stdin(
        "02_modules/custom/demo_org/static/src/domain/bad_domain.js",
        bad_domain_src,
    )
    panel_proc = _run_eslint_stdin(
        "02_modules/custom/demo_org/static/src/components/bad_panel.js",
        bad_panel_src,
    )
    assert domain_proc.returncode != 0
    assert panel_proc.returncode != 0
    domain_out = domain_proc.stdout + domain_proc.stderr
    panel_out = panel_proc.stdout + panel_proc.stderr
    assert "no-restricted-imports" in domain_out
    assert "no-restricted-globals" in domain_out
    assert "max-classes-per-file" in panel_out
    assert "max-depth" in panel_out
    assert "max-params" in panel_out
    assert "no-restricted-syntax" in panel_out


def test_file_feature_sloc_and_test_ratio_rules(tmp_path: Path) -> None:
    """Enforce 500/1000 file SLOC, 2500/4000 feature SLOC, and >=0.8 test ratio."""
    addon = _make_addon(tmp_path)
    lines_600 = "\n".join(f"VALUE_{i} = {i}" for i in range(520))
    (addon / "domain").mkdir()
    (addon / "domain" / "big_part1.py").write_text(lines_600 + "\n", encoding="utf-8")

    # 520 source SLOC vs minimal scaffold tests (~5 SLOC) triggers warning & ratio fail
    warn_rules = _rule_ids(addon, severity="WARNING")
    err_rules = _rule_ids(addon, severity="ERROR")
    assert "CODE-LOC-001" in warn_rules
    assert "CODE-LOC-005" in err_rules

    # Ignored migrations and static/lib do not trigger file/feature SLOC errors
    (addon / "migrations" / "19.0.1.0.0").mkdir(parents=True)
    (addon / "migrations" / "19.0.1.0.0" / "post-big.py").write_text(
        "def migrate(cr, version):\n"
        + "\n".join(f"    x_{i} = {i}" for i in range(1100))
        + "\n",
        encoding="utf-8",
    )
    (addon / "static" / "lib").mkdir(parents=True)
    (addon / "static" / "lib" / "vendor.js").write_text(
        "\n".join(f"var v{i} = {i};" for i in range(1200)) + "\n",
        encoding="utf-8",
    )

    # Matching tests (>= 0.8 * ~540 = ~440 SLOC) clears CODE-LOC-005
    (addon / "tests" / "test_volume.py").write_text(
        "\n".join(f"TEST_ROW_{i} = {i}" for i in range(460)) + "\n",
        encoding="utf-8",
    )
    assert "CODE-LOC-005" not in _rule_ids(addon, severity="ERROR")

    # Exceeding 1000 SLOC in a single source file -> CODE-LOC-002 ERROR
    (addon / "domain" / "too_big.py").write_text(
        "\n".join(f"BIG_{i} = {i}" for i in range(1005)) + "\n",
        encoding="utf-8",
    )
    assert "CODE-LOC-002" in _rule_ids(addon, severity="ERROR")

    # Exceeding 4000 source SLOC across addon -> CODE-LOC-004 + feature check fail
    for idx in range(6):
        (addon / "domain" / f"chunk_{idx}.py").write_text(
            "\n".join(f"C_{idx}_{i} = {i}" for i in range(450)) + "\n",
            encoding="utf-8",
        )
    assert "CODE-LOC-004" in _rule_ids(addon, severity="ERROR")
    feat_res = check_feature_loc(addon, REPO_ROOT)
    assert not feat_res.ok
    assert feat_res.auto_merge is False


def test_diff_loc_anti_gaming_and_auto_merge_downgrade() -> None:
    """Verify deletion asymmetry, exclusions, hard limits, and exception mode."""
    deleted_heavy = "\n".join(
        [
            "diff --git a/models/a.py b/models/a.py",
            "--- a/models/a.py",
            "+++ b/models/a.py",
            "@@ -1,900 +1,5 @@",
            *[f"-old_{i} = {i}" for i in range(900)],
            *[f"+new_{i} = {i}" for i in range(5)],
            "diff --git a/tests/test_a.py b/tests/test_a.py",
            "--- a/tests/test_a.py",
            "+++ b/tests/test_a.py",
            "@@ -0,0 +1,700 @@",
            *[f"+test_{i} = {i}" for i in range(700)],
            "diff --git a/uv.lock b/uv.lock",
            "--- a/uv.lock",
            "+++ b/uv.lock",
            "@@ -0,0 +1,300 @@",
            *[f"+pkg_{i} = 1" for i in range(300)],
        ]
    )
    res_ok = check_diff_loc(
        REPO_ROOT,
        mode="commit",
        options=DiffCheckOptions(diff_text=deleted_heavy),
    )
    assert res_ok.ok is True
    assert res_ok.auto_merge is True
    assert res_ok.added_loc == 5
    assert res_ok.deleted_loc == 900
    assert res_ok.files_excluded["test_or_formal"] == 1
    assert res_ok.files_excluded["generated_or_lock"] == 1

    huge_commit = "\n".join(
        [
            "diff --git a/models/b.py b/models/b.py",
            "--- a/models/b.py",
            "+++ b/models/b.py",
            "@@ -0,0 +1,550 @@",
            *[f"+added_{i} = {i}" for i in range(550)],
        ]
    )
    res_fail = check_diff_loc(
        REPO_ROOT,
        mode="commit",
        options=DiffCheckOptions(diff_text=huge_commit),
    )
    assert res_fail.ok is False
    assert res_fail.auto_merge is False

    res_exc = check_diff_loc(
        REPO_ROOT,
        mode="commit",
        options=DiffCheckOptions(
            diff_text=huge_commit,
            reason_text="refactor: large schema split [loc-exception: approved]",
        ),
    )
    assert res_exc.ok is True
    assert res_exc.auto_merge is False
    assert res_exc.exception_applied is True


def test_scaffold_with_owl_passes_all_stage1_gates(tmp_path: Path) -> None:
    """Scaffolded --with-owl addon passes Ruff, pylint-odoo, OCA, Prettier, ESLint."""
    addon = scaffold_module(
        "owl_sample",
        tier="custom",
        summary="OWL scaffold smoke test",
        target_root=tmp_path,
        repo_root=REPO_ROOT,
        with_owl=True,
    )
    results = run_static_gates([addon], fix=False, repo_root=REPO_ROOT)
    failures = [
        f"{g.name}: {g.stdout}\n{g.stderr}"
        for g in results
        if not g.skipped and not g.passed
    ]
    assert not failures, "\n".join(failures)

    # Also verify ESLint directly on scaffolded OWL JS via repo-relative stdin filenames
    for rel in (
        "static/src/domain/owl_sample_logic.js",
        "static/src/components/owl_sample_panel.js",
        "static/tests/owl_sample_logic.test.js",
    ):
        src = (addon / rel).read_text(encoding="utf-8")
        proc = _run_eslint_stdin(f"02_modules/custom/owl_sample/{rel}", src)
        assert proc.returncode == 0, f"{rel}: {proc.stdout}\n{proc.stderr}"


def test_runner_chunks_long_file_lists_and_eslint_accepts_odoo_module_tag(
    tmp_path: Path,
) -> None:
    """Chunking avoids Windows cmd limits and @odoo-module passes JSDoc tag checks."""
    files = [
        tmp_path / f"very_long_directory_name_{i}" / f"module_view_file_{i}.xml"
        for i in range(20)
    ]
    chunks = _chunk_file_args(
        ["prettier", "--check"],
        files,
        REPO_ROOT,
        max_chars=300,
    )
    assert len(chunks) > 1
    assert all(len(" ".join(chunk)) <= 320 for chunk in chunks)
    flattened = [item for chunk in chunks for item in chunk[2:]]
    assert len(flattened) == len(files)

    odoo_js = (
        "/** @odoo-module */\n"
        'import {Component} from "@odoo/owl";\n\n'
        "export class DemoTagged extends Component {\n"
        '  static template = "demo.DemoTagged";\n'
        "}\n"
    )
    proc = _run_eslint_stdin(
        "02_modules/custom/demo/static/src/components/demo_tagged.js",
        odoo_js,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "jsdoc/check-tag-names" not in (proc.stdout + proc.stderr)
