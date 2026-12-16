"""odoo-stack wrapper for OCA scaffold + optional owl_scss design initialization."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from typing import Any

from harness.scaffold import scaffold_module


def scaffold_unit(repo_root: Path, name: str, options: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
    """Scaffold an OCA addon and lazily initialize owl_scss design_contract when safe."""
    opts = {**(options or {}), **kwargs}
    tier = str(opts.get("tier") or "custom")
    summary = str(opts.get("summary") or "")
    depends = opts.get("depends") or ("base",)
    with_owl = bool(opts.get("with_owl", False))
    register_state = bool(opts.get("register_state", False))
    root = repo_root.resolve()
    module_dir = scaffold_module(
        name,
        tier=tier,
        summary=summary,
        depends=depends,
        repo_root=root,
        register_state=register_state,
        with_owl=with_owl,
    )
    design_init = False
    if with_owl and os.environ.get("ODOO_HARNESS_AGENT") != "1" and (root / "01_base" / "community").is_dir():
        de_path = Path(__file__).resolve().parent / "design_extractor.py"
        spec = importlib.util.spec_from_file_location("_odoo_scaffold_de", de_path)
        if spec is not None and spec.loader is not None:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod.extract_unit_design(root, name)
            design_init = True
    return {"module_dir": str(module_dir), "with_owl": with_owl, "design_initialized": design_init}
