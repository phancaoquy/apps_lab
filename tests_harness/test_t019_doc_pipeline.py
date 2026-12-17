"""T-019 standalone documentation draft contract."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from harness.core.plugin_loader import check_plugin_set, load_plugin
from harness.core.validate_contract.schema_loader import (
    load_schema_registry,
    validate_artifact,
)

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "harness" / "plugins" / "doc-pipeline"


def _draft_module():
    path = PLUGIN / "scripts" / "draft.py"
    spec = importlib.util.spec_from_file_location("_t019_doc_draft", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _workspace(tmp_path: Path) -> tuple[Path, dict]:
    root = tmp_path / "repo"
    source = root / "02_modules" / "apps" / "demo" / "models" / "item.py"
    source.parent.mkdir(parents=True)
    source.write_text("class Item:\n    def action_run(self):\n        return True\n", encoding="utf-8")
    spec_path = root / "docs" / "02_specs" / "demo" / "demo.md"
    spec_path.parent.mkdir(parents=True)
    spec_path.write_text("# Demo\n\n## AC-01\nRun an item.\n", encoding="utf-8")
    payload = {
        "schema_version": 1,
        "target_unit": "demo",
        "review_status": "pending_human",
        "draft_paths": {
            "technical": "docs/technical/demo.md",
            "user_guide": "docs/user-guide/demo.md",
        },
        "sources": [
            {
                "path": "02_modules/apps/demo/models/item.py",
                "symbol": "Item.action_run",
                "ac_refs": ["AC-01"],
                "technical_note": "Runs the item action.",
                "user_note": "Select Run to process the item.",
            }
        ],
    }
    return root, payload


def test_plugin_contract_and_schema() -> None:
    plugin, violations = load_plugin(PLUGIN)
    assert plugin is not None
    assert violations == []
    assert check_plugin_set([plugin]) == []
    assert plugin.manifest["schemas"] == ["schemas/tech_spec.v1.json"]
    schema = json.loads((PLUGIN / "schemas" / "tech_spec.v1.json").read_text(encoding="utf-8"))
    assert load_schema_registry(ROOT, [plugin])["tech_spec"] == schema
    assert validate_artifact(schema, {"schema_version": 1})


def test_grounded_drafts_require_human_review(tmp_path: Path) -> None:
    root, payload = _workspace(tmp_path)
    paths = _draft_module().build_drafts(root, payload)
    assert paths == (root / payload["draft_paths"]["technical"], root / payload["draft_paths"]["user_guide"])
    technical, user = (path.read_text(encoding="utf-8") for path in paths)
    for rendered in (technical, user):
        assert "Review status: pending_human" in rendered
        assert "02_modules/apps/demo/models/item.py::Item.action_run" in rendered
        assert "AC-01" in rendered
    assert "Runs the item action." in technical
    assert "Select Run to process the item." in user
    assert not (root / "docs" / "06_project" / "module_releases.jsonl").exists()


def test_grounded_drafts_accept_ac_table_rows(tmp_path: Path) -> None:
    root, payload = _workspace(tmp_path)
    spec = root / "docs/02_specs/demo/demo.md"
    spec.write_text("# Demo\n\n| AC | Behavior |\n| --- | --- |\n| AC-01 | Run an item |\n", encoding="utf-8")
    technical, user = _draft_module().build_drafts(root, payload)
    assert "AC-01" in technical.read_text(encoding="utf-8")
    assert "AC-01" in user.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda p: p["sources"][0].update(symbol="Item.missing"), "symbol"),
        (lambda p: p["sources"][0].update(ac_refs=["AC-99"]), "AC-99"),
        (lambda p: p["sources"][0].update(path="../../secret.py"), "path"),
        (lambda p: p.update(review_status="approved"), "review_status"),
        (lambda p: p["draft_paths"].update(technical="docs/06_project/module_releases.jsonl"), "draft_paths"),
    ],
)
def test_rejects_ungrounded_or_release_mutating_input(tmp_path: Path, change, message: str) -> None:
    root, payload = _workspace(tmp_path)
    change(payload)
    with pytest.raises(ValueError, match=message):
        _draft_module().build_drafts(root, payload)
    assert not (root / "docs" / "06_project" / "module_releases.jsonl").exists()


def test_symlink_source_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, payload = _workspace(tmp_path)
    source = root / payload["sources"][0]["path"]
    original = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda path: path == source or original(path))
    with pytest.raises(ValueError, match="source path"):
        _draft_module().build_drafts(root, payload)


def test_existing_human_draft_is_not_overwritten(tmp_path: Path) -> None:
    root, payload = _workspace(tmp_path)
    technical = root / payload["draft_paths"]["technical"]
    technical.parent.mkdir(parents=True)
    technical.write_text("Human edits", encoding="utf-8")
    with pytest.raises(ValueError, match="already exist"):
        _draft_module().build_drafts(root, payload)
    assert technical.read_text(encoding="utf-8") == "Human edits"


def test_second_draft_failure_leaves_no_partial_pair(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, payload = _workspace(tmp_path)
    user = root / payload["draft_paths"]["user_guide"]
    technical = root / payload["draft_paths"]["technical"]
    original = Path.write_text

    def fail_user(path: Path, content: str, **kwargs):
        if path == user:
            raise OSError("disk full")
        return original(path, content, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail_user)
    with pytest.raises(OSError, match="disk full"):
        _draft_module().build_drafts(root, payload)
    assert not technical.exists()
    assert not user.exists()
