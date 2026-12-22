# CI history and advisory repeats

The two GitHub workflows are independent, opt-in additions. Existing regression jobs stay required. The importer runs locally against a selected SQLite evidence database. It reads recordings and metadata, and never runs code from an artifact.

## Collect trusted pytest runs

1. Choose a trusted repository and protect its recording workflow and branch. Enable the repository variable `FLAKY_HISTORY=true` only where test names, parameters and run metadata are suitable for GitHub artifact storage. The exporter removes traceback text. IDs can still contain private information.
2. The included `.github/workflows/early-history.yml` runs on pushes to `main` and manual **Run workflow** requests on `main`. It records separate unit and integration shards using Python 3.12. The job keeps pytest's exit status, also exporting evidence on failure. A cancelled runner may stop before publication. Each artifact expires after 14 days.
3. For comparable samples, define `FLAKY_ENV_ID` and `FLAKY_SEED_ID` to identify actual controlled external state and seeds. The job fixes `PYTHONHASHSEED=0` and records the runner image. Labels alone cannot control a service or a random generator. Leave unknown identities empty. Missing components can prevent comparison even with complete delivery.
4. Install the GitHub extra, for example with `uv sync --locked --extra github`. Provide a read-only GitHub Actions token for this repository via `GITHUB_TOKEN` or name another environment variable with `--token-env`. Run the commands from an environment with the package installed.

```sh
python -m flakydetector.ci_integration.history --db data.db --repo owner/name \
  github --workflow early-history.yml --branch main --event push --limit 50
python -m flakydetector.ci_integration.history --db data.db --repo owner/name \
  github --workflow early-history.yml --branch main --event workflow_dispatch
python -m flakydetector.ci_integration.history --db data.db --repo owner/name status
```

The CLI defaults to workspace `local`. Supply `--workspace` before the subcommand if the producer uses a different workspace. Repo and workspace must match the recording exactly. Only the GitHub subcommand needs HTTP support. A status check prints the inventory and coverage as JSON. Exit 0 requires complete coverage. Exit 2 indicates gaps, a pending scan or an error.

When invoking pytest directly, pass an external database as a single argument, e.g. `--flaky-trail-db="$RUNNER_TEMP/history.db"`. An existing file passed as a separate argument can change how pytest discovers project settings before the plugin loads. An explicit root directory alone does not restore those settings.

### Scope, resumption and gaps

Each import reads completed runs of one workflow filename, branch and trigger on GitHub.com, including successful and failed runs. The default trigger is `push`. Cancelled and timed-out runs are also inspected. PR triggers are excluded. To bound a backfill, specify an inclusive creation window such as `--created 2026-01-01..2026-01-07`. Set the window before inspecting test outcomes. GitHub limits filtered workflow searches to 1,000 results. Use smaller windows on busy repositories. The client requests 100 items per page and allows 100 pages per listing. Deleted runs absent from GitHub cannot be discovered.

The importer enumerates attempts, jobs and artifacts on each scan. Each accepted immutable artifact has a durable checkpoint in SQLite. `--limit` bounds **new downloads** per invocation. Repeat the same command after a cap or interruption. Previously sealed artifacts are skipped. Listing errors, changed pagination or a conflicting payload leave the scan pending. Resolve the input problem before retrying. A pending source blocks complete coverage even if another source finishes.

Coverage spans the registered jobs in this workspace and repository. It describes the selected sources, with no claim about unscanned branches, triggers or dates. Each named recording job counts once per workflow attempt. A run attempt without recognizable jobs creates an explicit gap. A failed job alone says nothing about an individual test.

| Field | Meaning |
|---|---|
| `expected`, `received`, `coverage` | Registered jobs, jobs with retained events and their ratio. The ratio is null without a denominator. |
| `complete` | All exported events retained, pytest exited 0 or 1, attempts complete and numbered from 1, no session error. |
| `partial` | Interrupted import or execution, missing phases or attempts, or some events lost after retention. |
| `cancelled`, `unavailable` | Cancelled jobs and gaps such as expired or missing evidence. No outcomes are inferred. |
| `runs`, `is_complete` | Distinct workflow runs and whether every registered job is complete with no scan pending. |

After event retention, coverage is checked against the exact exported count. A checkpoint prevents automatic resurrection of pruned events. Keep the history database for the intended observation window. Backfill into a separate database if an intentional rebuild is required.

One push typically produces only one workflow run per SHA. **Re-run jobs** increments the run attempt, and shards and pytest retries also share one independent run. Use separate manual **Run workflow** requests while the trusted branch remains on the same clean SHA to collect additional run IDs. Import `workflow_dispatch` explicitly. Compare like-for-like environments, record the sampling plan and avoid rerunning only failures. Even separate IDs do not prove statistical independence. Quarantine policy applies additional sample size and context requirements.

### Artifact contract

Use job names `fd-history:MATRIX:SHARD` and upload exactly one directory per job as `fd-evidence-ATTEMPT-MATRIX-SHARD`. Keep matrix and shard labels unambiguous. A fresh recorder DB per job permits automatic selection of a unique pytest run. For multiple sessions, specify `--run-id` and export only the target session.

```sh
python -m flakydetector.ci_integration.history --db "$RUNNER_TEMP/history.db" \
  --repo "$GITHUB_REPOSITORY" pack --revision "$GITHUB_SHA" \
  --workflow-run-id "$GITHUB_RUN_ID" --run-attempt "$GITHUB_RUN_ATTEMPT" \
  --matrix py312 --shard unit --pytest-exit "$EXIT_CODE" --output "$RUNNER_TEMP/fd"
```

The ZIP contains only `manifest.json` (schema 1) and `events.jsonl`. The importer checks scope, SHA, run, attempt, matrix, shard, stream digest and count. Limits are 64 MiB for the download and event stream, 16 KiB for the manifest, 50,000 events and 256 KiB per serialized event. Split larger jobs into shards. Events enter the ordinary evidence ledger in one transaction. The existing HTTP upload limit of 2,000 events is unchanged.

The inventory records GitHub workflow and job IDs, branch, trigger, artifact ID and original pytest run ID. The ledger scopes event and run IDs by job while preserving invocation IDs, workers, parameters and pytest attempt numbers. Diagnostic experiments are rejected by the history importer.

## Repeat changed tests in a PR

Set `FLAKY_EARLY=true` only for trusted same-repository changes on disposable runners. Both test collection and execution run project code. The advisory job checks out base and head separately, with read-only repository access and no persisted checkout credentials. It uses the head dependency environment for both collections. Fork PRs are excluded.

```sh
python -m flakydetector.ci_integration.early --trusted-ci --repo owner/name \
  --base ../base --output "$RUNNER_TEMP/early.json" --max-tests 20 --repeats 3 --seconds 300
```

Run from the head checkout with `CI=true`. The pilot compares collected node IDs, fixture names and changed test files. It prioritizes new IDs and changed fixture dependencies, includes parameter variants, and reports removed IDs. Shared configuration, deleted files and uncertain selection expand the candidate set. A rename may appear as removal and addition. Fixture names alone cannot prove the scope of dynamic dependencies.

Every selected test runs again even after a first pass. Limits are 1–100 tests, 2–5 rounds and 1–900 seconds. Uncertain coverage, incomplete collection or execution, and exhausted budgets yield `insufficient_evidence`. The GitHub job summary gives counts and the artifact lists first outcomes per round. The experiment ledger is temporary. The advisory job may fail without changing the required regression result. Disable either workflow by clearing its own variable. Stop scheduled imports separately.

## Import JUnit final results

```sh
python -m flakydetector.ci_integration.history --db data.db --repo group/project \
  junit report.xml --provider gitlab --report-id pipeline-42-job-7
```

Set GitLab variable `FLAKY_JUNIT_PATH` to the path of an existing test report from an earlier job's artifact or a checked-in sample. The optional `.post` job parses that XML as data and saves `junit-results.json` for seven days. The existing static analysis report is unrelated to runtime tests. Clear the variable to disable the adapter.

The adapter accepts plain UTF-8 JUnit up to 8 MB, including nested suites, namespaces, duplicate names and parameterized cases. It preserves ordinal, suite, class, optional file and duration, and final passed, failed, skipped or error outcomes. Empty or count-mismatched reports are partial. Reusing a report ID with different bytes raises a conflict within the same provider, workspace and repository. The versioned results live in `ci_junit_reports`. They supply no pytest phases, inferred retries, independent-run denominator or quarantine evidence.
