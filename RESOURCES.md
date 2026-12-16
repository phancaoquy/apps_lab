# Agentic Harness Resources

## Knowledge

### Primary External Sources
- [Anthropic — *Building Effective Agents* (2024)](https://www.anthropic.com/engineering/building-effective-agents)
  Distinguishes deterministic **Workflows** from open-ended **Agents**. Use for: understanding the Thin FSM vs. Worker LLM boundary.
- [Anthropic — *Effective Harnesses for Long-Running Agents* (2025)](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents)
  Solves the *shift-change problem* via Initializer + Coding Worker sessions, JSON feature lists, progress logs, git commits, and E2E verification. Use for: `features.json`, `tasks.json`, `timeline.jsonl`, and `SessionStart`.
- [Birgitta Böckeler / Martin Fowler — *Harness Engineering* (2026)](https://martinfowler.com/articles/exploring-gen-ai/harness-engineering.html)
  Defines $\text{Agent} = \text{Model} + \text{Harness}$ and splits control into **Guides (Feedforward)** vs. **Sensors (Feedback)**. Use for: Soft Rules vs. Hard Rules.
- [Princeton/Stanford — *SWE-agent: Agent-Computer Interfaces Enable Automated Software Engineering* (`arXiv:2405.15793`)](https://arxiv.org/abs/2405.15793)
  Introduces **Agent-Computer Interfaces (ACI)**: compact tool interfaces and compressed error signals instead of raw shell output. Use for: `--format=goal` (< 250 tokens) and `ICodeSearch`.
- [*Developing LLM-based Multi-Agent Systems in Software Engineering* (`arXiv:2608.11965`)](https://arxiv.org/abs/2608.11965)
  Multi-agent role isolation (`1 writer / 1 scope`) and Generator/Evaluator separation. Use for: scaling S1+S2 to S3 (Paseo + SLP).
- **Multi-Agent SE — *Graph Engineering for Multi-Agentic Systems: The Andrew Ng Playbook***
  Transitions from single-agent loops (*Loop Engineering*) to stateful graph topologies (*Execution Graph* vs. *Knowledge Graph*, edges as contract gates, reflection loops, and multi-agent division of labor). Use for: Thin FSM / DAG orchestration and S3 architecture.

### Internal `apps_lab` Ground Truth
- [`docs/01_requirements/agentic-harness-requirements.md`](docs/01_requirements/agentic-harness-requirements.md)
  System requirements `AADR-01` → `AADR-08`, Openness 3-filter guard, and 15 JSON data contracts.
- [`docs/01_requirements/aadr-08-module-technical-docs.md`](docs/01_requirements/aadr-08-module-technical-docs.md)
  Extension branch `AADR-08` (Module Technical Docs, Version Bump & Dual-Baseline Release Ledger).
- [`docs/05_workflows/agentic_arch/README.md`](docs/05_workflows/agentic_arch/README.md)
  5 Agentic architecture diagrams (`01_system_architecture` → `05_contract_lineage_erd`) and 1-to-1 traceability matrix.
- [`docs/WORKFLOW.md`](docs/WORKFLOW.md)
  Authority, Scope, and Four Enforcement Levels (Local validation, Hook, CI, Branch protection).
- [Odoo 19.0 Official View Architectures](https://www.odoo.com/documentation/19.0/developer/reference/user_interface/view_architectures.html) & [`01_base/` Form Group Compiler](01_base/community/addons/web/static/src/views/form/form_compiler.js)
  Odoo 19 view patterns (`<form>`, `<list>`, `<kanban t-name="card">`, `<search>`) and `OuterGroup`/`InnerGroup` (`maxCols=2`, `col-lg-6`). Use for: `XML-LAYOUT-001..010`.
- [`.agents/skills/odoo-19.0/references/odoo-19-view-guide.md`](.agents/skills/odoo-19.0/references/odoo-19-view-guide.md) & OCA XML View Guidelines
  Odoo 19 view syntax + OCA naming (`<model>_view_<type>`) and semantic XPath conventions. Use for: `odoo-ui-design` (`xml_only`).

## Wisdom (Communities)
- None registered yet. *(Note: will update if the learner joins a community forum or peer group such as Anthropic Developer Discord or OCA.)*

## Gaps
- Add direct architectural references for **SLP + Paseo (S3)** when transitioning lessons to the S1+S2 → S3 multi-agent phase.
