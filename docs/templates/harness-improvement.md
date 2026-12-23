# Harness Improvement Experiment: <Title>

Test one bounded harness change against a measured baseline and a fresh rerun.

- **Baseline Revision / Date:** `<git_sha>` / `<YYYY-MM-DD>`
- **Maintainer / Owner:** `<github_user>`

## 1. Observed Baseline

- **Failure evidence:** Representative task and observed error.
- **Earliest upstream gap:** `Context` | `Capability` | `Domain ownership` | `Authority` | `Proof` | `Environment`.
- **Trajectory metrics:** Turns, tool-error retries, ordering violations, token cost, and pinned model.

## 2. Single Bounded Intervention

```text
If <smallest deterministic change> is added at <owner>, then a fresh agent will
<observable change> on <representative job>, because <mechanism>.
Evidence that would weaken this:
Maintenance owner and removal condition:
```

## 3. Verification & Fresh Rerun

- **`premerge` result:** ...
- **Fresh-session rerun:** Outcome compared to baseline.
- **Trajectory delta:** Turns, retries, and token cost delta.
- **Retirement check:** Expired soft-rule/workaround cleanup before re-seal.
