# Static rule regression measurements

These measurements describe agreement with synthetic labels used during development.
The examples were selected to expose edge cases, and the implementation was revised
using those examples. A passing case says nothing about how often a test fails.

## Reproduce

Use the locked development environment from the repository root.

```bash
python scripts/evaluate_corpus.py \
  --input tests/corpus/audit_controls.jsonl \
  --synthetic-regression --output artifacts/rule-metrics.json
python -m pytest -q tests/unit/test_rule_corpus.py
```

Each JSONL record specifies its source, source hash, target rule and expected
static label. The evaluator passes the source text to the analyzer without importing
or executing that example. It checks whether the target ID appears at least once.
Other IDs can coexist. Each group of four examples contains two positive and two
negative controls. The `test` split here is for regression checks only, with no independent
review or blind holdout. The six controls in `product_controls.jsonl` are separate.

The report includes a matrix for every ID in `by_rule` and a total over cases.
Only complete analyses enter the confusion matrix. Precision is TP / (TP + FP),
recall is TP / (TP + FN). An undefined denominator yields `null`. If any analysis
is incomplete, the evaluator withholds both rates for its rule and for the aggregate.

## Measured results

The original 92 examples for 23 rules reproduce the [audit](AUDIT.md) inputs.
Ruleset 3.0.0 at `83d8216` had 35 true positives, 11 false positives,
11 false negatives and 35 true negatives. Ruleset 3.1.0 matched all 92 of these
labels, plus four new controls for FD-TIME-003. Ruleset 3.2.0 adds eight
controls for delegating mocks and four for direct HTTP client constructors.
Ruleset 3.3.0 covers loop expressions and matches the same labels. The loop
and short-circuit tests in `test_loop_headers.py` run separately.
All 108 analyses completed, with 54 positive and 54 negative labels. Most rules have
only two positive cases, so missing one changes their recall by 0.50. The historical
columns describe the smaller corpora for those versions.

The evaluator reports dataset hash
`cfa02648dc0d9a44813ca55fa84b542758c1fad5798a68445db6996053c60b7b`.

| Rule | 3.0.0 TP/FP/FN/TN | 3.1.0 TP/FP/FN/TN | 3.3.0 TP/FP/FN/TN | 3.3.0 precision | 3.3.0 recall |
|---|---|---|---|---:|---:|
| FD-ASYNC-001 | 2/1/0/1 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-ASYNC-002 | 2/0/0/2 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-ASYNC-003 | 1/0/1/2 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-CACHE-001 | 1/0/1/2 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-CONCURRENCY-001 | 2/0/0/2 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-DB-001 | 1/1/1/1 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-ENV-001 | 2/0/0/2 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-ENV-002 | 1/0/1/2 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-ENV-003 | 2/1/0/1 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-FIXTURE-001 | 1/0/1/2 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-FS-001 | 1/0/1/2 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-FS-002 | 1/0/1/2 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-MAINT-001 | 2/0/0/2 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-NET-001 | 2/0/0/2 | 2/0/0/2 | 4/0/0/4 | 1.00 | 1.00 |
| FD-NET-002 | 1/1/1/1 | 2/0/0/2 | 4/0/0/4 | 1.00 | 1.00 |
| FD-ORDER-001 | 1/1/1/1 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-ORDER-002 | 1/1/1/1 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-POLL-001 | 2/2/0/0 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-PRECISION-001 | 2/1/0/1 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-RANDOM-001 | 1/1/1/1 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-STATE-001 | 2/0/0/2 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-TIME-001 | 2/1/0/1 | 2/0/0/2 | 4/0/0/4 | 1.00 | 1.00 |
| FD-TIME-002 | 2/0/0/2 | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |
| FD-TIME-003 | new | 2/0/0/2 | 2/0/0/2 | 1.00 | 1.00 |

## What the controls do and do not cover

- **Polling.** FD-TIME-003 flags a comparison using `time.time()` or
  `time.time_ns()` inside a while condition. A clock adjustment may change the
  wait. For an elapsed timeout, compute and compare deadlines using the same
  monotonic clock. A test of a real calendar boundary may intentionally need the
  wall clock. FD-TIME-002 can also fire on the same expression.
- **Mocks and aliases.** The [mock delegation controls](RULES.md)
  cover forwarding via `wraps` and `side_effect`, explicit return values and
  `DEFAULT`. HTTPX controls include named and inline clients, sync and async
  requests, named mock transports and direct `MockTransport` constructors.
  Arbitrary factory return types such as `client = make_client()` remain unknown.
  The presence of a call in the source does not establish a real request.
- **State.** Python and legacy NumPy seeds are tracked separately. The analyzer
  does not follow every generator API, for example
  `assert np.random.default_rng().random() < 0.5`. Environment restoration
  requires a visible save and a matching literal key in a direct finally cleanup.
  Dynamic keys can still produce unnecessary warnings.
- **Resources.** A bare `asyncio.create_task(...)` discards a handle. Passing
  tasks through arbitrary containers or callbacks is outside the tested pairing.
  The file controls cover direct `Path(...).open()` calls, without general
  receiver inference. Read-only SQLite recognition is limited to a literal
  SELECT in a supported fixture. No SQL or Python is run to resolve semantics.
- **Interpretation.** No attempt history, causal label, probability calibration or
  classifier performance is measured here. For a separate study with reviewed
  data, see the [benchmark protocol](BENCHMARK.md).
