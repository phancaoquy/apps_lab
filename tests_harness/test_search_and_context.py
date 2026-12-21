"""Tests for SQLite FTS5 search index and deterministic module context packer."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from harness.cli import build_parser
from harness.context_packer import pack_module_context, render_context_markdown
from harness.scaffold import scaffold_module
from harness.search_index import (
    SearchQueryOptions,
    build_fts5_query,
    search_db_path,
    search_index,
    sync_all_index,
)


def _setup_workspace(root: Path) -> Path:
    base_dir = root / "01_base" / "community"
    base_sale = base_dir / "addons" / "sale"
    (base_sale / "models").mkdir(parents=True)
    (base_sale / "__manifest__.py").write_text(
        '{"name": "Sales", "depends": ["base"]}\n',
        encoding="utf-8",
    )
    (base_sale / "models" / "sale_order.py").write_text(
        "from odoo import models\n\n\n"
        "class SaleOrder(models.Model):\n"
        '    _name = "sale.order"\n'
        '    _description = "Sales Order"\n',
        encoding="utf-8",
    )

    addon = scaffold_module(
        "demo_fts",
        tier="custom",
        summary="SQLite FTS5 demo addon",
        depends=("base",),
        repo_root=root,
        with_owl=True,
    )
    (addon / "i18n").mkdir()
    (addon / "i18n" / "vi.po").write_text('msgid "IgnorePO"\n', encoding="utf-8")
    (addon / "static" / "lib").mkdir(parents=True, exist_ok=True)
    (addon / "static" / "lib" / "vendor.js").write_text(
        "var IgnoreVendorLib = 1;\n",
        encoding="utf-8",
    )

    (root / "specs").mkdir(exist_ok=True)
    (root / "specs" / "demo_fts.md").write_text(
        "# Demo FTS Spec\n\n"
        "## Acceptance Criteria\n"
        "- [x] AC-01: Search index finds module symbols.\n"
        "- [ ] AC-02: Context packer summarizes timeline and ADR.\n",
        encoding="utf-8",
    )
    (root / "docs" / "adr").mkdir(parents=True)
    (root / "docs" / "adr" / "ADR-0001-demo-fts.md").write_text(
        "# ADR-0001: Use Pure Core for demo_fts\n\n"
        "- **Status**: Accepted\n"
        "- **Date**: 2026-12-08\n",
        encoding="utf-8",
    )
    return addon


def test_sqlite_fts5_index_incremental_sync_and_exclusions(tmp_path: Path) -> None:
    """Initial build, exclusion filters, incremental skip/update, and delete pruning."""
    addon = _setup_workspace(tmp_path)
    (addon / "tests" / "golden").mkdir(parents=True, exist_ok=True)
    (addon / "tests" / "golden" / "secret_case.py").write_text(
        "GOLDENSECRETTOKEN = 999\n",
        encoding="utf-8",
    )
    (addon / "tests" / "ac").mkdir(parents=True, exist_ok=True)
    (addon / "tests" / "ac" / "test_secret_ac.py").write_text(
        "ACSECRETTOKEN = 888\n",
        encoding="utf-8",
    )

    stats1 = sync_all_index(tmp_path, include_base=True)
    assert stats1.exists is True
    assert stats1.total_files >= 8
    assert stats1.updated_files == stats1.total_files
    assert stats1.by_scope.get("base", 0) >= 2
    assert stats1.by_scope.get("modules", 0) >= 5
    assert stats1.by_scope.get("docs", 0) >= 2

    conn = sqlite3.connect(str(search_db_path(tmp_path)))
    rows = conn.execute("SELECT path FROM files").fetchall()
    indexed_paths = {row[0] for row in rows}
    conn.close()
    assert not any(p.endswith("vi.po") for p in indexed_paths)
    assert not any(p.endswith("vendor.js") for p in indexed_paths)
    assert not any("/tests/golden/" in f"/{p}" for p in indexed_paths)
    assert not any("/tests/ac/" in f"/{p}" for p in indexed_paths)

    stats2 = sync_all_index(tmp_path, include_base=True)
    assert stats2.updated_files == 0
    assert stats2.removed_files == 0

    (addon / "domain" / "rules.py").write_text(
        "def normalize_record_title(raw_name: str) -> str:\n"
        "    # SecretCommentToken123\n"
        '    unique_marker = "UniqueTokenAfterEdit"\n'
        '    return " ".join(raw_name.split()) if unique_marker else raw_name\n',
        encoding="utf-8",
    )
    stats3 = sync_all_index(tmp_path, include_base=True)
    assert stats3.updated_files == 1

    res = search_index(
        tmp_path,
        "UniqueTokenAfterEdit",
        options=SearchQueryOptions(scope="modules", auto_sync_workspace=False),
    )
    assert res["total"] == 1
    assert res["hits"][0]["path"].endswith("domain/rules.py")

    comment_res = search_index(
        tmp_path,
        "SecretCommentToken123",
        options=SearchQueryOptions(scope="modules", auto_sync_workspace=False),
    )
    assert comment_res["total"] == 0

    (addon / "domain" / "rules.py").unlink()
    stats4 = sync_all_index(tmp_path, include_base=True)
    assert stats4.removed_files == 1


def test_sqlite_fts5_search_ranking_filters_and_safe_queries(tmp_path: Path) -> None:
    """Verify exact symbols, scope/kind filters, and safe FTS5 escaping."""
    _setup_workspace(tmp_path)
    sync_all_index(tmp_path, include_base=True)

    sale_hits = search_index(
        tmp_path,
        "sale.order",
        options=SearchQueryOptions(scope="base", kind="model"),
    )
    assert sale_hits["total"] >= 1
    expected_sale = "01_base/community/addons/sale/models/sale_order.py"
    assert sale_hits["hits"][0]["path"] == expected_sale

    xml_hits = search_index(
        tmp_path,
        "demo_fts_view_form",
        options=SearchQueryOptions(scope="modules", kind="xml_id"),
    )
    assert xml_hits["total"] >= 1
    assert xml_hits["hits"][0]["path"].endswith("views/demo_fts_views.xml")

    owl_hits = search_index(
        tmp_path,
        "DemoFtsPanel",
        options=SearchQueryOptions(scope="modules", kind="owl_component"),
    )
    assert owl_hits["total"] >= 1
    assert owl_hits["hits"][0]["path"].endswith("components/demo_fts_panel.js")

    ac_hits = search_index(
        tmp_path,
        "AC-01",
        options=SearchQueryOptions(scope="docs", kind="ac"),
    )
    assert ac_hits["total"] >= 1
    assert ac_hits["hits"][0]["path"] == "specs/demo_fts.md"

    # Malformed FTS5 syntax chars never throw OperationalError
    expected_q = '"foo:bar" AND "baz" AND "unclosed" AND "AC-01"'
    assert build_fts5_query('foo:bar (baz) "unclosed AC-01') == expected_q
    noisy = search_index(tmp_path, 'foo:bar (baz) "unclosed sale.order')
    assert "hits" in noisy


def test_context_packer_json_and_markdown(tmp_path: Path) -> None:
    """Pack feature, tasks, timeline, spec ACs, ADR, addon models & SLOC."""
    _setup_workspace(tmp_path)
    (tmp_path / "project").mkdir()
    (tmp_path / "project" / "features.json").write_text(
        json.dumps(
            {
                "features": [
                    {
                        "module": "demo_fts",
                        "tier": "custom",
                        "status": "in_progress",
                        "summary": "Demo context module",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "project" / "tasks.json").write_text(
        json.dumps(
            {
                "tasks": [
                    {
                        "id": "T-001",
                        "module": "demo_fts",
                        "title": "Implement demo rules",
                        "status": "in_progress",
                        "ac_ids": ["AC-01"],
                        "blocked_by": [],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "project" / "timeline.jsonl").write_text(
        json.dumps(
            {
                "ts": "2026-12-08T00:00:00+00:00",
                "event": "scaffold",
                "module": "demo_fts",
                "summary": "Scaffolded demo_fts",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    ctx = pack_module_context("demo_fts", tmp_path)
    assert ctx["feature"]["status"] == "in_progress"
    assert len(ctx["spec"]["ac_list"]) == 2
    assert len(ctx["tasks"]["in_progress"]) == 1
    assert len(ctx["timeline"]) == 1
    assert len(ctx["adrs"]) == 1
    assert ctx["addon"]["exists"] is True
    assert "demo.fts" in ctx["addon"]["declared_models"]
    assert any(p.endswith("demo_fts_panel.js") for p in ctx["addon"]["owl_files"])

    md = render_context_markdown(ctx)
    assert "# Module Context: `demo_fts`" in md
    assert "ADR-0001" in md
    assert "T-001" in md
    assert "AC-01" in md


def test_cli_search_and_context_parse() -> None:
    """Verify CLI parser handles search, context, and build-index options."""
    parser = build_parser()
    ns_search = parser.parse_args(
        ["search", "sale.order", "--scope", "base", "--kind", "model", "--json"]
    )
    assert ns_search.command == "search"
    assert ns_search.scope == "base"
    assert ns_search.json_output is True

    ns_ctx = parser.parse_args(
        ["context", "demo_fts", "--timeline-limit", "5", "--json"]
    )
    assert ns_ctx.command == "context"
    assert ns_ctx.timeline_limit == 5
    assert ns_ctx.json_output is True

    ns_idx = parser.parse_args(["build-index", "--workspace-only"])
    assert ns_idx.command == "build-index"
    assert ns_idx.workspace_only is True
    assert ns_idx.no_search is False
