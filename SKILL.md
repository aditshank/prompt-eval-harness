---
name: prompt-eval-harness
description: Score recorded model outputs against a test suite of deterministic checks and compare two runs to find regressions, broken down by model and by tag with latency and cost per passing case. Use when choosing between models for a task, checking whether a prompt change improved or regressed quality, or turning a one-off prompt experiment into a repeatable suite.
license: MIT
compatibility: Python 3.9+, no third-party dependencies
metadata:
  author: Aditya Shankar
  version: 1.0.0
---

# Prompt eval harness

Score a results file against a suite file. Deterministic, offline, no model
calls — so a suite can be re-scored against an old run at any time.

## Workflow

1. Write the suite: one case per thing that must be true, with checks that are
   mechanical (contains, regex, json, number). Tags group cases by concern
   (`safety`, `extraction`, `style`).

   ```
   python3 scripts/eval_harness.py --suite suite.json --results run.jsonl
   ```

2. Read the breakdown, not just the headline. Compare models on **cost per
   passing case**, not cost per token — a cheap model that fails a third of the
   suite is the expensive choice.

3. To check a prompt change, run the new prompt, then:

   ```
   python3 scripts/eval_harness.py --suite suite.json --results new.jsonl \
       --compare old.jsonl --model <model>
   ```

   A non-zero exit means something failed or errored, so this gates a prompt
   change in CI.

## Rules

- **Always pass `--model` when comparing.** A case passes if any trial passes,
  so in a mixed-model file one model's regression is hidden by another model
  passing the same case. The comparison will report no change while quality has
  dropped. This is the single easiest way to misuse the tool.
- **An errored case is not a failure.** No result for a case means the run is
  incomplete. Check the errored list before reading the pass rate.
- **Prefer mechanical checks.** `contains`, `regex`, `json` and `number` are
  reproducible and free. Reach for a model-graded judge only when nothing
  mechanical captures the requirement, and then record the judge's verdicts as
  ordinary results so this tool still does the scoring.
- **Do not repair output to make a check pass.** If the prompt is supposed to
  return bare JSON, a fenced block is a failure. Repairing it here would hide
  the regression the suite exists to catch.
- **A new suite case with no results is bookkeeping, not a regression.** Record
  the run before drawing conclusions from a pass rate that moved.

## Output

`evaluate(suite, results)` returns per-case reports; `summarize(reports)` returns
`{cases, passed, pass_rate, errored, models, tags, failures}` where each model row
carries `avg_latency_ms`, `cost_usd` and `cost_per_pass_usd`. `compare(old, new)`
returns `{regressed, fixed, added, removed}`.
