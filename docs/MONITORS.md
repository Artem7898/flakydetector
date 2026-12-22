# Events and monitors

`ExecutionEvent -> ComparisonPolicy -> MonitorEngine -> MonitorObservation` is separate from
`StaticFinding` and `TriageProposal`. Monitors are replayable pure functions. Results carry
versions, event references, facts, limitations and `detected`, `not_detected` or
`insufficient_evidence`. Confidence describes a bounded observation, not a calibrated probability.

## Recorded identity

Events include workspace/repo, session/run/invocation/attempt/phase, full parameterized nodeid,
worker, timestamp, sequence, outcome, failure kind, source-file hash and structured provenance.
The recorder folds the setup, call and teardown phases into attempts. Missing setup or
teardown yields an incomplete attempt. An explicit unexpected `error` in any
phase makes a complete attempt an error. The daily rollup separately counts
call phases, so a setup failure without a call contributes no call. Expected
outcomes remain distinct. The invocation key combines workspace, repository,
run, full nodeid, worker and invocation ID. A retry requires a higher attempt
number within that key and a start time at or after the failed attempt.
Idempotent replay does not increase counts. Reuse of an ID with different bytes is a
conflict. Collection errors and worker crashes must not be fabricated as ordinary assertion results.
Collection order is not worker execution order. A `gw0` name is not a durable machine identity.

Comparable provenance requires a known clean revision and components for Python, installed
packages, configuration, collection, external-state identity, seed identity and image. Missing
components result in `unknown`; differing components in `incompatible`. These are recorder/operator
attestations, not proof all hidden state is controlled. Retries are not independent sessions.

## Monitor decisions

| Monitor | Required evidence and behavior |
|---|---|
| pass_on_retry | Complete failed attempt followed by pass in one invocation under comparable context |
| intermittent_same_commit | Pass/fail in separate runs for the same nodeid/revision/comparable context |
| failure_rate_window | Failure rate among terminal outcomes of attempt 1. Defaults require 10–20 comparable first attempts and a rate above 20%. Consistent failures can also trigger this monitor |
| order_permutation | Controlled order experiment with at least three runs per order, all first attempts passing for one order and failing for another. Only this comparison ignores collection order |
| worker_specific | Controlled image experiment with the same test in at least ten runs per image and a gap greater than 0.05 between Wilson intervals. This association is exploratory |
| timeout_variance | At least three timeouts in the latest ten first attempts and a median duration above twice the previous ten’s median (floor 1 ms). Low-confidence timing signal without a causal conclusion |
| infra_blast_radius | At least five distinct failing tests and failures in at least 80% of complete first attempts in one recorded run. Without trusted external corroboration this is only a suspected incident |
| static_risk_only | Static findings without comparable history; risk_detected, not observed flaky behavior |

Extended thresholds are deterministic implementation policies, not validated universal SLOs.
Their acceptance tests use constructed examples. Ordinary HTTP recorder keys cannot submit
external corroboration; confirmed infrastructure incidents need a separately trusted adapter.
A monitor extension is trusted Python code registered server-side, never an uploaded executable.

## Recorder execution

The actual pytest plugin writes events when `--flaky-trail` is set. Configuration IDs
`--flaky-trail-env`, `--flaky-trail-image`, `--flaky-trail-seed-id` must describe your setup.
They do not change external services or randomness. Use `--flaky-trail-experiment`,
`--flaky-trail-treatment-axis` and `--flaky-trail-treatment` only for deliberately controlled
experiments; see `pytest --help` for the exact currently installed flags.

The required CI matrix covers Python 3.12 and 3.13 with pytest 9.0.3, 9.1.0 and
9.2.0. To reproduce a single job from the repository root, install uv 0.12.18 and run

```sh
python scripts/runtime_matrix.py --python 3.13 --pytest 9.2.0 --freeze runtime-environment.txt
```

Each run creates a temporary virtual environment. It combines the API dependencies
from `uv.lock`, the shared plugin dependencies from `scripts/runtime_requirements.txt`
and one pytest pin from `scripts/runtime/`. uv checks package hashes before the script
installs the local checkout. The script writes the installed packages to the requested
file, then runs three integration modules for execution evidence, provenance
and runtime behavior with xdist, rerunfailures and pytest-asyncio.
Missing plugins, empty runs and skipped cases fail the job. CI uploads the package
list for each combination.

With local xdist, the controller initializes SQLite WAL and both schemas before worker
startup. Only workers record test reports. A bounded retry handles SQLITE_BUSY during
the first journal transition. Each event still has its own ID. A retention operation
removes both the selected events and the corresponding idempotency keys.

## History, SLO and change signals

The report states which population each metric describes. A first-attempt failure rate
counts complete passed, failed and error outcomes of attempt 1 only. A retry
left after pruning or partial import contributes to the final rate if it is
the last recorded attempt and has an eligible outcome. Its invocation stays
outside the first-attempt denominator. Quarantined failures remain visible.
With no eligible first attempts, the rate is null. A configured first-attempt
threshold then yields exit 2.
Precision uses independently reviewed TP/(TP+FP). Lifecycle events provide triage and
fix medians and unresolved age in both CLI and HTTP reports. Fixed-window changes are
exploratory observations. They do not establish a cause.

### Working with a long history

A full replay accepts at most 10,000 events and 4,000,000 bytes of stored JSON. Use
`report --run-id ID` or `export --run-id ID` to select a specific run. The `run`
command selects its own new session before checking these limits. A single oversized
run can still exceed the replay budget. Run filters select execution events only.
Lifecycle and quarantine data remain scoped to the repository.

```bash
uv run --frozen flakydetector-evidence --db data/events.db --repo owner/project rollup --limit 30
uv run --frozen flakydetector-evidence --db data/events.db --repo owner/project export --output data/events.jsonl
uv run --frozen flakydetector-evidence --db data/copy.db --repo owner/project ingest data/events.jsonl
```

The daily rollup uses the UTC day of event completion. Pass a non-null `next_cursor`
as `--cursor YYYY-MM-DD` to request older days. Calls with `expected=false` and
outcome `passed`, `failed`, `error` or `rerun` contribute, including retries.
The latter three outcomes count as failed calls. The
[API reference](api_reference.md) explains the denominator.

The CLI exports metadata without tracebacks in pages. Offline `ingest` streams a regular
JSONL file in one transaction, checking each line against 256 KiB and the selected
workspace and repository. Any invalid row or conflict rolls the import back. Exact
repeats count as duplicates. Use a separate destination for metadata stripped of
tracebacks, since it may differ from the original local records. Schedule large imports
away from concurrent recording because SQLite serializes writers. HTTP uploads retain
the 2,000-event request limit.

Back up the database before pruning. For example, appending `prune --retention-days 30`
to `flakydetector-evidence --db data/events.db --workspace local --repo owner/project`
removes execution events in that repository whose end time is strictly older than
30 days. Legacy trails, other repositories, lifecycle data and quarantine audits remain.

### Evaluating a policy

A runtime-only policy may set `max_expired_quarantine`, `max_first_attempt_failure_rate`
and `minimum_terminal_invocations`. Omit static thresholds when no static report is
available. Reviewed precision requires independently reviewed findings.

For a combined gate, create `policy.json` with the desired thresholds. For example,
`{"static_fail_on":"high","new_only":false,"minimum_analysis_coverage":1.0}` checks all
findings and requires complete file coverage. Pass a trusted matching CLI JSON report
from the same workspace. Check repository and revision before pairing the artifacts.

```bash
uv run --frozen flakydetector . --format json --output data/static.json --fail-on none
uv run --frozen flakydetector-evidence --db data/events.db --repo owner/project report \
  --policy policy.json --analysis data/static.json
```

The static report must use schema 3.0.0 and fit within 32,000,000 bytes.
For static severity or coverage checks, a narrowed or missing `scan_scope`
yields exit 2 with `analysis_scope` in `unavailable`. The gate divides files
parsed by the number of target files available before Git selection. Use a
full scan at the project root to evaluate a repository-wide policy. With a report
the threshold defaults to high. Set `static_fail_on` to `none` to disable the severity
threshold. Missing input for a requested threshold or insufficient exposure yields
exit 2 and an `unavailable` entry in the gate report. A decided violation returns 1.
A passing decision returns 0.
