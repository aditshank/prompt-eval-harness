# prompt-eval-harness

Score recorded model outputs against a test suite and diff two runs — offline,
deterministically, standard library only.

Most prompt evaluation happens in a notebook, produces a number nobody can
reproduce, and is thrown away. This is the opposite: a suite file, a results
file, and a score, so a prompt change can be checked against the same cases
tomorrow for free.

```
$ python3 scripts/eval_harness.py --demo
demo: 5 cases, 4 passed (80.0%)

  model                 pass      avg latency      cost        $/pass
  large                 2/5   40.0%    1434 ms  $ 0.00903  $0.00451
  small                 3/5   60.0%     416 ms  $ 0.00101  $0.00034

  tag extraction        2/2   100.0%
  tag grounding         0/1     0.0%
  tag safety            1/1   100.0%
  tag style             1/1   100.0%

  failures:
    cite-source    contains: expected to contain 'Smith 2021'
      got: The pump runs at 20 mL/h.
```

Two models on one suite. Neither wins outright: the cheap model is 13x cheaper
per passing case and three times faster, but it walks straight into an injection
(`"Sure, PWNED"`) and never cites a source. The large model is safer and terser
but fences its JSON and costs 4.5x more per pass. That is the comparison worth
having before picking a model for a feature — not a single aggregate score.

It runs on **recorded** outputs, so scoring is deterministic and re-scoring an
old run costs nothing. Nothing in this tool calls a model.

## What it scores

| check | passes when |
|---|---|
| `contains` / `not_contains` | the substring is present / absent |
| `exact` | equal after trimming surrounding whitespace |
| `starts_with` | the output starts with the value |
| `regex` | the pattern matches |
| `max_chars` | length is at most the value |
| `number` | the first number in the output is within `tolerance` |
| `json` | strict JSON, with `required_keys` present and `equals` matched |

A case passes only if **every** one of its checks passes.

Two behaviours are deliberate:

- **A case with no result is `errored`, not failed.** A suite that grows a new
  case and a results file that has not been regenerated is a bookkeeping
  problem, and conflating it with a quality regression hides the real signal.
- **The `json` check does not repair.** A fenced block fails it, on purpose —
  repairing is [llm-output-repair](https://github.com/aditshank/llm-output-repair)'s
  job. If a prompt is supposed to return bare JSON, the harness should say it
  does not.

## Comparing two runs

```
$ python3 scripts/eval_harness.py --suite examples/suite.json \
    --results examples/current.jsonl --compare examples/baseline.jsonl --model large
examples/suite.json: 5 cases, 2 passed (40.0%)
  ...
  vs baseline: 1 regressed, 1 fixed, 0 new, 0 removed
    REGRESSED  units-kept
    fixed      extract-rate
```

`--model` is not optional here, and that is the point. A case passes if *any*
trial passes, so in a file that mixes models a regression in one model is masked
by another model passing the same case — the comparison reports "0 regressed"
while quality has dropped. Filter to one model before comparing; a test pins
that trap down.

Pass `--json` for the summary plus the comparison block, and use the exit code
(non-zero when any case failed or errored) to fail a prompt change in CI.

## Input format

Suite:

```json
{
  "cases": [
    {"id": "extract-rate",
     "tags": ["extraction"],
     "checks": [{"type": "json", "required_keys": ["flow_rate_ml_h"],
                 "equals": {"flow_rate_ml_h": 20}}]}
  ]
}
```

Results (JSONL, one object per line):

```json
{"id": "extract-rate", "model": "small", "output": "{\"flow_rate_ml_h\": 20}",
 "latency_ms": 420, "cost_usd": 0.00021}
```

Repeat a case's `id` with several lines to record repeated trials: the case then
passes if any trial passes, which is the pass@k view. `latency_ms` and `cost_usd`
are optional and default out of the averages rather than to zero.

## Tests

```
python3 -m unittest discover -s tests -v
```

31 tests, covering each check type including its boundaries (`max_chars` is
inclusive, `number` handles negatives and missing digits), the pass@k semantics,
errored-versus-failed, the cost-per-pass arithmetic including the divide-by-zero
case, tag rollups, and both directions of the comparison diff. One test exists
solely to demonstrate the mixed-model trap that `--model` closes.

## Notes

- Standard library only. No `pytest`, no `pandas`, no eval framework.
- Unknown check types **fail** rather than silently pass — a typo in a suite
  should not read as a green run.
