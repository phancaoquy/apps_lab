"""Deterministic scope-aware sync for harness architecture and CI/CD Mermaid diagrams."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

import yaml

HARNESS_ARCH_PREFIXES = (
    "harness/",
    "scripts/install-harness",
    "scripts/sync_harness_diagrams.py",
    "eslint.config.cjs",
    ".ruff.toml",
    ".pylintrc-mandatory",
    ".agents/hooks.json",
    "tests_harness/",
)
CICD_FLOW_PREFIXES = (
    ".github/workflows/",
    "harness/config.yaml",
    "docker/",
    "docs/05_workflows/agentic_arch/",
    "harness/cli.py",
    "harness/runner.py",
    "scripts/sync_harness_diagrams.py",
)

HARNESS_FLOW_REL = "docs/05_workflows/harness-architecture-flow.mmd"
CICD_FLOW_REL = "docs/05_workflows/requirement-to-deploy-cicd-flow.mmd"


def _rel_posix(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _sha256_inputs(root: Path, rel_paths: list[str]) -> str:
    hasher = hashlib.sha256()
    for rel in sorted(set(rel_paths)):
        target = root / rel
        hasher.update(rel.encode("utf-8"))
        hasher.update(b"\0")
        if target.is_file():
            raw = target.read_bytes().replace(b"\r\n", b"\n")
            hasher.update(raw)
        hasher.update(b"\0")
    return hasher.hexdigest()[:16]


def _git_changed_files(root: Path, scope_base: str | None) -> list[str]:
    changed: set[str] = set()
    cmds = [
        ["git", "diff", "--name-only", scope_base] if scope_base else ["git", "diff", "--name-only", "HEAD"],
        ["git", "diff", "--cached", "--name-only"],
        ["git", "ls-files", "--others", "--exclude-standard"],
    ]
    for cmd in cmds:
        proc = subprocess.run(  # noqa: S603 - static hardcoded git command list
            cmd,
            cwd=str(root),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                norm = line.strip().replace("\\", "/")
                if norm:
                    changed.add(norm)
    return sorted(changed)


def detect_diagram_scope(root: Path, scope_base: str | None = None) -> dict[str, Any]:
    """Detect which diagram files are impacted by current git diff scope."""
    changed = _git_changed_files(root, scope_base)
    hit_arch = any(p.startswith(HARNESS_ARCH_PREFIXES) for p in changed)
    hit_cicd = any(p.startswith(CICD_FLOW_PREFIXES) for p in changed)
    affected: list[str] = []
    if hit_arch:
        affected.append(HARNESS_FLOW_REL)
    if hit_cicd:
        affected.append(CICD_FLOW_REL)
    if hit_arch and hit_cicd:
        tier = "both"
    elif hit_arch:
        tier = "harness_arch"
    elif hit_cicd:
        tier = "cicd_flow"
    else:
        tier = "none"
    return {
        "scope_tier": tier,
        "affected_diagrams": affected,
        "changed_files_count": len(changed),
        "relevant_changes": [
            p for p in changed if p.startswith((*HARNESS_ARCH_PREFIXES, *CICD_FLOW_PREFIXES))
        ],
    }


def _discover_py_names(folder: Path) -> list[str]:
    if not folder.is_dir():
        return []
    return sorted(p.stem for p in folder.glob("*.py") if p.name != "__init__.py")


def _short_summary(items: list[str], fallback: str, max_len: int = 24) -> str:
    if not items:
        return fallback
    joined = ", ".join(items)
    if len(joined) <= max_len:
        return joined
    return f"{len(items)} configured"


def _workflow_job_tag(root: Path, rel_path: str) -> str:
    path = root / rel_path
    if not path.is_file():
        return "missing"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    jobs = data.get("jobs") or {}
    if isinstance(jobs, dict) and jobs:
        keys = sorted(jobs.keys())
        joined = ", ".join(keys)
        if len(joined) <= 13:
            return joined
        return f"{len(keys)} jobs"
    return path.stem[:13]


def build_harness_architecture_mmd(root: Path) -> str:
    """Deterministically build docs/05_workflows/harness-architecture-flow.mmd from workspace."""
    checks = _discover_py_names(root / "harness" / "checks")
    hooks = _discover_py_names(root / "harness" / "hooks")
    standards = _discover_py_names(root / "harness" / "standards")
    tests = _discover_py_names(root / "tests_harness")
    plugins_dir = root / "harness" / "plugins"
    plugins = sorted(d.name for d in plugins_dir.iterdir() if d.is_dir()) if plugins_dir.is_dir() else []

    ref_files: list[str] = []
    for pattern in (
        "eslint.config.cjs",
        "harness/config.yaml",
        "harness/*.py",
        "harness/checks/*.py",
        "harness/hooks/*.py",
        "harness/standards/*.py",
        "harness/core/*.py",
        "harness/plugins/*/plugin.json",
        "scripts/install-harness.*",
        "tests_harness/test_*.py",
    ):
        for match in sorted(root.glob(pattern)):
            if match.is_file():
                ref_files.append(_rel_posix(match, root))
    src_sha = _sha256_inputs(root, ref_files)

    cfg = yaml.safe_load((root / "harness" / "config.yaml").read_text(encoding="utf-8")) or {}
    enabled_plugins = cfg.get("enabled_plugins") or plugins
    plugin_label = _short_summary([str(p) for p in enabled_plugins], "planned extensions")

    lines = [
        "---",
        "config:",
        "  theme: base",
        "  look: classic",
        "  layout: dagre",
        "  htmlLabels: true",
        "  useMaxWidth: false",
        "  themeVariables:",
        '    lineColor: "#475569"',
        '    edgeLabelBackground: "#ffffff"',
        "  flowchart:",
        "    curve: basis",
        "    diagramPadding: 18",
        "    nodeSpacing: 55",
        "    rankSpacing: 65",
        "    padding: 20",
        "    wrappingWidth: 320",
        "---",
        "flowchart TD",
        "    accTitle: Current Harness Architecture",
        "    accDescr: L1 auto-synced snapshot of harness entrypoints, engine services, gates, plugins, and verification outputs.",
        f"    %% Generated by scripts/sync_harness_diagrams.py | Source-SHA256: {src_sha}",
        f"    %% Tracked-Files: {len(ref_files)}",
        "",
        '    subgraph SG_ENTRY["Entrypoints and Config"]',
        "        direction LR",
        '        INST["Install Scripts<br/>install-harness ps1 + sh"]',
        '        CLI["CLI Entrypoint<br/>odoo-harness cli.py"]',
        '        CFG["Config and Policy<br/>config.yaml + config.py"]',
        "        INST --> CLI",
        "        CFG --> CLI",
        "    end",
        "",
        '    subgraph SG_CORE["Core Engine Services"]',
        "        direction TB",
        '        STATE["State and Context<br/>state.py + context_packer"]',
        '        BUILD["Index and Scaffold<br/>search_index + scaffold"]',
        f'        STD["Standards Hub<br/>{len(standards)} series modules"]',
        "    end",
        "",
        '    subgraph SG_GATES["Gates, Hooks and Plugins"]',
        "        direction TB",
        f'        CHK["Static Checks<br/>{len(checks)} check modules"]',
        f'        HKS["Lifecycle Hooks<br/>{len(hooks)} hook scripts"]',
        f'        PLUG["Plugins<br/>{plugin_label}"]',
        "    end",
        "",
        '    subgraph SG_VERIFY["Execution and Proof"]',
        "        direction LR",
        '        RUN["Runner Engine<br/>Stage 1 + Stage 2"]',
        '        EVID["Evidence and State<br/>.harness + docs/06_project"]',
        f'        TST["Harness Test Suites<br/>{len(tests)} test files"]',
        "    end",
        "",
        "    CLI --> STATE",
        "    CLI --> BUILD",
        "    CLI --> STD",
        "    CLI --> CHK",
        "    CLI --> RUN",
        '    HKS -->|"Pre / Post / Stop"| CLI',
        "    STD --> CHK",
        "    CHK --> RUN",
        "    RUN --> EVID",
        "    EVID --> STATE",
        "    CLI -.-> PLUG",
        "    TST -.-> CHK",
        "    TST -.-> RUN",
        "",
        "    classDef control fill:#e8f1fb,stroke:#2b5d8f,color:#102a43",
        "    classDef core fill:#e8f5ee,stroke:#2e6f4e,color:#123524",
        "    classDef active fill:#fff4d6,stroke:#9a6209,color:#4a2f00",
        "    classDef muted fill:#f1f3f5,stroke:#5b6470,color:#1f2937",
        "    class INST,CLI,CFG,TST control",
        "    class STATE,BUILD,STD,CHK,HKS,RUN core",
        "    class PLUG active",
        "    class EVID muted",
    ]
    return "\n".join(lines) + "\n"


def build_requirement_to_deploy_cicd_mmd(root: Path) -> str:
    """Deterministically build docs/05_workflows/requirement-to-deploy-cicd-flow.mmd."""
    tracked = [
        "harness/config.yaml",
        ".github/workflows/ci-stage1.yml",
        ".github/workflows/ci-stage2-runtime.yml",
        ".github/workflows/cd-deploy.yml",
        "docs/05_workflows/agentic_arch/README.md",
    ]
    src_sha = _sha256_inputs(root, tracked)
    s1_tag = _workflow_job_tag(root, ".github/workflows/ci-stage1.yml")
    s2_tag = _workflow_job_tag(root, ".github/workflows/ci-stage2-runtime.yml")
    cd_tag = _workflow_job_tag(root, ".github/workflows/cd-deploy.yml")

    lines = [
        "---",
        "config:",
        "  theme: base",
        "  look: classic",
        "  layout: dagre",
        "  htmlLabels: true",
        "  useMaxWidth: false",
        "  themeVariables:",
        '    lineColor: "#475569"',
        '    edgeLabelBackground: "#ffffff"',
        "  flowchart:",
        "    curve: basis",
        "    diagramPadding: 18",
        "    nodeSpacing: 55",
        "    rankSpacing: 65",
        "    padding: 20",
        "    wrappingWidth: 320",
        "---",
        "flowchart TD",
        "    accTitle: Requirement to Deploy CI/CD",
        "    accDescr: L1 auto-synced pipeline snapshot from post-BPMN inputs through Stage 1/2 CI, HITL review, release, and rollback.",
        f"    %% Generated by scripts/sync_harness_diagrams.py | Source-SHA256: {src_sha}",
        "",
        '    REQ(["Post-BPMN Input<br/>00_raw_inputs RO"])',
        "",
        '    subgraph SG_S1["Stage 1: Pre-Flight"]',
        "        direction LR",
        '        S1_BA["BA and QA Spec Gate<br/>check-ba + HITL-1 lock"]',
        '        S1_PRE["Design and Dep DAG<br/>AADR-02/03 + baseline B"]',
        "        S1_BA --> S1_PRE",
        "    end",
        "",
        '    subgraph SG_S2["Stage 2: Loop and Proof"]',
        "        direction LR",
        '        S2_EXEC["TDD and Exec Loop<br/>jq pick + AADR-04 hooks"]',
        '        S2_VER["Fast Tier + E2E Proof<br/>outer fence + Playwright"]',
        "        S2_EXEC --> S2_VER",
        '        S2_VER -->|"fail"| S2_EXEC',
        "    end",
        "",
        '    subgraph SG_S3["Stage 3: CI and Review"]',
        "        direction LR",
        f'        CI1["CI Stage 1 ({s1_tag})<br/>odoo-harness premerge"]',
        f'        CI2["CI Stage 2 ({s2_tag})<br/>Template DB + 2x + CDP"]',
        '        HITL4["HITL-4 Report + Merge<br/>REVIEW_REPORT + .sig"]',
        "        CI1 --> CI2",
        "        CI2 --> HITL4",
        "    end",
        "",
        '    subgraph SG_S4["Stage 4: Release"]',
        "        direction TB",
        '        REL["HITL-5 Release on main<br/>facts + ledger + tag"]',
        f'        CD["CD Deploy ({cd_tag})<br/>AADR-07 changed=0"]',
        '        ROLL["Rollback Handler<br/>restore prev + log"]',
        "        REL --> CD",
        '        CD -->|"deploy fail"| ROLL',
        "    end",
        "",
        '    DONE(["DONE exit 0<br/>release scope lock"])',
        "",
        "    REQ --> S1_BA",
        "    S1_PRE --> S2_EXEC",
        '    S2_VER -->|"PASS + media"| CI1',
        '    HITL4 -->|"REJECTED"| S2_EXEC',
        '    HITL4 -->|"APPROVED"| REL',
        '    CD -->|"PASS"| DONE',
        "",
        "    classDef muted fill:#f1f3f5,stroke:#5b6470,color:#1f2937",
        "    classDef control fill:#e8f1fb,stroke:#2b5d8f,color:#102a43",
        "    classDef active fill:#fff4d6,stroke:#9a6209,color:#4a2f00",
        "    classDef warn fill:#fde8e8,stroke:#b02a2a,color:#5c1010",
        "    classDef done fill:#e6f4ea,stroke:#236b32,color:#14281d",
        "    class REQ muted",
        "    class S1_BA,S1_PRE,CI1,CI2,REL control",
        "    class S2_EXEC,S2_VER,HITL4,CD active",
        "    class ROLL warn",
        "    class DONE done",
    ]
    return "\n".join(lines) + "\n"


def sync_diagrams(
    root: Path,
    *,
    write: bool = False,
    check: bool = False,
    scope_base: str | None = None,
) -> tuple[int, dict[str, Any]]:
    """Run scope detection and generate/check deterministic Mermaid diagrams."""
    scope = detect_diagram_scope(root, scope_base)
    targets = {
        HARNESS_FLOW_REL: build_harness_architecture_mmd(root),
        CICD_FLOW_REL: build_requirement_to_deploy_cicd_mmd(root),
    }

    drifted: list[str] = []
    updated: list[str] = []
    for rel, content in targets.items():
        path = root / rel
        existing = path.read_text(encoding="utf-8") if path.is_file() else ""
        if existing != content:
            drifted.append(rel)
            if write:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8", newline="\n")
                updated.append(rel)

    report: dict[str, Any] = {
        "scope": scope,
        "drifted": drifted,
        "updated": updated,
        "status": "PASS",
    }
    if check and drifted:
        report["status"] = "DRIFT"
        return 1, report
    return 0, report


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for deterministic diagram synchronization."""
    parser = argparse.ArgumentParser(description="Sync harness and CI/CD Mermaid diagrams.")
    parser.add_argument("--write", action="store_true", help="Write regenerated .mmd files.")
    parser.add_argument("--check", action="store_true", help="Fail with exit 1 if diagrams drift.")
    parser.add_argument("--scope-base", default=None, help="Git ref for scope change detection.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    args = parser.parse_args(argv)

    root = Path(__file__).resolve().parents[1]
    rc, report = sync_diagrams(
        root,
        write=args.write,
        check=args.check,
        scope_base=args.scope_base,
    )
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"Scope tier: {report['scope']['scope_tier']} | Status: {report['status']}")
        if report["drifted"]:
            print("Drifted:", ", ".join(report["drifted"]))
        if report["updated"]:
            print("Updated:", ", ".join(report["updated"]))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
