"""Cross-platform entrypoint to sync slp-graph between repo and Gemini plugins."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from harness.core.slp_plugin_sync import main

if __name__ == "__main__":
    raise SystemExit(main())
