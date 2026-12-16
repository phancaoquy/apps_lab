"""Tests for two-mode harness lifecycle: UNSEALED build window vs human SEAL."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import yaml

from harness.checks.freeze_lock import verify_harness_lock_file
from harness.checks.memory_lock import (
    approve_artifact,
    check_memory_integrity,
    is_harness_unsealed,
    unseal_harness,
)
from harness.cli import build_parser
from harness.core.fsm.engine import FsmStartOpts, fsm_start
from harness.hooks.pre_tool_guard import evaluate_pre_tool

REPO_ROOT = Path(__file__).resolve().parents[1]


def _setup_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "docs" / "05_workflows" / "agentic_arch").mkdir(parents=True)
    (root / "docs" / "02_specs" / "demo_u").mkdir(parents=True)
    (root / "src" / "demo_u").mkdir(parents=True)
    shutil.copytree(REPO_ROOT / "harness", root / "harness")
    shutil.copy2(
        REPO_ROOT / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd",
        root / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd",
    )
    shutil.copy2(REPO_ROOT / "AGENTS.md", root / "AGENTS.md")
    shutil.copy2(REPO_ROOT / ".ruff.toml", root / ".ruff.toml")
    shutil.copy2(REPO_ROOT / "pyproject.toml", root / "pyproject.toml")
    (root / "harness" / "checks").mkdir(exist_ok=True)
    cfg = root / "harness" / "config.yaml"
    cfg_data = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
    cfg_data["enabled_plugins"] = ["verifiers", "dev-pipeline"]
    cfg.write_text(yaml.safe_dump(cfg_data, sort_keys=False), encoding="utf-8")

    subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=root, check=True)
    (root / "src" / "demo_u" / "__init__.py").write_text("X = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=root, check=True, capture_output=True)
    return root


def test_unsealed_build_window_allows_harness_edits_and_blocks_fsm_until_sealed(tmp_path: Path) -> None:
    """Human unlock enters UNSEALED (0 MEM-HASH-001, FSM blocked); approve harness seals & unlocks FSM."""
    root = _setup_repo(tmp_path)
    approve_artifact(root, "harness", approved_by="@human")
    assert (root / "HARNESS_LOCK.sha256").is_file()
    assert is_harness_unsealed(root) is False

    rec = unseal_harness(root, approved_by="@human", reason="Phase C build")
    assert rec["status"] == "UNSEALED"
    assert rec["files"] == {}
    assert not (root / "HARNESS_LOCK.sha256").exists()
    assert is_harness_unsealed(root) is True

    # Editing harness/ while UNSEALED produces 0 MEM-HASH-001 / MEM-CHAIN-001 errors.
    (root / "harness" / "config.yaml").write_text(
        (root / "harness" / "config.yaml").read_text(encoding="utf-8") + "\n# unsealed edit\n",
        encoding="utf-8",
    )
    assert check_memory_integrity(root) == []

    # FSM start MUST block while UNSEALED.
    blocked = fsm_start(root, "T-1", FsmStartOpts(target_unit="demo_u", create_worktree=False))
    assert blocked["exit_code"] == 2 and blocked["status"] == "CONTRACT_ERROR"

    # Re-sealing restores HARNESS_LOCK.sha256, enables MEM-HASH-001, and unblocks fsm_start.
    sealed = approve_artifact(root, "harness", approved_by="@human")
    assert sealed["status"] == "SEALED"
    assert (root / "HARNESS_LOCK.sha256").is_file()
    assert is_harness_unsealed(root) is False
    ok = fsm_start(root, "T-1", FsmStartOpts(target_unit="demo_u", create_worktree=False))
    assert ok["exit_code"] == 10 and ok["state"] == "AADR01_WAIT_APPROVAL"

    (root / "harness" / "config.yaml").write_text(
        (root / "harness" / "config.yaml").read_text(encoding="utf-8") + "\n# tampered after seal\n",
        encoding="utf-8",
    )
    viols = check_memory_integrity(root)
    assert any(v.rule_id == "MEM-HASH-001" for v in viols)


def test_pretool_blocks_agent_harness_unlock_and_cli_parses() -> None:
    """Agents are blocked from harness unlock / unseal_harness; CLI parses harness subcommands."""
    for cmd in (
        "uv run odoo-harness harness unlock --reason bypass",
        "uv run python -c 'from harness.checks.memory_lock import unseal_harness; unseal_harness(\".\")'",
    ):
        res = evaluate_pre_tool(
            {"toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}},
            repo_root=REPO_ROOT,
        )
        assert res["decision"] == "deny", cmd

    parser = build_parser()
    ns_u = parser.parse_args(["harness", "unlock", "--reason", "dev", "--by", "@human", "--json"])
    assert ns_u.command == "harness" and ns_u.harness_action == "unlock" and ns_u.reason == "dev"
    ns_s = parser.parse_args(["harness", "status", "--json"])
    assert ns_s.command == "harness" and ns_s.harness_action == "status"


def test_lock_hashes_are_eol_invariant_between_lf_and_crlf(tmp_path: Path) -> None:
    """HARNESS_LOCK and approvals.jsonl checksums stay invariant across LF and CRLF."""
    root = _setup_repo(tmp_path)
    approve_artifact(root, "harness", approved_by="@human")
    cfg_p = root / "harness" / "config.yaml"
    lf_bytes = cfg_p.read_bytes().replace(b"\r\n", b"\n")
    cfg_p.write_bytes(lf_bytes.replace(b"\n", b"\r\n"))

    assert verify_harness_lock_file(root) == []
    assert check_memory_integrity(root) == []

    cfg_p.write_bytes(lf_bytes + b"\n# real tamper\n")
    assert any(v.rule_id == "FREEZE-HASH-001" for v in verify_harness_lock_file(root))
    assert any(v.rule_id == "MEM-HASH-001" for v in check_memory_integrity(root))
