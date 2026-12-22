# Retry cost and controlled quarantine

## Read large histories without replaying the whole ledger

Use a private database on local storage, one workspace per service instance.
Back it up before subscribing. Start with [recorded CI jobs](CI_HISTORY.md)
or a local pytest recording. Run these commands in the installed environment.

```sh
flakydetector-evidence --db data.db --repo owner/name aggregate
flakydetector-evidence --db data.db --repo owner/name ranking --limit 20
flakydetector-evidence --db data.db --repo owner/name ranking --since 2026-10-01 --before 2026-11-01
```

For continuous processing run `aggregate --batch 250 --watch 30` in a separately
supervised process. It catches up in transactions and polls every 30 seconds.
Initial subscription builds an index and queues existing invocation keys under
a write lock. Schedule this outside peak ingestion. Each later insert or deletion
invalidates only its invocation. A crash rolls back the current batch. The next
worker can resume it. The cost projection stores counts, times, context hashes
and event IDs. A single malformed invocation over 4 MB halts calculation until
the operator reviews that invocation. It cannot silently disappear from totals.

Open **Observed behavior** and load the repository, or request
`GET /api/v1/ranking?repo=owner%2Fname&workspace=local` with `events:read`.
The same optional `since` (inclusive), `before` (exclusive) and `limit` (1–100)
apply. The UI displays the top 25 across all retained dates. Status `disabled`
means there is no subscription, `catching_up` means outstanding changes.
Both withhold rows and yield exit 2 for the ranking CLI. `current` describes
the local projection. The separate coverage object describes registered jobs.
The original replay endpoints retain their count and byte limits.

| Measurement | Population |
|---|---|
| First and final failures | Terminal passed, failed and error outcomes of attempt 1 or the last recorded attempt. Missing denominators yield null. |
| Retry seconds | Sum of durations of every phase of additional attempts, grouped by invocation start date in UTC. Gaps and incomplete attempts make the test's cost unknown. |
| Affected runs | Distinct recorded pytest sessions with retries. The CI coverage panel separately counts workflow runs. |
| Comparable window | Failures and sample size in the newest eligible group of 10–20 first attempts. An absent window means there was too little comparable evidence. |

Experiments and controlled treatments are excluded. Parallel execution can
make runner time exceed elapsed pipeline delay. Compare a top-k list frozen
at a chosen cutoff with first-failure and static-severity rankings on the
following period. Do not optimize the cutoff on that period.

To roll back, stop the watch process and run `disable-aggregate` with the same
DB and scope. This removes derived costs and unsubscribes the scope. Source
events, manual waivers and their audit remain intact. Keep the ordinary suite
running during rollout.

## Review a candidate

Use a protected local policy file. Replace the example identities with a numeric
workflow ID from `history ... status`, the exact recorded node ID and the source
tree hash. The numbers illustrate configuration and make no accuracy claim.

```json
{
  "workspace": "local", "repo": "owner/name",
  "workflow": "123456", "branch": "main", "event": "workflow_dispatch",
  "nodeid": "tests/test_cart.py::test_total[usd]",
  "source_hash": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "owner": "QA", "issue": "QA-17",
  "minimum_runs": 20, "window": 50, "minimum_lower_bound": 0.05,
  "lookback_days": 14, "ttl_hours": 6, "max_active": 1, "enabled": false
}
```

```sh
flakydetector-evidence --db data.db --repo owner/name recommend --policy policy.json
flakydetector-evidence --db data.db --repo owner/name recommend --policy policy.json --incident proposed.json --version 1
```

The first command only reads evidence. The second writes a new file only for
a positive recommendation. Process that file separately through the
[incident queue](DELIVERY.md). Inspect the returned reason, observation counts,
95% Wilson lower bound, event IDs and policy digest. A clean CLI exit means
the recommendation was evaluated. Inspect `recommended` and `activated`.

The sample takes at most one first invocation per workflow run, restricted to
the original job attempt and configured branch and trigger. It compares the
latest clean context in the selected window against the exact source hash.
At least ten qualifying runs, at least two successes and two failures, a lower
bound strictly above the configured floor and a complete inventory are required.
Two latest consecutive failures block a recommendation. Unknown contexts, gaps,
non-assertion failures and incomplete evidence cannot justify a waiver.
The inventory trusts the configured producer and recorded provenance. Use a
dedicated operator-controlled database for decisions. PR experiments, JUnit
imports and ordinary unregistered uploads cannot supply qualifying CI runs.

## Apply or withdraw an automatic exception

First evaluate recommendations against independently reviewed histories and
agree on the false-waiver budget. The operator records approval in a protected
copy of the policy with `enabled` true, `reviewed_by` and `review_ref` set.
These fields are declarations. The CLI does not authenticate reviewers.
Schedule `activate-auto` only for reviewed scopes.

```sh
flakydetector-evidence --db data.db --repo owner/name activate-auto --policy approved.json
flakydetector-evidence --db data.db --repo owner/name run --auto-policy approved.json \
  --env-id controlled --image image-id --seed-id seed-id -- tests/
flakydetector-evidence --db data.db --repo owner/name audit-auto --incident-id "$INCIDENT"
flakydetector-evidence --db data.db --repo owner/name revoke-auto --incident-id "$INCIDENT" \
  --actor reviewer --reason "Investigate a new failure"
```

Use `incident_id` from the decision as `INCIDENT`. The run must reproduce the
qualifying context, including plugin settings and collection. A policy alone
never starts retries. Only an already active, matching decision can waive a
recovered assertion in one invocation with a consecutive attempt sequence ending
in a pass. Session errors, strict XPASS, incomplete attempts, other failures
and expired manual exceptions still block the gate. Tests and raw history remain
unchanged. Automatic TTL is at most 24 hours. There is no automatic renewal
or reactivation for the same incident. Changing or omitting `--auto-policy`
withdraws its effect immediately. Revoke to retire the decision permanently.
Manual quarantine remains independent.

## JavaScript and TypeScript

Install the locked Node dependencies with `npm ci --ignore-scripts` in
`dashboard_frontend`. From the repository root, pass explicit local test files
to the Node CLI. Redirect stdout to a SARIF file.

```sh
node dashboard_frontend/src/js-risk.js dashboard_frontend/src/js-risk.test.js > js.sarif
```

The adapter parses JS, JSX, TS and TSX with Rolldown without importing test files.
It recognizes inline `test` and `it` callbacks, including `only` and `concurrent`.
It flags direct `fetch`, `Math.random`, `Date.now` and `setTimeout` calls with
separate FD-JS rule IDs. Aliases, scope shadowing, mocked transports, reachability,
fixture execution and wrapper frameworks require human review. Fingerprints
include the file location and can change when lines move. Python baselines
remain separate. Each request accepts up to 100 local files of 1 MB each and
5,000 results. Invalid or unreadable inputs set exit 2. Review warnings in
the source-free SARIF report. The dashboard upload API continues to accept
Python only. Import actual execution outcomes separately with the JUnit CLI.
