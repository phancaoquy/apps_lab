"""Architecture spec, ADR, task DAG, Mermaid diagram, and hygiene contracts."""

from __future__ import annotations

import ast
import json
import re
from collections import deque
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
ARCH_TEST_FILES = (
    "tests_harness/test_arch_spec_contracts.py",
    "tests_harness/test_arch_run_command_and_scope.py",
    "tests_harness/test_arch_fsm_and_verify.py",
)
ACTIVE_ARCHITECTURE_DOCS = [
    REPO_ROOT / "AGENTS.md",
    REPO_ROOT / "harness" / "config.yaml",
    REPO_ROOT / "docs" / "01_requirements" / "agentic-harness-requirements.md",
    REPO_ROOT / "docs" / "03_adr" / "ADR-0002-aadr-08-module-technical-docs.md",
    REPO_ROOT / "docs" / "03_adr" / "ADR-0003-aadr-01-ba-post-bpmn-ac-contract.md",
    REPO_ROOT / "docs" / "03_adr" / "ADR-0004-aadr-02-tiered-ui-design-gate.md",
    REPO_ROOT / "docs" / "03_adr" / "ADR-0005-aadr-03-core-boundary-dep-dag.md",
    REPO_ROOT / "docs" / "03_adr" / "ADR-0006-aadr-04-atomic-exec-loop-hooks-static.md",
    REPO_ROOT / "docs" / "03_adr" / "ADR-0007-aadr-05-verification-kernel-proof-state.md",
    REPO_ROOT / "docs" / "03_adr" / "ADR-0008-aadr-06-one-way-report-hitl-review.md",
    REPO_ROOT / "docs" / "03_adr" / "ADR-0009-aadr-07-idempotent-deploy-contracts-thin-fsm.md",
    REPO_ROOT / "docs" / "03_adr" / "ADR-0010-aadr-09-micro-kernel-pluggable-architecture.md",
    REPO_ROOT / "docs" / "03_adr" / "ADR-0011-aadr-00-phase0-formal-verifier-plugins.md",
    REPO_ROOT / "docs" / "03_adr" / "ADR-0012-aadr-10-skill-governance-portability-and-odoo-i18n.md",
    REPO_ROOT / "docs" / "04_plans" / "active" / "aadr-00-phase0-formal-verifier-plugins.md",
    REPO_ROOT / "docs" / "04_plans" / "active" / "aadr-01-ba-post-bpmn-ac-contract.md",
    REPO_ROOT / "docs" / "04_plans" / "active" / "aadr-02-design-extractor.md",
    REPO_ROOT / "docs" / "04_plans" / "active" / "aadr-03-core-boundary-dep-dag.md",
    REPO_ROOT / "docs" / "04_plans" / "active" / "aadr-04-atomic-exec-loop-hooks-static.md",
    REPO_ROOT / "docs" / "04_plans" / "active" / "aadr-05-verification-kernel-proof-state.md",
    REPO_ROOT / "docs" / "04_plans" / "active" / "aadr-06-one-way-report-hitl-review.md",
    REPO_ROOT / "docs" / "04_plans" / "active" / "aadr-07-idempotent-deploy-contracts-thin-fsm.md",
    REPO_ROOT / "docs" / "04_plans" / "active" / "aadr-08-module-technical-docs.md",
    REPO_ROOT / "docs" / "04_plans" / "active" / "aadr-09-micro-kernel-plugins.md",
    REPO_ROOT / "docs" / "04_plans" / "active" / "aadr-10-skill-governance-and-odoo-i18n.md",
    REPO_ROOT / "docs" / "05_workflows" / "agentic_arch" / "README.md",
    REPO_ROOT / "docs" / "05_workflows" / "agentic_arch" / "01_system_architecture.mmd",
    REPO_ROOT / "docs" / "05_workflows" / "agentic_arch" / "02_end_to_end_pipeline.mmd",
    REPO_ROOT / "docs" / "05_workflows" / "agentic_arch" / "03_orchestrator_fsm.mmd",
    REPO_ROOT / "docs" / "05_workflows" / "agentic_arch" / "04_inner_loop_sequence.mmd",
    REPO_ROOT / "docs" / "05_workflows" / "agentic_arch" / "05_contract_lineage_erd.mmd",
    REPO_ROOT / "docs" / "05_workflows" / "agentic_arch" / "06_microkernel_plugins.mmd",
    REPO_ROOT / "docs" / "06_project" / "tasks.json",
]


def _read(rel_path: str) -> str:
    """Read a workspace UTF-8 file relative to REPO_ROOT."""
    return (REPO_ROOT / rel_path).read_text(encoding="utf-8")


def _parse_fsm_edges(rel_path: str) -> set[tuple[str, str]]:
    """Extract directed transitions `(src, dst)`, expanding composite blocks."""
    raw_edges: list[tuple[str, str]] = []
    composites: dict[str, set[str]] = {}
    stack: list[str] = []
    block_re = re.compile(r"^\s*state\s+([A-Za-z0-9_]+)\s*\{\s*$")
    edge_re = re.compile(r"^\s*(\[\*\]|[A-Za-z0-9_]+)\s*-->\s*(\[\*\]|[A-Za-z0-9_]+)")

    for line in _read(rel_path).splitlines():
        if bm := block_re.match(line):
            composites.setdefault(bm.group(1), set())
            stack.append(bm.group(1))
            continue
        if line.strip() == "}" and stack:
            stack.pop()
            continue
        if not (m := edge_re.match(line)):
            continue
        src, dst = m.group(1), m.group(2)
        raw_edges.append((src, dst))
        if stack:
            composites[stack[-1]].update(n for n in (src, dst) if n != "[*]")

    edges: set[tuple[str, str]] = set()
    for src, dst in raw_edges:
        edges.add((src, dst))
        edges.update((s, d) for s in composites.get(src, {src}) for d in composites.get(dst, {dst}))
    return edges


def _max_ast_nesting(node: ast.AST, depth: int = 0) -> int:
    """Compute maximum control-flow nesting depth inside an AST node."""
    ctrl = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try)
    best = depth
    for child in ast.iter_child_nodes(node):
        next_depth = depth + 1 if isinstance(child, ctrl) else depth
        best = max(best, _max_ast_nesting(child, next_depth))
    return best


def test_arch04_m05_tasks_dag_acyclic_and_t018_before_t009_m2() -> None:
    """ARCH-04 & M-05: tasks.json is acyclic and orders T-018 before T-009 M2."""
    tasks = {t["id"]: t for t in json.loads(_read("docs/06_project/tasks.json"))["tasks"]}
    indegree = {tid: 0 for tid in tasks}
    dependents: dict[str, list[str]] = {tid: [] for tid in tasks}
    for tid, task in tasks.items():
        for dep in task.get("blocked_by", []):
            assert dep in tasks, f"{tid} references unknown dependency {dep}"
            indegree[tid] += 1
            dependents[dep].append(tid)

    q = deque(tid for tid, deg in indegree.items() if deg == 0)
    visited = 0
    while q:
        cur = q.popleft()
        visited += 1
        for nxt in dependents[cur]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                q.append(nxt)
    assert visited == len(tasks), "tasks.json contains a dependency cycle"
    assert "T-009" not in tasks["T-018"]["blocked_by"] and "T-018" in tasks["T-009"]["blocked_by"]
    assert tasks["T-017"]["blocked_by"] == ["T-009"]

    for rel in (
        "docs/04_plans/active/aadr-10-skill-governance-and-odoo-i18n.md",
        "docs/03_adr/ADR-0012-aadr-10-skill-governance-portability-and-odoo-i18n.md",
        "docs/01_requirements/agentic-harness-requirements.md",
    ):
        text = _read(rel)
        assert "after `T-009`" not in text and re.search(r"T-018[^.\n]*re-seal", text) is None


def test_m01_m02_m03_schemas_and_clean_specs() -> None:
    """M-01..M-03: Verifier fields (7), 17 active schemas, and slim deploy receipts."""
    banned = ("task_triggers", "FORMAL-005", "formal_results_sha256", "verifier_plugins", "--mode <arch|task>", "arch or task")
    m02_banned = ("matched_approved_sha", "worktree_to_merge_unit_diff_empty", "release_bridge_valid", "rollback_triggered")
    for path in ACTIVE_ARCHITECTURE_DOCS:
        text = path.read_text(encoding="utf-8")
        for tok in banned:
            assert tok not in text, f"Orphaned {tok!r} in {path.relative_to(REPO_ROOT)}"
        assert "design_base.v1.json" not in text
        assert not re.search(r"18[- ]schema|`18` active|18 active", text, re.IGNORECASE)

    assert "7 fields" in _read("docs/04_plans/active/aadr-09-micro-kernel-plugins.md")
    assert "FORMAL-001..004" in _read("docs/04_plans/active/aadr-00-phase0-formal-verifier-plugins.md")
    assert "17 active" in _read("docs/04_plans/active/aadr-07-idempotent-deploy-contracts-thin-fsm.md")
    aadr07 = _read("docs/04_plans/active/aadr-07-idempotent-deploy-contracts-thin-fsm.md")
    erd = _read("docs/05_workflows/agentic_arch/05_contract_lineage_erd.mmd")
    for tok in m02_banned:
        assert tok not in aadr07 and tok not in erd
    assert "AADR02_DESIGN_BASE" not in erd


def test_qa01_qa18_tasks_dag_pre_tool_guard_and_fsm_diagrams() -> None:
    """QA-01..04, QA-18: Task splits, T-015 snapshot, complete FSM edges, and sequence order."""
    tasks = {t["id"]: t for t in json.loads(_read("docs/06_project/tasks.json"))["tasks"]}
    assert tasks["T-015"]["status"] == "done"
    assert tasks["T-015"]["done_snapshot_hash"] == "dc55561a0ed3125ab3f49b25530093fc7174d5a6cdbc3a182a15b07342da3c72"
    for tid, task in tasks.items():
        if task["status"] != "done":
            assert len(task["title"]) <= 140, f"{tid} title exceeds 140 chars"
    assert "pre_tool_guard" in tasks["T-012b"]["target"] and "T-012" in tasks["T-012b"]["blocked_by"]
    assert "T-012b" in tasks["T-013"]["blocked_by"] and "T-013" in tasks["T-016"]["blocked_by"]

    complete = _parse_fsm_edges("docs/05_workflows/agentic_arch/03_orchestrator_fsm.mmd")
    for split in ("03a_fsm_main_lifecycle.mmd", "03b_fsm_recovery_and_abort.mmd", "03c_fsm_tamper_containment.mmd"):
        assert _parse_fsm_edges(f"docs/05_workflows/agentic_arch/{split}") <= complete
    for st in ("AADR01_WAIT_APPROVAL", "AADR02_DESIGN_GATE", "AADR03_DEP_GATE", "AADR04_DEBUG_GATE", "AADR04_EXEC_LOOP", "AADR05_KERNEL_PROOF", "AADR06_WAIT_REVIEW", "AADR08_MERGE_RELEASE", "AADR07_DEPLOY"):
        assert (st, "CIRCUIT_OPEN") in complete
    assert {("ACTIVE_PIPELINE", "TAMPER_ABORT"), ("CIRCUIT_OPEN", "TAMPER_ABORT"), ("ACTIVE_PIPELINE", "ABORTED"), ("CIRCUIT_OPEN", "ABORTED"), ("TAMPER_ABORT", "ABORTED"), ("INIT", "CIRCUIT_OPEN"), ("RESUME_ROUTER", "INIT")} <= complete
    assert ("DONE", "TAMPER_ABORT") not in complete and ("DONE", "ABORTED") not in complete

    seq = _read("docs/05_workflows/agentic_arch/04_inner_loop_sequence.mmd")
    assert seq.index("QAReview pre_tdd") < seq.index("HITL-1")
    assert seq.index("READY_TO_FIX") < seq.index("loop Per AC - Fast Tier")
    assert "READY_TO_FIX" in _read("docs/05_workflows/agentic_arch/04a_setup_and_fast_loop.mmd")
    assert "READY_TO_FIX" not in _read("docs/05_workflows/agentic_arch/04c_inner_loop_verification.mmd")


def test_qa07_to_qa19_phase8_phase9_and_ssot_hygiene() -> None:
    """QA-07..19 & Phase 8/9: Schema neutrality, ERD, orientations, no legacy filenames."""
    aadr00 = _read("docs/04_plans/active/aadr-00-phase0-formal-verifier-plugins.md")
    aadr04 = _read("docs/04_plans/active/aadr-04-atomic-exec-loop-hooks-static.md")
    aadr05 = _read("docs/04_plans/active/aadr-05-verification-kernel-proof-state.md")
    aadr07 = _read("docs/04_plans/active/aadr-07-idempotent-deploy-contracts-thin-fsm.md")
    aadr08 = _read("docs/04_plans/active/aadr-08-module-technical-docs.md")
    aadr09 = _read("docs/04_plans/active/aadr-09-micro-kernel-plugins.md")
    aadr10 = _read("docs/04_plans/active/aadr-10-skill-governance-and-odoo-i18n.md")

    for path in ACTIVE_ARCHITECTURE_DOCS:
        txt = path.read_text(encoding="utf-8")
        assert "dev-pipeline/schemas/qa_review" not in txt and "--format=goal" not in txt
    assert "pre_tool_guard.py" not in aadr00 and "validate_contract.py" not in aadr09
    assert "ancestry guard" in aadr00 and "keep-main" in aadr00 and "retains `pre_merge_main_sha != null`" in aadr00
    assert "migrations/<new_version>/" in aadr08 and "AADR01 -> AADR02 -> AADR03 -> AADR04_DEBUG_GATE -> AADR04_EXEC_LOOP" in aadr07
    assert "field.store and field.column_type is not None" in aadr05 and '!has_hook("VerifyEvidence")' in aadr05
    for tok in ("..tests.*", "linecache", "tokenize.open", "pkgutil.get_data"):
        assert tok in aadr04
    assert "priority: 30" in aadr10 and "ReviewRender" in aadr10
    assert "AADR00_PLUGIN_RESULT" in _read("docs/05_workflows/agentic_arch/05_contract_lineage_erd.mmd")
    assert "AADR10_I18N_REPORT |o--o| AADR05_PROOF_STATE" in _read("docs/05_workflows/agentic_arch/05_contract_lineage_erd.mmd")
    assert "Open Blockers Preventing Phase A/B Freeze" not in _read("docs/06_project/ADVERSARIAL_REVIEW_CHANGELOG.md")
    for rel in ("01_system_architecture.mmd", "02_end_to_end_pipeline.mmd", "06_microkernel_plugins.mmd"):
        assert "flowchart TD" in _read(f"docs/05_workflows/agentic_arch/{rel}")


def test_qa10_to_qa13_spec_config_and_dag_closures() -> None:
    """Phase 10-13 closures: Task chain, line cap, hook locations, and spec parity."""
    tasks = {t["id"]: t for t in json.loads(_read("docs/06_project/tasks.json"))["tasks"]}
    chain = ["T-001a", "T-001b", "T-021", "T-002", "T-004a", "T-004b", "T-022a", "T-022b", "T-005", "T-024a", "T-024b", "T-006", "T-025a", "T-025b", "T-007", "T-008a", "T-008b", "T-023", "T-018", "T-009", "T-017"]
    for i in range(len(chain) - 1):
        assert tasks[chain[i + 1]]["blocked_by"] == [chain[i]]

    aadr00 = _read("docs/04_plans/active/aadr-00-phase0-formal-verifier-plugins.md")
    aadr05 = _read("docs/04_plans/active/aadr-05-verification-kernel-proof-state.md")
    aadr08 = _read("docs/04_plans/active/aadr-08-module-technical-docs.md")
    aadr09 = _read("docs/04_plans/active/aadr-09-micro-kernel-plugins.md")
    adr0002 = _read("docs/03_adr/ADR-0002-aadr-08-module-technical-docs.md")
    assert "never pass `-deadlock`" in aadr00 and "positional `allow_unit_arg`" in aadr00 and "Edits=[" in aadr00
    assert '"remaining_goals": 0' not in aadr05 and "remaining_goals" not in aadr05 and "receipt_seq`-latest prior receipt" in aadr05
    assert "docs.{enabled," not in aadr08 and "VerifyFast` runs pure AST `DOCS-001/003/004/005` (`DOCS-002/006/007`" in adr0002
    assert "scripts/verify_pkg/runner.py:teardown" in aadr09 and "debug_gate.py" in aadr09 and 'when `"AADR-08"` is registered' in aadr09
    assert "AADR-10:AC-07" in tasks["T-016"]["ac_ids"] and "read_ast.py" in tasks["T-024b"]["target"]


def test_qa14_spec_hook_ownership_and_hygiene() -> None:
    """Phase 14 (QA14-01/03/07/08/09/10/12/14/15): Hook registration, forbidden writes, AC ownership, and AST hygiene."""
    cfg = yaml.safe_load(_read("harness/config.yaml"))
    forb = set(cfg["hitl"]["agent_forbidden_writes"])
    for req_path in (".git/**", "AGENTS.md", "CODING_STANDARDS.md", "docs/WORKFLOW.md", "docs/04_plans/**", ".pre-commit-config.yaml", "uv.lock"):
        assert req_path in forb, f"Missing trust anchor {req_path!r} in agent_forbidden_writes"

    tasks = {t["id"]: t for t in json.loads(_read("docs/06_project/tasks.json"))["tasks"]}
    assert "AADR-08:AC-05" not in tasks["T-001b"]["ac_ids"] and "AADR-08:AC-05" in tasks["T-004b"]["ac_ids"]
    assert "review_hooks" in tasks["T-021"]["target"] and "AADR-06:AC-02" in tasks["T-021"]["ac_ids"]
    assert "OuterFence" in tasks["T-004a"]["title"]
    assert "AADR-04:AC-11" not in tasks["T-022a"]["ac_ids"] and "AADR-04:AC-11" in tasks["T-022b"]["ac_ids"]
    assert "AADR-07:AC-04" not in tasks["T-008a"]["ac_ids"] and {"AADR-07:AC-04", "AADR-06:AC-06"} <= set(tasks["T-008b"]["ac_ids"])

    aadr05 = _read("docs/04_plans/active/aadr-05-verification-kernel-proof-state.md")
    aadr07 = _read("docs/04_plans/active/aadr-07-idempotent-deploy-contracts-thin-fsm.md")
    aadr09 = _read("docs/04_plans/active/aadr-09-micro-kernel-plugins.md")
    assert '"tier_executed"' not in aadr05 and "probe_profile == \"full_design\"" in aadr05
    assert "ba_or_design_or_dep_fail" not in aadr07 and "repro_budget_exceeded" not in aadr07
    assert "Guard Mismatch" in aadr07 and "Guard Pass" in aadr07
    for hook_ev in ('"OuterFence"', '"ReviewRender"', '"ReviewValidate"', "| `lint` (`--fix`)"):
        assert hook_ev in aadr09
    assert "render_md.py" not in aadr09 and "hitl.{identity_source,nodes,hash_spec_md}" in aadr09

    budget_files = [REPO_ROOT / "harness" / "config.yaml", REPO_ROOT / "docs" / "01_requirements" / "agentic-harness-requirements.md", *sorted((REPO_ROOT / "docs" / "03_adr").glob("ADR-*.md")), *sorted((REPO_ROOT / "docs" / "04_plans" / "active").glob("aadr-*.md"))]
    for p in budget_files:
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if not line.lstrip().startswith("|"):
                assert len(line) <= 1350, f"{p.relative_to(REPO_ROOT)}:{i} exceeds 1350 chars ({len(line)})"

    for rel in ARCH_TEST_FILES:
        src = _read(rel)
        sloc = [ln for ln in src.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        assert len(sloc) <= 500, f"{rel} SLOC {len(sloc)} > 500"
        for node in ast.parse(src).body:
            if isinstance(node, ast.FunctionDef):
                assert ((node.end_lineno or node.lineno) - node.lineno + 1) <= 60, f"{rel}:{node.name} > 60 lines"
                assert len(node.args.posonlyargs) + len(node.args.args) <= 3, f"{rel}:{node.name} > 3 params"
                assert _max_ast_nesting(node) <= 3, f"{rel}:{node.name} nesting > 3"


def test_qa15_anti_loop_and_class_fixes() -> None:
    """Phase 15->16 (Option A): Verify anti-loop skill gates, zero ghost refs, and QA15/16 closures across specs."""
    skill_md = _read(".agents/skills/adversarial-review/SKILL.md")
    prompt_md = _read(".agents/skills/adversarial-review/references/reviewer-prompt.md")
    agents_md = _read("AGENTS.md")
    assert all(tok in skill_md for tok in ("REVIEW_BASELINE.json", "round2_delta", "Step 5.5", "Step 6", "qa_review.{pre_tdd,post_code}.r<N>.json", "work_kind", "blocker` + `major", "null` on `post_code"))
    assert "< 50" not in skill_md and "/qa_review.json" not in skill_md
    assert "settled_decisions" in prompt_md and "round2_delta" in prompt_md and "## Lens Verdict: PASS" in prompt_md
    assert "REVIEW_BASELINE.json" in agents_md and "round2_delta" in agents_md and "[GAP | AMBIGUITY]" in agents_md

    aadr00 = _read("docs/04_plans/active/aadr-00-phase0-formal-verifier-plugins.md")
    aadr04 = _read("docs/04_plans/active/aadr-04-atomic-exec-loop-hooks-static.md")
    aadr07 = _read("docs/04_plans/active/aadr-07-idempotent-deploy-contracts-thin-fsm.md")
    aadr10 = _read("docs/04_plans/active/aadr-10-skill-governance-and-odoo-i18n.md")
    for governed in (skill_md, prompt_md, agents_md, aadr10):
        assert "/grill-me" not in governed
    assert "(HEAD, approval_lock.json, approval_lock.json.sig)" in aadr00
    assert "Maps `01_base/**` strictly to `readonly_external_code`" in aadr00 and "shell=False" in aadr00 and "$;&|><(){}[]*?@#\\n\\r" in aadr00
    assert "unit-relative POSIX paths" in aadr04 and "tasks.repro_test_hashes" in aadr04
    assert "deploy_receipt.<target_env>.json" in aadr07 and "--stage AADR-07 --target-env" in aadr07
    assert "git show <R|M>:..." in aadr07 and "pre_exec_base_sha != null" in aadr07 and "-- harness/config.yaml" in aadr07
    assert "{<target_unit_path>/**, docs/01_requirements/<unit>.md, docs/02_specs/<unit>/**" in aadr07
    assert "REVIEW_BASELINE.json" in aadr10 and "round2_delta" in aadr10 and "unresolved `blocker + major`" in aadr10
    for erd in ("docs/05_workflows/agentic_arch/05_contract_lineage_erd.mmd", "docs/05_workflows/agentic_arch/05a_contract_core_erd.mmd"):
        assert "AADR06_REVIEW_DECISION ||--o{ AADR07_DEPLOY_RECEIPT" in _read(erd)
