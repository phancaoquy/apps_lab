"""Filtered peer staging must not expose the trusted checkout."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

STAGING = (
    Path(__file__).resolve().parents[1] / "harness/plugins/paseo-slp/scripts/staging.py"
)
SPEC = importlib.util.spec_from_file_location("t019_staging", STAGING)
assert SPEC and SPEC.loader
staging = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(staging)


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        text=True,
        capture_output=True,
    )
    return result.stdout.strip()


@pytest.fixture
def source(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "source"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "Test")
    for path, content in {
        "02_modules/apps/alpha/__manifest__.py": "name = 'alpha'\n",
        "02_modules/apps/beta/__manifest__.py": "name = 'beta'\n",
        "harness/config.yaml": "private: true\n",
        "01_base/core.py": "secret = True\n",
    }.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "fixture")
    return repo, _git(repo, "rev-parse", "HEAD")


def test_stages_only_assigned_tracked_unit(source, tmp_path: Path):
    repo, commit = source
    (repo / "02_modules/apps/alpha/untracked.txt").write_text("local", encoding="utf-8")
    peer = tmp_path / "peer"
    manifest = staging.stage_peer(repo, commit, "02_modules/apps/alpha", peer)

    assert manifest["base_commit"] == commit
    assert manifest["unit_path"] == "02_modules/apps/alpha"
    assert set(manifest["files"]) == {"02_modules/apps/alpha/__manifest__.py"}
    assert (peer / "02_modules/apps/alpha/__manifest__.py").exists()
    assert not (peer / ".git").exists()
    assert not (peer / "01_base").exists()
    assert not (peer / "harness").exists()
    assert not (peer / "02_modules/apps/beta").exists()
    assert not (peer / "02_modules/apps/alpha/untracked.txt").exists()


@pytest.mark.parametrize(
    "relative",
    [
        "approval_lock.json",
        "APPROVED.lock",
        "design_contract.json.sig",
        "decisions.jsonl",
        "tests/golden/case.json",
        "tests/ac/case.json",
    ],
)
def test_staging_omits_protected_unit_paths(source, tmp_path: Path, relative: str):
    repo, _commit = source
    target = repo / "02_modules/apps/alpha" / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("locked\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "protected")
    commit = _git(repo, "rev-parse", "HEAD")
    peer = tmp_path / "peer-protected"

    receipt = staging.stage_peer(repo, commit, "02_modules/apps/alpha", peer)

    protected = f"02_modules/apps/alpha/{relative}"
    assert protected not in receipt["files"]
    assert not (peer / protected).exists()


@pytest.mark.parametrize(
    "unit_path",
    [
        "02_modules/apps/../beta",
        "harness",
        "01_base",
        "02_modules/apps/beta/../../alpha",
    ],
)
def test_rejects_invalid_unit_path(source, tmp_path: Path, unit_path: str):
    repo, commit = source
    with pytest.raises(ValueError):
        staging.stage_peer(repo, commit, unit_path, tmp_path / "peer")


def test_rejects_stale_commit(source, tmp_path: Path):
    repo, _ = source
    with pytest.raises(ValueError, match="base commit"):
        staging.stage_peer(repo, "0" * 40, "02_modules/apps/alpha", tmp_path / "peer")


def test_rejects_symlink_and_secret(source, tmp_path: Path):
    repo, _ = source
    link_name = "02_modules/apps/alpha/escape"
    blob = subprocess.run(
        ["git", "-C", str(repo), "hash-object", "-w", "--stdin"],
        input="../../../../harness/config.yaml",
        check=True,
        text=True,
        capture_output=True,
    ).stdout.strip()
    _git(repo, "update-index", "--add", "--cacheinfo", f"120000,{blob},{link_name}")
    _git(repo, "commit", "-m", "link")
    with pytest.raises(ValueError, match="symlink"):
        staging.stage_peer(
            repo,
            _git(repo, "rev-parse", "HEAD"),
            "02_modules/apps/alpha",
            tmp_path / "peer-link",
        )
    _git(repo, "update-index", "--force-remove", link_name)
    key = repo / "02_modules/apps/alpha/id_rsa"
    key.write_text("private", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "key")
    with pytest.raises(ValueError, match="secret"):
        staging.stage_peer(
            repo,
            _git(repo, "rev-parse", "HEAD"),
            "02_modules/apps/alpha",
            tmp_path / "peer-key",
        )
