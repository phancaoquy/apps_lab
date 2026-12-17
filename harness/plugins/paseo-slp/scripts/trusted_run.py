"""Trusted post-dispatch acceptance of one stopped Codex peer."""

from __future__ import annotations

from pathlib import Path

from candidate import run_scoped_verify, verify_candidate
from handback import accept_handback


def accept_staged_handback(
    repo_root: Path, peer_root: Path, expected: dict, handback: dict,
) -> str:
    """Check the peer diff and verify those edits in a disposable host checkout.

    The caller must first wait for and remove the worker container. Never call
    this while the peer can still write its mount.
    """
    if expected.get("target_unit") != expected.get("unit_path", "").rsplit("/", 1)[-1]:
        raise ValueError("trusted stage receipt has wrong target")

    def trusted_verify(_target: str) -> tuple[int, dict]:
        return verify_candidate(repo_root, peer_root, expected, run_scoped_verify)

    return accept_handback(peer_root, handback, expected, trusted_verify)
