"""CLI entrypoint for `odoo-harness docs <facts|diff|render|check|release|aggregate>`."""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any


def _pkg() -> Any:
    pkg_name = "_aadr08_docs_pkg"
    if pkg_name not in sys.modules:
        init_path = Path(__file__).resolve().parent / "__init__.py"
        spec = importlib.util.spec_from_file_location(pkg_name, init_path, submodule_search_locations=[str(init_path.parent)])
        if spec is None or spec.loader is None:
            raise ImportError("Cannot load _aadr08_docs_pkg")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[pkg_name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[pkg_name]


def _default_repo_root(raw: str | None) -> Path:
    if raw:
        return Path(raw).resolve()
    from harness.runner import get_repo_root

    return get_repo_root()


def _cmd_facts(args: argparse.Namespace) -> int:
    pkg = _pkg()
    facts_mod = pkg.load_sibling("facts")
    root = _default_repo_root(args.repo_root)
    try:
        _, addon_dir = pkg.resolve_addon_dir(root, args.module)
        data = facts_mod.extract_facts(addon_dir, target_unit=args.module, repo_root=root)
    except pkg.DocsParseError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    rendered = facts_mod.facts_to_json(data)
    if args.out:
        Path(args.out).write_text(rendered, encoding="utf-8", newline="\n")
    else:
        print(rendered, end="")
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    pkg = _pkg()
    facts_mod = pkg.load_sibling("facts")
    diff_mod = pkg.load_sibling("diff")
    root = _default_repo_root(args.repo_root)
    try:
        _, addon_dir = pkg.resolve_addon_dir(root, args.module)
        working = facts_mod.extract_facts(addon_dir, target_unit=args.module, repo_root=root)
    except pkg.DocsParseError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    baseline: dict[str, Any] | None = None
    if args.against == "latest":
        snap = pkg.latest_snapshot_path(root, args.module)
        baseline = json.loads(snap.read_text(encoding="utf-8")) if snap is not None else None
    else:
        cand = root / "docs" / "06_project" / "modules" / args.module / "releases" / f"{args.against}.facts.json"
        baseline = json.loads(cand.read_text(encoding="utf-8")) if cand.is_file() else None
    res = diff_mod.diff_facts(baseline, working, addon_dir=addon_dir)
    if args.json_output:
        print(pkg.canonical_json(res), end="")
    else:
        print(f"unit={res['target_unit']} required_bump={res['required_bump']} next={res['next_version']}")
    return 0


def _cmd_render(args: argparse.Namespace) -> int:
    pkg = _pkg()
    render_mod = pkg.load_sibling("render")
    root = _default_repo_root(args.repo_root)
    _, addon_dir = pkg.resolve_addon_dir(root, args.module)
    render_mod.render_readme(addon_dir, root)
    print(f"[PASS] Rendered {addon_dir / 'README.rst'}")
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    pkg = _pkg()
    gate_mod = pkg.load_sibling("gate")
    root = _default_repo_root(args.repo_root)
    res = gate_mod.check_docs(
        root,
        args.module,
        deployed_baseline=args.deployed_baseline,
        target_env=args.target_env,
    )
    if args.json_output:
        print(pkg.canonical_json(res), end="")
    else:
        for v in res["violations"]:
            print(f"[{v['severity']}] {v['rule_id']} {v['path']}: {v['message']}")
    return int(res["exit_code"])


def _cmd_aggregate(args: argparse.Namespace) -> int:
    pkg = _pkg()
    agg_mod = pkg.load_sibling("aggregate")
    root = _default_repo_root(args.repo_root)
    idx, _ = agg_mod.aggregate_docs(root, source=args.source, write=True)
    print(f"[PASS] Aggregated {idx['module_count']} module(s) ({args.source})")
    return 0


def _cmd_release(args: argparse.Namespace) -> int:
    pkg = _pkg()
    rel_path = Path(__file__).resolve().parent / "release.py"
    if not rel_path.is_file():
        print("docs release is unavailable until T-021", file=sys.stderr)
        return 2
    rel_mod = pkg.load_sibling("release")
    root = _default_repo_root(args.repo_root)
    res = rel_mod.release_module(
        root,
        args.module,
        by=args.by,
        date_str=args.date,
        dry_run=bool(args.dry_run),
        deployed_baseline=args.deployed_baseline,
        target_env=args.target_env,
    )
    print(pkg.canonical_json(res), end="")
    return int(res.get("exit_code", 0 if res.get("status") in {"PASS", "DRY_RUN"} else 1))


def build_parser() -> argparse.ArgumentParser:
    """Build parser for `odoo-harness docs` subcommands."""
    parser = argparse.ArgumentParser(prog="odoo-harness docs")
    sub = parser.add_subparsers(dest="docs_cmd", required=True)
    for name, fn in (("facts", _cmd_facts), ("diff", _cmd_diff), ("render", _cmd_render), ("check", _cmd_check), ("release", _cmd_release)):
        p = sub.add_parser(name)
        p.add_argument("module")
        p.add_argument("--repo-root", default=None)
        if name == "facts":
            p.add_argument("--out", default=None)
        elif name == "diff":
            p.add_argument("--against", default="latest")
            p.add_argument("--json", dest="json_output", action="store_true")
        elif name == "check":
            p.add_argument("--deployed-baseline", default=None)
            p.add_argument("--target-env", default=None)
            p.add_argument("--json", dest="json_output", action="store_true")
        elif name == "release":
            p.add_argument("--deployed-baseline", default=None)
            p.add_argument("--target-env", default=None)
            p.add_argument("--by", default=None)
            p.add_argument("--date", default=None)
            p.add_argument("--dry-run", action="store_true")
        p.set_defaults(func=fn)
    p_agg = sub.add_parser("aggregate")
    p_agg.add_argument("--source", choices=("release", "working"), default="release")
    p_agg.add_argument("--repo-root", default=None)
    p_agg.set_defaults(func=_cmd_aggregate)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entrypoint for `odoo-harness docs ...` plugin command."""
    args = build_parser().parse_args(argv if argv is not None else [])
    return int(args.func(args))
