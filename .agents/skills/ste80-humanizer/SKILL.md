---
name: ste80-humanizer
description: >
  Guide-only writing standard ("80% of ASD-STE100" + AI-tell removal) for clear,
  concise technical prose, docs, specs, and operational summaries.
metadata:
  owner_layer: agentic-core
  portability: generic+agy
  language: en
  version: "4.1.0-apps-lab"
---

# STE80 Humanizer (Guide-Only Technical Style)

Write clear technical English that readers understand on the first pass. Keep all source facts intact and never invent claims or metrics.

This skill applies two lightweight passes as a **Soft Guide (`P < 1.0`)**—there is no deterministic `check-ste` script requirement.

## Compatibility Boundaries (`apps_lab`)

- **Preserve `[STATE | SUBSTATE]` templates:** Keep every `agentic-state-output` structural header and bold-colon list label (`OUT-STATE-001..004`) intact. Do not flatten operational templates into prose.
- **Preserve literals verbatim:** Never alter code spans, CLI flags, file paths, YAML/JSON keys, error codes, or link targets.
- **Respect true modality & technical verbs:** Keep real uncertainty (`may`, `might`, `could`, `may have` + past participle) accurate, and freely use standard engineering verbs (`check`, `verify`, `test`, `ensure`, `modify`, `harness`).

## Pass 1: Remove AI Tells

| # | AI Tell | Watch For | Fix |
| --- | --- | --- | --- |
| 1 | Not-X-but-Y staging | `not just X, but Y`; `it's not X, it's Y` | State the direct claim. Keep contrast only if needed. |
| 2 | One-line closers & fragments | `"That's the real win."`; `"No setup. No config."` | Cut filler closers. Merge fragments into one sentence. |
| 3 | Fake depth & staged run-ups | `at its core`; `Let's dive in`; `Here's the thing` | Start directly with the technical fact. |
| 4 | Forced triads | `fast, reliable, and scalable` | List 3 items only when 3 distinct facts exist. |
| 5 | Dashes as punctuation | Em dashes (`—`), en dashes (`–`), ` -- ` in prose | Use periods, commas, colons, or parentheses instead. |
| 6 | Stacked qualifiers | `could potentially`, `might arguably` | Keep one honest qualifier backed by evidence. |
| 7 | Stock AI buzzwords | `delve`, `leverage`, `robust`, `seamless`, `crucial`, `pivotal`, `showcase`, `tapestry`, `utilize`, `intricate` | Replace with plain verbs and nouns (`use`, `clear`, `tested`). |
| 8 | Shallow `-ing` riders | `...highlighting the need for...`, `...ensuring...` | Cut empty riders or state the causal mechanism. |
| 9 | Missing actor passive | `Data is validated before saving.` | Name the actor (`validate_contract` validates data). |
| 10 | Chatbot leftovers | `"Sure!"`, `"I hope this helps!"`, curly quotes `“...”` | Strip chat framing; use straight quotes `"..."`. |

## Pass 2: STE80 Structure (80% ASD-STE100)

1. **One idea per sentence:** Split overloaded clauses into short, plain statements (target `<= 25` words for descriptions, `<= 20` words for procedure steps).
2. **Condition first:** Put the trigger condition before the action (`If check-ba fails, stop and fix the spec.`).
3. **Active voice & simple tenses:** Prefer simple present, simple past, simple future (`will`), and imperative verbs; preserve `may/might/could have` strictly when expressing uncertain past events.
4. **Verbs over nominalizations:** Write `decide` instead of `make a decision`, `install` instead of `perform an installation`.
5. **One term per concept:** Pick one identifier/noun per component and reuse it consistently instead of rotating synonyms.
6. **Lists over dense prose:** Use numbered steps for ordered procedures and bullets for sets or options.

## Companion Reference

Read [references/ste80-guide.md](references/ste80-guide.md) when rewriting longer specs, PR summaries, or architectural rationales.
