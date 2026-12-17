"""AADR-06 one-way REVIEW_REPORT.md renderer reading proof_state.json + ReviewRender plugin hooks."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from harness.core.fsm.store import resolve_harness_dir
from harness.core.plugin_loader import load_enabled_plugins, ordered_handlers


def _load_hook_fn(plugin_dir: Path, entrypoint: str) -> Any:
    rel_py, fn_name = entrypoint.split(":", 1)
    target = (plugin_dir / rel_py).resolve()
    key = f"_aadr06_rr_{hashlib.sha256(str(target).encode('utf-8')).hexdigest()[:10]}"
    mod = sys.modules.get(key)
    if mod is None:
        spec = importlib.util.spec_from_file_location(key, str(target))
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Cannot load ReviewRender hook: {entrypoint}")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[key] = mod
        spec.loader.exec_module(mod)
    return getattr(mod, fn_name)


def check_required_artifacts(root: Path, ac_contract: dict[str, Any], proof: dict[str, Any]) -> list[str]:
    """Verify required UI screenshots/webm exist on disk matching ac_contract.ui_probe.mode."""
    mode = str((ac_contract.get("ui_probe") or {}).get("mode") or "backend_only")
    if mode == "backend_only":
        return []
    qp = proof.get("quantitative_proof") or {}
    ui = qp.get("ui_ux_metrics")
    if not isinstance(ui, dict):
        return [f"Missing quantitative_proof.ui_ux_metrics for ui_probe.mode={mode}"]
    shots = [str(s) for s in (ui.get("screenshots") or [])]
    pngs = [s for s in shots if s.lower().endswith(".png") and (root / s).is_file()]
    if not pngs:
        return [f"Missing required PNG screenshots for ui_probe.mode={mode}"]
    if mode == "full_flow":
        webms = [s for s in shots if s.lower().endswith(".webm") and (root / s).is_file()]
        if not webms:
            return ["Missing required WebM flow recording for ui_probe.mode=full_flow"]
    return []


def _git_diff_stat(root: Path) -> str:
    if not (root / ".git").exists():
        return "(no git repository)"
    proc = subprocess.run(["git", "diff", "--stat", "HEAD~1..HEAD"], cwd=str(root), check=False, capture_output=True, text=True)
    return proc.stdout.strip() or "(clean diff stat)"


def render_review_report(repo_root: Path, task_id: str, target_unit: str) -> dict[str, Any]:
    """Render .harness/runs/<tid>/REVIEW_REPORT.md deterministically from PROVED proof_state."""
    root = repo_root.resolve()
    run_dir = resolve_harness_dir(root) / "runs" / task_id
    proof_path = run_dir / "proof_state.json"
    if not proof_path.is_file():
        return {"status": "FAIL", "exit_code": 1, "message": "Missing proof_state.json"}
    proof = json.loads(proof_path.read_text(encoding="utf-8"))
    if proof.get("status") != "PROVED":
        return {"status": "FAIL", "exit_code": 1, "message": f"Cannot render report when proof_state.status={proof.get('status')!r}"}

    spec_p = root / "docs" / "02_specs" / target_unit / "ac_contract.json"
    contract = json.loads(spec_p.read_text(encoding="utf-8")) if spec_p.is_file() else {"ui_probe": {"mode": "backend_only"}}
    art_errs = check_required_artifacts(root, contract, proof)
    if art_errs:
        return {"status": "FAIL", "exit_code": 1, "required_artifacts_present": False, "message": "; ".join(art_errs)}

    qp = proof.get("quantitative_proof") or {}
    ua = qp.get("unit_ac") or {}
    gf = qp.get("golden_fixtures") or {}
    lines = [
        f"# Review Report: `{target_unit}` (`{task_id}`)",
        "",
        f"- **Worktree Commit (`W`):** `{proof.get('commit_sha')}`",
        f"- **UI Probe Mode:** `{(contract.get('ui_probe') or {}).get('mode', 'backend_only')}`",
        f"- **Unit ACs:** passed={ua.get('passed', 0)}, failed={ua.get('failed', 0)}, skipped={ua.get('skipped', 0)}, errors={ua.get('errors', 0)}",
        f"- **Golden Fixtures:** datasets={gf.get('datasets_checked', 0)}, mismatches={gf.get('cell_mismatches', 0)}",
        "",
    ]

    plugin_meta: list[dict[str, Any]] = []
    if (root / "harness" / "config.yaml").is_file() and (root / "harness" / "plugins").is_dir():
        plugins = load_enabled_plugins(root)
        pmap = {p.plugin_id: p for p in plugins}
        for h in ordered_handlers(plugins, "ReviewRender"):
            out = _load_hook_fn(pmap[h.plugin_id].plugin_dir, h.entrypoint)({"repo_root": str(root), "target_unit": target_unit, "task_id": task_id, "proof_state": proof})
            if isinstance(out, dict):
                plugin_meta.append({"plugin_id": h.plugin_id, **{k: v for k, v in out.items() if k != "markdown"}})
                if out.get("security_changed"):
                    lines.append("> **SECURITY ALERT:** Security ACL/rule/group changes detected (`security_changed_acknowledged=true` required).\n")
                if out.get("markdown"):
                    lines.append(str(out["markdown"]).rstrip() + "\n")

    lines.extend(["## Git Diff Stat", "```text", _git_diff_stat(root), "```", ""])
    report_path = run_dir / "REVIEW_REPORT.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return {"status": "PASS", "exit_code": 0, "report_path": str(report_path), "required_artifacts_present": True, "plugin_meta": plugin_meta}
