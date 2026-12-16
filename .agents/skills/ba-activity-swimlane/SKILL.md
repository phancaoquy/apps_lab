---
name: ba-activity-swimlane
description: Creates true multi-role PlantUML swimlane activity diagrams (|Lane| columns with cross-lane transitions), validates flow structure with puml-activity-lint.mjs, and renders .puml to .svg/.png.
metadata:
  owner_layer: ba-pipeline
  portability: generic+agy
  language: en
---

> **Isolated BA Layer (`ba-pipeline`):** Stack-agnostic Post-BPMN diagram skill for multi-role cross-lane workflows. For canonical `AADR-01` specs (`docs/02_specs/<unit>/flow.mmd`), Mermaid remains the primary gate artifact; use this skill when stakeholders need fixed-column PlantUML swimlanes (`docs/05_workflows/` or `docs/02_specs/<unit>/`).

# `ba-activity-swimlane` — True Multi-Role Swimlane Diagram (PlantUML)

## Goal

Render complex multi-role business workflows as PlantUML swimlane activity diagrams (`|Role Lane|`) where columns stay fixed vertically, handoffs cross cleanly between actors, decisions render as UML diamonds (`if (...) then (...) else (...) endif`), and every path terminates cleanly (`stop` / `end`).

## Hard Rules

1. **Author Semantic `.puml` Only:** Let PlantUML compute coordinates; never hand-code pixel positions.
2. **Pre-Render Structural Lint Mandatory:** `.agents/skills/ba-activity-swimlane/render.sh` runs `puml-activity-lint.mjs` BEFORE calling `plantuml.com` (checking `start`, `stop`/`end`, balanced `if`/`endif`, decision branch labels, and `>= 2` lanes). Fix structural errors prior to rendering (`<= 2` retries).
3. **Internet Trade-Off Warning:** `render.sh` encodes `.puml` source and calls `https://www.plantuml.com/plantuml/`. Do **not** run on confidential/regulated workflows unless using a local PlantUML binary.
4. **Inspect Rendered Image After Compile:** When `--png` is generated, visually inspect the rendered PNG (arrow direction, actor lane ownership, zero dead-ends, readable routing) because automated lint verifies structure rather than role accuracy.
5. **Explicit Lane Confirmation:** Confirm the extracted actor lane list with the stakeholder before writing `.puml` when roles are inferred from prose.
6. **Clean PlantUML Syntax:**
   - Place `|Lane|` **immediately before** each `:activity;` belonging to that actor, and re-declare `|Lane|` inside `if`/`else` branches whenever actors switch.
   - Omit outer quotes `"..."` around activity labels (PlantUML parses raw Unicode directly cleanly without extra quotes).
   - Use `repeat` / `repeat while (...)` (`backward:` for retry steps) instead of manual backward `->` arrows, and never use beta `goto`/`label`.

## Workflow

1. **Check Preconditions:** Confirm target path (`docs/05_workflows/<slug>-swimlane.puml` or `docs/02_specs/<unit>/<slug>-swimlane.puml`), `python3`, `node`, and network availability (`render.sh` trade-off applies).
2. **Extract Steps, Lanes & Decisions:** Read finalized inputs (`docs/00_raw_inputs/`, `docs/01_requirements/<unit>.md`, or `docs/02_specs/<unit>/`) and confirm actor lanes with the human if needed.
3. **Author `.puml`:** Follow [`references/example-movie-booking.puml`](./references/example-movie-booking.puml) (`!theme plain`, `start`, `|Lane|`, `if/then/else/endif`, `stop`).
4. **Lint & Render:**
   ```bash
   node .agents/skills/ba-activity-swimlane/puml-activity-lint.mjs <path/to/diagram.puml>
   bash .agents/skills/ba-activity-swimlane/render.sh <path/to/diagram.puml> --png
   ```
5. **Visual & Coverage Check:** Verify every requirement step, decision branch, loop, and outcome reaches `stop`/`end` in the rendered output.

## References

- [Structural Activity Linter](./puml-activity-lint.mjs)
- [PlantUML Encoder](./plantuml_encode.py)
- [Render Wrapper](./render.sh)
- [Example Multi-Lane Swimlane](./references/example-movie-booking.puml)
- [Valid Fixture](./fixtures/valid-swimlane.puml) | [Invalid Fixture](./fixtures/invalid-swimlane.puml)
