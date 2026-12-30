"""Launch the local Agentic Dashboard server with selectable sub-modules."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from harness.core.slp_data_dir import resolve_slp_data_dir

DEFAULT_MODULES = "live-board,slp,final-review"
DEFAULT_PORT = 5390


def _resolve_slp_dir(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_dir = os.environ.get("SLP_GRAPH_PLUGIN_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return (Path.home() / ".gemini" / "config" / "plugins" / "slp-graph").resolve()


def _normalize_modules(raw: str) -> str:
    parts = [item.strip() for item in raw.split(",") if item.strip()]
    return ",".join(parts) if parts else DEFAULT_MODULES


def _emit_error(code: str, message: str, *, as_json: bool, slp_dir: Path) -> int:
    if as_json:
        payload = {
            "status": "ERROR",
            "error": code,
            "message": message,
            "slp_dir": str(slp_dir),
        }
        print(json.dumps(payload, indent=2))
    else:
        print(f"{code}: {message}", file=sys.stderr)
    return 1


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="odoo-harness desk",
        description="Launch local Agentic Dashboard with selectable sub-modules",
    )
    parser.add_argument(
        "--modules",
        default=DEFAULT_MODULES,
        help="Comma-separated modules to enable (default: live-board,slp,final-review)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help="HTTP port on 127.0.0.1 (default: 5390)",
    )
    parser.add_argument(
        "--data-dir",
        default=None,
        help=(
            "SQLite data directory "
            "(precedence: --data-dir > SLP_GRAPH_DATA_DIR > "
            "~/.gemini/antigravity/plugin_data/slp-graph > "
            "~/.gemini/slp-graph-data)"
        ),
    )
    parser.add_argument(
        "--slp-plugin-dir",
        default=None,
        help="Override path to slp-graph plugin directory",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print resolved launch config without starting the server",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON output",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for `odoo-harness desk`."""
    args = _build_parser().parse_args(argv)
    slp_dir = _resolve_slp_dir(args.slp_plugin_dir)
    if not (1 <= args.port <= 65535):
        return _emit_error(
            "INVALID_PORT",
            f"Port must be between 1 and 65535 (got {args.port})",
            as_json=args.as_json,
            slp_dir=slp_dir,
        )
    web_mjs = slp_dir / "server" / "web.mjs"
    if not web_mjs.is_file():
        return _emit_error(
            "SLP_PLUGIN_NOT_FOUND",
            f"Missing slp-graph server/web.mjs at {web_mjs}",
            as_json=args.as_json,
            slp_dir=slp_dir,
        )

    resolved_data = resolve_slp_data_dir(args.data_dir)
    data_dir = resolved_data.path
    modules = _normalize_modules(args.modules)
    url = f"http://127.0.0.1:{args.port}/"
    command = [
        "node",
        str(web_mjs),
        "--data-dir",
        str(data_dir),
        "--port",
        str(args.port),
        "--modules",
        modules,
    ]
    config = {
        "status": "DRY_RUN" if args.dry_run else "READY",
        "slp_dir": str(slp_dir),
        "web_mjs": str(web_mjs),
        "data_dir": str(data_dir),
        "data_dir_source": resolved_data.source,
        "port": args.port,
        "modules": modules,
        "url": url,
        "command": command,
    }

    if args.dry_run:
        if args.as_json:
            print(json.dumps(config, indent=2))
        else:
            print(f"Agentic Dashboard URL: {url}")
            print(f"SLP Dir: {slp_dir}")
            print(f"Modules: {modules}")
            print(f"Data Dir: {data_dir} ({resolved_data.source})")
            print(f"Command: {' '.join(command)}")
        return 0

    if shutil.which("node") is None:
        return _emit_error(
            "NODE_NOT_FOUND",
            "node executable not found on PATH",
            as_json=args.as_json,
            slp_dir=slp_dir,
        )

    stream = sys.stderr if args.as_json else sys.stdout
    print(f"Starting Agentic Dashboard at {url} (modules={modules})", file=stream)
    try:
        proc = subprocess.run(command, check=False)
    except KeyboardInterrupt:
        return 0
    return int(proc.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
