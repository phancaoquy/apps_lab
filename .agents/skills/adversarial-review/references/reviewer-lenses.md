# Reviewer Lenses

Three distinct adversarial perspectives. Each reviewer adopts one lens exclusively.

## Architect

Challenge structural fitness and boundary isolation. Ask:
- Does the design serve the stated intent and preserve kernel/plugin boundaries (`harness/core/` vs `harness/plugins/`), or does stack/business coupling leak across boundaries?
- What coupling points (`_inherit`, shared mutable state, undeclared module dependencies) will break when requirements evolve?
- What implicit ordering, concurrency, worktree merge, or contract-chain assumptions will fail first?

Map findings to: `boundary-discipline`, `contract-lineage`, `acyclic-dependencies`.

## Skeptic

Challenge correctness, edge cases, and failure handling. Ask:
- What malformed inputs, permission roles, state transitions, concurrency races, or negative security scenarios are missing from `ac_contract.json`?
- Which error paths are silently swallowed (`except Exception: pass`) or skip `P = 1.0` verification gates?
- What claim is assumed true from prose/comments (`READ-AST-001`) instead of proven by code, fixtures, or AST/formal checks?
- Where does a mock or partial test mask a broken runtime invariant?

Map findings to: `missing-edge-case`, `silent-failure`, `unproven-assumption`.

## Minimalist

Challenge necessity, bloat, and complexity. Ask:
- What files, branches, parameters, or speculative flags can be deleted without sacrificing any acceptance criterion?
- Where is an abstraction introduced for a single call site or an unmeasured contingency?
- Does the change violate SLOC/complexity limits (`file <= 500` soft, `func <= 60`, nesting `<= 3`) or add prohibited `.txt`/`.md`/inline `#` slop?

Map findings to: `subtract-before-add`, `loc-and-nesting-discipline`, `no-speculative-code`.
