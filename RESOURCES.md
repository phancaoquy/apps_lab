# Agentic Harness Resources

Curated external references and internal `apps_lab` ground-truth docs for studying S1+S2 and S3 multi-agent harness design.

## Primary External Sources

| Source | Core Concept | `apps_lab` Application |
| --- | --- | --- |
| [Anthropic: *Building Effective Agents* (2024)](https://www.anthropic.com/engineering/building-effective-agents) | Deterministic **Workflows** vs open-ended **Agents** | Thin FSM vs Worker LLM boundary |
| [Anthropic: *Effective Harnesses* (2025)](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents) | Shift-change fixes via ledgers and E2E proof | `features.json`, `tasks.json`, `timeline.jsonl`, `SessionStart` |
| [Böckeler / Fowler: *Harness Engineering* (2026)](https://martinfowler.com/articles/exploring-gen-ai/harness-engineering.html) | $\text{Agent} = \text{Model} + \text{Harness}$; Guides vs Sensors | Soft Rules vs Hard Rules |
| [SWE-agent (`arXiv:2405.15793`)](https://arxiv.org/abs/2405.15793) | Compact Agent-Computer Interfaces (ACI) | `--format=goal` (`< 250` tok) and `ICodeSearch` |
| [Multi-Agent SE (`arXiv:2608.11965`)](https://arxiv.org/abs/2608.11965) | Role isolation (`1 writer / 1 scope`), Generator/Evaluator | Scaling S1+S2 to S3 (Paseo + SLP) |
| *Graph Engineering: Andrew Ng Playbook* | Stateful Execution vs Knowledge Graphs | Thin FSM/DAG gates and S3 architecture |

## Internal `apps_lab` Ground Truth

| Document | Coverage |
| --- | --- |
| [`agentic-harness-requirements.md`](docs/01_requirements/agentic-harness-requirements.md) | `AADR-01` to `AADR-08`, Openness 3-filter guard, `15` JSON contracts |
| [`aadr-08-module-technical-docs.md`](docs/01_requirements/aadr-08-module-technical-docs.md) | `AADR-08` technical docs, version bump, Dual-Baseline ledger |
| [`agentic_arch/README.md`](docs/05_workflows/agentic_arch/README.md) | `5` canonical diagrams (`01..05`) and traceability matrix |
| [`docs/WORKFLOW.md`](docs/WORKFLOW.md) | Authority, Scope, and Four Enforcement Levels |
| [Odoo 19.0 View Architectures](https://www.odoo.com/documentation/19.0/developer/reference/user_interface/view_architectures.html) & [`form_compiler.js`](01_base/community/addons/web/static/src/views/form/form_compiler.js) | `<form>`, `<list>`, `<kanban t-name="card">`, `OuterGroup`/`InnerGroup` (`XML-LAYOUT-001..010`) |
| [`odoo-ui-design/SKILL.md`](harness/plugins/odoo-stack/skills/odoo-ui-design/SKILL.md) & OCA XML Guidelines | Odoo 19 syntax, `<model>_view_<type>`, XPath rules (`odoo-ui-design` `xml_only`) |

## Wisdom (Communities)

- **Status:** None registered yet (add if joining groups such as Anthropic Developer Discord or OCA).

## Gaps

- **S3 references:** Add direct architectural sources for **SLP + Paseo (S3)** when transitioning lessons from S1+S2 to S3.
