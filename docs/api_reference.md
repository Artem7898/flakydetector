# HTTP API 3.0.0

The analysis and feature schemas use version 3.0.0. The OpenAPI `info.version` and
`/health` report application version {{ release }}. Inspect the running service at
`/api/docs` or download `/api/openapi.json` for the request and response models.
Frontend and backend must be upgraded together. Paths below are prefixed by `/api/v1`.
Each sensitive route checks the capabilities granted for the workspace. In local mode, loopback
operator access is convenient, but source return is still disabled unless explicitly enabled.

| Method/path | Capability | Contract |
|---|---|---|
| POST /analyze | analyze + findings:read | file_content, file_path, optional log_content/use_ml_classifier |
| POST /analyze/file | analyze + findings:read | bounded .py multipart file |
| POST /analyze/directory | analyze + findings:read | bounded .zip, processed in killable child |
| POST /export | export and, for source, source:read | analysis, format=json/sarif, include_source, confirm_source |
| POST /events | events:write | Up to 2,000 versioned events, 256 KiB of canonical JSON per event. ID conflicts return 409 and oversized events return 413. |
| GET /events | events:read | Takes repo, cursor, limit and optional run_id. A page contains up to 10,000 events and 4 MB of stored JSON. Use next_cursor to continue. A legacy row larger than the page limit returns 413. |
| GET /monitors | events:read | Observations and attempts for repo, optionally filtered by run_id. A history over 10,000 events or 4 MB of stored JSON returns 413. |
| GET /stats/{repo} | events:read | Nullable metrics and exploratory changes with optional run_id. The same replay limits apply. |
| GET /rollup | events:read | Repository totals by UTC completion day. Takes repo, optional date cursor and limit. |
| GET /ranking | events:read | Retry time by test for repo. Optional since (inclusive), before (exclusive) and limit (1–100, default 25). |
| POST /quarantine | quarantine:write | repo/nodeid/source_hash/owner/issue/reason/ttl_days |
| GET /quarantine | events:read | Exact entries for repo |
| POST /quarantine/{entry_id}/renew | quarantine:write | expected_version, reason, ttl_days |
| POST /quarantine/{entry_id}/revoke | quarantine:write | expected_version, reason |
| GET /quarantine/{entry_id}/audit | events:read | versioned actor/entry audit |
| POST /lifecycle | lifecycle:write | The server sets the actor for lifecycle and review events. A verified offline review is required for independent precision metrics. |

All three analysis routes accept the query parameter `include_source`, which defaults to false.
Multipart uploads use the field `file` and accept `use_ml` in the query. The JSON route
reads `use_ml_classifier` in the request body. Both model options default to false.

`workspace=local` is the query default. HTTP history needs `--evidence-db` or `FLAKY_EVIDENCE_DB`.
Without a database, history endpoints return 503. Ordinary ingest does not
accept arbitrary collector identities or external infrastructure corroboration.
`/features/importance` and `/search_similar` currently return 503 with an explanation.
Use offline model reports/adapters until isolated provider serving is implemented.

## Paging and replay

For raw events request `GET /api/v1/events?repo=owner/project&limit=1000`. The initial
cursor is 0. Pass back the integer `next_cursor` unchanged, keeping the same workspace,
repository and optional `run_id`. Stop only at null. A short page can mean the 4 MB
byte limit was reached. The cursor tracks insertion order and gaps can follow retention.

If a complete replay returns 413, select a run with `run_id` on `/events`, `/monitors`
or `/stats/{repo}`. The server filters events before applying the limits. Lifecycle
and quarantine counts in statistics still cover the repository. For trends across
many runs use `GET /api/v1/rollup?repo=owner/project&limit=1`. A sample response follows.

```json
{
  "schema_version": "1",
  "daily": [
    {"date": "2026-03-15", "events": 6, "runs": 1, "calls": 2, "failed_calls": 1, "failed_call_rate": 0.5}
  ],
  "next_cursor": "2026-03-15"
}
```

The next request uses `cursor=2026-03-15` to read days strictly before that date.
The page size defaults to 90 days with data, with an allowed range of 1–365.
The most recent UTC day comes first. A null cursor ends the sequence.
These queries see current data. Refresh from the first page after importing older events.

Each day counts event rows and distinct runs with events on that day. Calls include
every non-expected call phase with outcome passed, failed, error or rerun. Failed calls
count the last three outcomes. The ratio is null when there are no eligible calls.
A failed retry followed by success contributes two calls and one failure. The [monitors](MONITORS.md)
use full replay of the selected events for first-attempt rates and cross-run comparisons.

## Retry ranking

`GET /api/v1/ranking?repo=owner/project` reads the [separate aggregation worker's results](OPERATIONS.md).
The endpoint never starts the worker. Dates refer to invocation start days in UTC.
A supplied `since` must precede `before`. The response reports `updated_at`, `pending`,
job `coverage`, `rows` and `more`. With `status=disabled` or `catching_up` it withholds rows.
With `status=current` it ranks tests by decreasing `retry_seconds`, putting unknown costs
last. Rows include first and final failure counts and denominators. The local calculation
can be up to date even when CI jobs are missing.

## Analysis response

The response preserves explicit file/candidate/evidence counts, diagnostics and request identity.
API analysis sets `scan_scope.requested_mode` and `effective_mode` to `full` for the submitted
input. `files_available` counts target files and excludes `conftest.py`. The API has no
information about files outside that input. Git selection is available in the CLI.
`findings` is the canonical versioned static IR. Each finding has rule ID/version, stable identity,
location including Unicode columns, test associations, facts, limitations and suggestions.
`tests_with_risk` counts test candidates whose verdict is `risk_detected`, including
attributed log evidence. The static and model counts (`tests_with_static_risk` and
`tests_with_model_risk`) may overlap, so adding them can double-count a test.
Snapshots and snippets are disabled by default. Digests identify original source without returning
it. With permitted redacted viewing, `source_access`, `source_expires_at` and `source_grant` describe
an expiring projection. A redacted content hash can differ from the original digest.

`risk_detected` is an analysis verdict. It can reflect rules, attributed log evidence or
a model prediction. `model_score` is the raw prediction. Only a separately approved
[calibration](EVALUATION.md) can populate `calibrated_probability` for resolved test
candidates without log features. Other cases return null for that field.
Runtime observations come from separate events/monitors.
The UI never infers an observed flake from a high risk score. Matching static evidence by exact
source-file hash is a content association. It cannot establish repository identity or causation.

## Errors and exports

| HTTP | Meaning |
|---|---|
| 400 | Invalid request or local host |
| 401 | Missing or invalid token |
| 403 | Missing scope, workspace grant or required confirmation |
| 408 | Request body deadline exceeded |
| 409 | Conflicting event ID or quarantine version |
| 410 | Expired source view |
| 413 | Input or replay limit exceeded |
| 422 | Invalid request or failed analysis |
| 503 | History, capacity or optional service unavailable |
| 504 | Worker deadline exceeded |

Check the type of `detail` on a 422 response. The analysis endpoints return a string
for validation errors and may return an `AnalysisResponse` object for a failed analysis.
The latter uses the same source policy as a successful response. Neither case uses
FastAPI's default array of validation errors. Sensitive responses use `Cache-Control: no-store`.

Export JSON returns `classification` and `analysis`. SARIF returns a source-free SARIF object.
Source-bearing export requires an unmodified server grant, source permission and confirmation.
Use the same credential for analysis and export. Reanalyze after rotation or a restart.
For cross-origin browser calls the server answers valid CORS preflights according to its
configured origins, methods and headers. The subsequent API request uses normal token checks.
