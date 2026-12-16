# Harness Improvement Experiment: <Title>

- **Baseline Revision / Date**: `<git_sha>` / `<YYYY-MM-DD>`
- **Maintainer / Owner**: `<github_user>`

## 1. Observed Baseline

- Representative task & failure evidence: ...
- Earliest upstream gap (`Context` | `Capability` | `Domain ownership` | `Authority` | `Proof` | `Environment`): ...
- Trajectory metrics (turns, tool-error retries, ordering violations, token cost, pinned model): ...

## 2. Single Bounded Intervention

```text
If <smallest deterministic change> is added at <owner>, then a fresh agent will
<observable change> on <representative job>, because <mechanism>.
Evidence that would weaken this:
Maintenance owner and removal condition:
```

## 3. Verification & Fresh Rerun

- `uv run odoo-harness premerge` result: ...
- Fresh-session rerun outcome vs baseline: ...
- Trajectory delta vs baseline (turns / retries / token cost): ...
- Expired soft-rule/workaround retirement check (pre-re-seal): ...
