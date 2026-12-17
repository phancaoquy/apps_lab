"""Tests for T1-T3 Freeze Audit gates: write-lock, BA-to-Diagram, and OCA model rules."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

from harness.checks.ba_diagram_gate import (
    check_ba_gate,
    compute_approved_lock_entries,
    validate_mermaid_file,
)
from harness.checks.freeze_lock import (
    check_harness_write_lock,
    collect_frozen_hashes,
    verify_harness_lock_file,
    verify_pending_seal_commit,
)
from harness.checks.odoo19_structural import check_addons
from harness.cli import main as cli_main
from harness.hooks.pre_tool_guard import evaluate_pre_tool
from harness.runner import get_repo_root
from harness.scaffold import scaffold_module


def _copy_templates(spec_dir: Path) -> None:
    src_dir = get_repo_root() / "docs" / "02_specs" / "templates"
    spec_dir.mkdir(parents=True, exist_ok=True)
    for fname in ("flow.mmd", "state.mmd", "erd.mmd"):
        (spec_dir / fname).write_bytes((src_dir / fname).read_bytes())


def _write_approved_lock(spec_dir: Path) -> None:
    lines = [
        f"{digest}  {fname}"
        for digest, fname in compute_approved_lock_entries(spec_dir)
    ]
    (spec_dir / "APPROVED.lock").write_text(
        "\n".join(lines) + "\n", encoding="utf-8", newline="\n"
    )


def test_t3_2_rejects_missing_description_and_underscore_model_name(
    tmp_path: Path,
) -> None:
    addon_dir = scaffold_module(
        "bad_oca_mod", target_root=tmp_path, repo_root=get_repo_root()
    )
    model_file = addon_dir / "models" / "bad_oca_mod.py"
    model_file.write_text(
        "from odoo import fields, models\n\n\n"
        "class CustomBadModel(models.Model):\n"
        '    _name = "custom_bad_model"\n\n'
        "    name = fields.Char(required=True)\n",
        encoding="utf-8",
        newline="\n",
    )
    violations = check_addons([addon_dir], repo_root=tmp_path)
    rule_ids = {v.rule_id for v in violations}
    assert "OCA-MODEL-001" in rule_ids
    assert "OCA-MODEL-002" in rule_ids
    assert "ODOO19-SEC-001" in rule_ids


def test_t2_ba_diagram_gate_syntax_and_lock(tmp_path: Path) -> None:
    (tmp_path / "specs" / "templates").mkdir(parents=True)
    spec_dir = tmp_path / "specs" / "demo_ba"
    _copy_templates(spec_dir)

    # Without APPROVED.lock -> BA-LOCK-001
    assert {
        v.rule_id for v in check_ba_gate("demo_ba", tmp_path, require_lock=True)
    } == {"BA-LOCK-001"}

    # With valid lock -> passes cleanly
    _write_approved_lock(spec_dir)
    assert check_ba_gate("demo_ba", tmp_path, require_lock=True) == []

    # 1-byte mutation -> BA-LOCK-001
    state_file = spec_dir / "state.mmd"
    state_file.write_bytes(state_file.read_bytes() + b" ")
    assert {
        v.rule_id for v in check_ba_gate("demo_ba", tmp_path, require_lock=True)
    } == {"BA-LOCK-001"}

    # Broken Mermaid syntax -> BA-DIAG-002 with exact line number
    state_file.write_text(
        "stateDiagram-v2\n    [*] --> draft\n    draft -> broken\n",
        encoding="utf-8",
        newline="\n",
    )
    viols = check_ba_gate("demo_ba", tmp_path, require_lock=False)
    assert any(v.rule_id == "BA-DIAG-002" and v.line == 3 for v in viols)

    # Missing diagram -> BA-DIAG-001
    (spec_dir / "erd.mmd").unlink()
    viols_missing = check_ba_gate("demo_ba", tmp_path, require_lock=False)
    assert any(
        v.rule_id == "BA-DIAG-001" and "erd.mmd" in v.path for v in viols_missing
    )


def test_t2_cli_scaffold_blocked_without_ba_lock(
    tmp_path: Path, monkeypatch: object
) -> None:
    (tmp_path / "02_modules" / "custom").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    (tmp_path / "harness").mkdir()
    monkeypatch.chdir(tmp_path)  # type: ignore[attr-defined]

    rc = cli_main(["scaffold", "blocked_mod", "--tier", "custom"])
    assert rc == 1
    assert not (tmp_path / "02_modules" / "custom" / "blocked_mod").exists()


def test_t1_3_freeze_write_lock_and_sha256_check(tmp_path: Path) -> None:
    subprocess.run(
        ["git", "init", "-b", "main"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"], cwd=str(tmp_path), check=True
    )
    subprocess.run(
        ["git", "config", "user.email", "t@example.com"], cwd=str(tmp_path), check=True
    )

    (tmp_path / "harness").mkdir()
    target = tmp_path / "harness" / "sample.py"
    target.write_text("x = 1\n", encoding="utf-8", newline="\n")
    subprocess.run(["git", "add", "."], cwd=str(tmp_path), check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"],
        cwd=str(tmp_path),
        check=True,
        capture_output=True,
    )

    assert check_harness_write_lock(tmp_path) == []

    # Mutate frozen file -> FREEZE-LOCK-001
    target.write_text("x = 1\n\n", encoding="utf-8", newline="\n")
    lock_viols = check_harness_write_lock(tmp_path)
    assert any(
        v.rule_id == "FREEZE-LOCK-001" and v.path == "harness/sample.py"
        for v in lock_viols
    )

    # Restore and verify HARNESS_LOCK.sha256 mismatch detection
    target.write_text("x = 1\n", encoding="utf-8", newline="\n")
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (tmp_path / "HARNESS_LOCK.sha256").write_text(
        f"{digest}  harness/sample.py\n",
        encoding="utf-8",
        newline="\n",
    )
    assert verify_harness_lock_file(tmp_path) == []

    # PreToolUse guard denies edit when HARNESS_LOCK.sha256 exists
    guard_res = evaluate_pre_tool(
        {"toolCall": {"name": "edit_file", "args": {"Path": "harness/sample.py"}}},
        repo_root=tmp_path,
    )
    assert guard_res["decision"] == "deny"

    # 1-byte mutation -> FREEZE-HASH-001
    target.write_text("x = 2\n", encoding="utf-8", newline="\n")
    hash_viols = verify_harness_lock_file(tmp_path)
    assert any(v.rule_id == "FREEZE-HASH-001" for v in hash_viols)


def test_t2_ba_diagram_gate_accepts_frontmatter_and_accessibility_metadata(
    tmp_path: Path,
) -> None:
    root = get_repo_root()
    tpl_dir = root / "docs" / "02_specs" / "templates"
    for kind in ("flow.mmd", "state.mmd", "erd.mmd"):
        assert validate_mermaid_file(tpl_dir / kind, kind, root) == []

    arch_dir = root / "docs" / "05_workflows" / "agentic_arch"
    for fname, kind in (
        ("01_system_architecture.mmd", "flow.mmd"),
        ("03_orchestrator_fsm.mmd", "state.mmd"),
        ("05_contract_lineage_erd.mmd", "erd.mmd"),
    ):
        assert validate_mermaid_file(arch_dir / fname, kind, root) == []

    bad_fm = tmp_path / "flow.mmd"
    bad_fm.write_text(
        "---\nconfig:\n  theme: base\nflowchart TD\n    A --> B\n",
        encoding="utf-8",
        newline="\n",
    )
    viols = validate_mermaid_file(bad_fm, "flow.mmd", tmp_path)
    assert any(
        v.rule_id == "BA-DIAG-002" and "frontmatter" in v.message.lower() for v in viols
    )
    shutil.rmtree(tmp_path / ".git", ignore_errors=True)


def test_m2_scope_covers_ci_owner_and_runtime_assets(tmp_path: Path) -> None:
    paths = (
        ".github/CODEOWNERS",
        ".github/workflows/ci.yml",
        "scripts/run.sh",
        "docker/test.yml",
    )
    for rel in paths:
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test\n", encoding="utf-8")
    entries = collect_frozen_hashes(tmp_path)
    assert set(entries) == set(paths)

    lock = tmp_path / "HARNESS_LOCK.sha256"
    lock.write_text(
        "".join(f"{entries[rel]}  {rel}\n" for rel in paths[:-1]), encoding="utf-8"
    )
    assert {item.path for item in verify_harness_lock_file(tmp_path)} == {
        "docker/test.yml"
    }
    with lock.open("a", encoding="utf-8") as handle:
        handle.write(f"{entries[paths[-1]]}  {paths[-1]}\n")
    assert verify_harness_lock_file(tmp_path) == []


def test_m2_precommit_allows_only_the_staged_bound_seal(
    tmp_path: Path, monkeypatch
) -> None:
    from harness.checks import memory_lock

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-b", "main")
    git("config", "user.name", "Test")
    git("config", "user.email", "t@example.com")
    asset = tmp_path / "docker" / "test.yml"
    asset.parent.mkdir()
    asset.write_text("test\n", encoding="utf-8")
    ledger = memory_lock.approvals_path(tmp_path)
    ledger.parent.mkdir(parents=True)
    unsealed = {
        "artifact_type": "harness",
        "artifact_id": "harness",
        "status": "UNSEALED",
        "entry_hash": "disposable-unseal",
    }
    ledger.write_text(json.dumps(unsealed) + "\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "disposable unsealed candidate")

    hashes = collect_frozen_hashes(tmp_path)
    evidence = {"path": ".harness/runs/m2/m2_evidence.json"}
    records = [
        unsealed,
        {
            "artifact_type": "harness",
            "artifact_id": "harness",
            "status": "SEALED",
            "files": hashes,
            "m2_acceptance": evidence,
        },
    ]
    monkeypatch.setattr(
        memory_lock, "_check_approvals_ledger", lambda root: ([], records)
    )
    monkeypatch.setattr(
        memory_lock, "validate_m2_acceptance_evidence", lambda root, path: evidence
    )
    lock = tmp_path / "HARNESS_LOCK.sha256"
    lock.write_text(
        "".join(f"{digest}  {rel}\n" for rel, digest in hashes.items()),
        encoding="utf-8",
    )
    ledger.write_text("sealed fixture\n", encoding="utf-8")
    assert not verify_pending_seal_commit(tmp_path)
    git("add", "HARNESS_LOCK.sha256", ledger.relative_to(tmp_path).as_posix())
    assert verify_pending_seal_commit(tmp_path)
    ledger.write_text("unstaged fixture\n", encoding="utf-8")
    assert not verify_pending_seal_commit(tmp_path)


def test_m3_precommit_accepts_modified_lock_and_append_only_ledger(
    tmp_path: Path, monkeypatch
) -> None:
    from harness.checks import memory_lock

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-b", "main")
    git("config", "user.name", "Test")
    git("config", "user.email", "t@example.com")
    asset = tmp_path / "docker" / "test.yml"
    asset.parent.mkdir()
    asset.write_text("test\n", encoding="utf-8")
    hashes = collect_frozen_hashes(tmp_path)
    lock = tmp_path / "HARNESS_LOCK.sha256"
    lock.write_text(
        "# version: 1\n" + "".join(f"{digest}  {rel}\n" for rel, digest in hashes.items()),
        encoding="utf-8",
    )
    ledger = memory_lock.approvals_path(tmp_path)
    ledger.parent.mkdir(parents=True)
    old = {"artifact_type": "harness", "artifact_id": "harness", "status": "SEALED", "entry_hash": "old"}
    ledger.write_text(json.dumps(old) + "\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "previous seal")

    unsealed = {"artifact_type": "harness", "artifact_id": "harness", "status": "UNSEALED", "entry_hash": "unseal"}
    evidence = {"path": ".harness/runs/m3/m3_evidence.json"}
    sealed = {
        "artifact_type": "harness", "artifact_id": "harness", "status": "SEALED",
        "entry_hash": "m3-seal", "files": hashes, "m3_acceptance": evidence,
    }
    records = [old, unsealed, sealed]
    ledger.write_text("".join(json.dumps(row) + "\n" for row in records), encoding="utf-8")
    lock.write_text(lock.read_text(encoding="utf-8").replace("version: 1", "version: 2"), encoding="utf-8")
    monkeypatch.setattr(memory_lock, "_check_approvals_ledger", lambda root: ([], records))
    monkeypatch.setattr(memory_lock, "validate_m3_acceptance_evidence", lambda root, path: evidence)
    git("add", "HARNESS_LOCK.sha256", ledger.relative_to(tmp_path).as_posix())
    assert verify_pending_seal_commit(tmp_path)
    ledger.write_text(ledger.read_text(encoding="utf-8") + "tamper\n", encoding="utf-8")
    assert not verify_pending_seal_commit(tmp_path)


def test_empty_lock_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "HARNESS_LOCK.sha256").write_text("# no entries\n", encoding="utf-8")
    assert any("no checksum entries" in item.message for item in verify_harness_lock_file(tmp_path))
