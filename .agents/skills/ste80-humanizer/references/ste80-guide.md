# STE80 Technical Reference & Examples

Concise companion examples for `.agents/skills/ste80-humanizer/SKILL.md`. Keep code blocks, paths, `[STATE | SUBSTATE]` headings, and `**Label:**` keys verbatim.

## Common Plain-Word Swaps (Technical Prose)

| Heavy / AI Word | Plain Alternative |
| --- | --- |
| `utilize`, `leverage`, `employ` | `use` |
| `initiate`, `commence` | `start` |
| `terminate`, `cease` | `stop` |
| `eliminate` | `remove` |
| `facilitate`, `assist` | `help` |
| `attempt` | `try` |
| `retains` / `obtain` / `acquire` | `keeps` / `get` |
| `indicate`, `demonstrate` | `show` |
| `identify`, `locate` | `find` |
| `furthermore`, `moreover`, `additionally` | `also`, or start a new sentence |
| `however` | `but` |
| `in order to` | `to` |
| `due to the fact that` | `because` |
| `prior to` / `subsequent to` | `before` / `after` |
| `make a decision` / `perform an analysis` | `decide` / `analyze` |

*(Standard technical verbs like `check`, `verify`, `test`, `ensure`, `modify`, and nouns like `harness` are allowed when exact.)*

## Compact Technical Before / After Examples

### Architecture Note (Not-X-but-Y + Nominalization + Dash)
- **Before:** It's not just a faster linter—it's a robust guardrail that leverages AST parsing to perform verification of `02_modules/`, ensuring zero slips.
- **After:** The AST checker scans `02_modules/` statically on each edit. It catches disallowed imports and comments before commit `W`.

### Procedure Step (Passive + Condition Last + Multi-Clause)
- **Before:** When changes have been pushed by a worker, an upgrade should be attempted after checking that the schema baseline isn't missing.
- **After:** Before running `-u`, verify the target environment has a resolved schema baseline. Then upgrade the module cleanly.

### Operational Summary (Preserving Modality & `agentic-state-output`)
- Keep uncertainty explicit: `The container may have timed out before writing deploy_receipt.json. Check the log.`
- Keep operational formatting untouched:
  - `[DONE | REVIEW_REQUIRED] T-01 / AADR-06: Ready for review.`
  - Keep `- **Execution & Proof:**`, `- **Scope Modified:**`, `- **Assumptions & Residual Risks:**`, `- **Review Action Required:**` verbatim.
