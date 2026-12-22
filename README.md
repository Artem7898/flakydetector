# FlakyDetector

Find risky Python test patterns without running the code. Record actual pytest
outcomes separately and review retries, shared state and changes over time.

**0.3.0 candidate** · Artem Alimpiev · [Русская версия](README.RUS.md) ·
[Upgrade guide](docs/MIGRATION_0.3.0.md) · [Contribute](CONTRIBUTING.md)

[Quick start](#run-locally) · [Dashboard walkthrough](docs/GUIDE.md) ·
[Current review](docs/REVIEW.md) · [Documentation in the repository](docs/index.md)

**Read the Docs** · [English](https://flakydetector.readthedocs.io/en/latest/) ·
[Русский](https://flakydetector.readthedocs.io/en/latest/ru/)

[English Wiki](https://github.com/Artem7898/flakydetector/wiki) ·
[Русская Wiki](https://github.com/Artem7898/flakydetector/wiki/RU-Home) ·
[GitHub releases](https://github.com/Artem7898/flakydetector/releases)

A static risk points to code worth checking. Recorded attempts tell you what happened.
A proposed explanation still needs verification. A successful retry alone cannot
establish the cause, and `no_known_risk` does not guarantee stability.

## What is included

- Versioned static finding identities, source-free **SARIF 2.1.0**, trusted-baseline policy,
  job summaries and a reusable GitHub Action.
- An opt-in pytest phase recorder, append-only/idempotent events and replayable monitors.
- Exact-test quarantine with an owner, issue, approval, expiry, renewal and revocation audit.
- Separate Finding and Runtime evidence views; unavailable metrics stay unavailable.
- Scoped credentials, source-free API defaults, redacted expiring source views and explicit exports.
- Killable Linux analysis processes with CPU, address-space, wall-time and output limits.
- Selective mock/control-flow, HTTP client and resource-lifetime analysis; conservative impact hints.

## Optional workflows

- [CI history](docs/CI_HISTORY.md) collects successful and failing pytest jobs, tracks
  missing evidence, repeats changed tests within a budget and imports JUnit outcomes.
- [Retry cost and policy](docs/OPERATIONS.md) covers background aggregation, the
  dashboard ranking, reviewed automatic exceptions and the JS/TS SARIF adapter.
- [Delivery](docs/DELIVERY.md) explains how to preview Jira and Slack updates
  and verify signed build artifacts.
- [Evaluation](docs/EVALUATION.md) describes independent review, optional calibration,
  paired checks of reviewed fixes and retrieval from verified cases.

The recorder, PR repeats, automatic exceptions, outbound notifications and signing
are opt-in. The required suite always runs. No deployment model or independent
accuracy estimate ships with the project.

## Dashboard

[![Static risk review in the English dashboard](assets/dashboard.png)](docs/GUIDE.md)

Choose English or Russian and a light or dark theme in the header. By default the
dashboard follows browser preferences. The UI keeps API-provided evidence in its
original language. Results and the HTTP client load on demand.

[Follow the walkthrough](docs/GUIDE.md) to review a fixed delay, then import
[the example recording](docs/_static/receipt.jsonl) and compare the two attempts.
[Watch the dashboard guide on YouTube](https://youtu.be/lSdBZUM38Z0) · [Build both documentation languages](docs/readthedocs.md)

[Capabilities and unfinished boundaries](docs/CAPABILITY_MATRIX.md) ·
[Rule measurements](docs/RULE_METRICS.md) · [Security](SECURITY.md) ·
[SARIF and baseline](docs/SARIF_ACTION.md) · [Monitors](docs/MONITORS.md)

## Run locally

Use Linux, uv, **Python 3.12 or 3.13** and **Node.js 22.12 or later in the 22 line**. The release
checks cover these runtimes. Keep the supplied lockfiles.

```bash
uv sync --locked --extra api --extra dev --extra ml --extra github --extra docs
uv run --frozen flakydetector-serve --host 127.0.0.1 --port 8001 \
  --evidence-db "$HOME/.local/share/flakydetector/evidence-v4.db"
```

Start the dashboard in another terminal from the repository root.

```bash
cd dashboard_frontend
npm ci --ignore-scripts
npm run dev
```

Open `http://127.0.0.1:3000`. API reference is at `http://127.0.0.1:8001/api/docs`.
If 8001 is in use, set `--port 8012` above and use
`FLAKY_DEV_API_PORT=8012 npm run dev`. Keep port 3000 free for the UI.
Use the analysis panel for source and the **Observed behavior** panel for recorded events.
No model, cloud service or runtime history is needed for static scanning.
A minimal server installation is `uv sync --locked --extra api`.

### Select files for analysis

Choose **File / ZIP** in the analysis panel, then select one `.py` file or `.zip` archive.
The picker shows all files; the application checks the extension and size after selection
(Python: 1 MB; ZIP: 10 MB). You can also drop a file or ZIP onto the upload area.
Unsupported files show an error and are not submitted. To analyze a directory or several
files, create a ZIP containing the test files and relevant `conftest.py` files first.

The separate **Import execution history** field accepts recorder `.jsonl` events only;
it does not analyze Python source. Both inputs avoid native extension filters, which can
hide entries in desktop file choosers. Canceling selection preserves the previous source;
**Clear file and return to code** restores the pasted-code draft.

After replacing frontend files, restart Vite (or rebuild the Docker image) and reload the
browser with `Ctrl+Shift+R`. The header, `/health` and OpenAPI product version should be `0.3.0`.

Full source views are disabled even locally. Enable best-effort-redacted views explicitly with
`--source-mode redacted`, then request a view in the UI. They expire after 300 seconds by default.
Files already downloaded cannot be revoked or erased by that expiry.

## Combined container

```bash
export FLAKY_API_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose up --build
```

The container serves frontend and API at `http://127.0.0.1:8001`. Enter the token from your
local environment in the UI; do not commit or post it. Compose requires authentication,
publishes only on host loopback, drops capabilities and uses a read-only root filesystem.
The container's internal `0.0.0.0` listener is not a public host-port permission.
Use a TLS ingress and the shared profile before remote deployment.
**One workspace per shared instance** is enforced. Separate trust domains need separately
restricted deployments; the child process is not a filesystem/network sandbox.

## Static scan, SARIF and CI policy

```bash
uv run --frozen flakydetector . --isolated --format sarif \
  --output artifacts/flakydetector.sarif --fail-on high
```

Exit `0`: analysis completed and policy passed; `1`: risk policy violation;
`2`: operational failure, unsupported/incomplete analysis or invalid policy.
`--fail-on none` does not make incomplete analysis successful.
SARIF, HTML, Markdown and JUnit XML always omit source. JSON and text remain supported.
JUnit cases describe static policy checks. An incomplete analysis produces an error.

```bash
# Fetch the base and history first. For local changes omit --base-ref.
uv run --frozen flakydetector . --changed-only --base-ref origin/main \
  --format markdown --output artifacts/risks.md --fail-on high
uv run --frozen flakydetector . --format html --output artifacts/report.html --fail-on none
uv run --frozen flakydetector . --format junit --output artifacts/static.xml --fail-on none
```

Changed-only scans keep parent fixtures in scope. Shared or deleted inputs,
unknown changes and empty diffs trigger a full scan. Baselines require a full scan.
JSON records the requested and effective scan mode in `scan_scope`. A narrowed
report cannot satisfy a full static policy, even when every selected file parsed.
**Rebuild old baselines** with fingerprint 2 and rule set 3.3.0. Every saved
finding must carry its matching rule and fingerprint versions.
The [integration guide](docs/MIGRATION_0.3.0.md) covers trusted Python call rules,
[GitLab CI](.gitlab-ci.yml) and the [pre-commit hook](.pre-commit-hooks.yaml).

Baseline acceptance is explicit. Create it from a reviewed base checkout, outside the PR's
control, using its exact commit SHA. Reuse the same project root and scan scope.

```bash
uv run --frozen flakydetector . --write-baseline /tmp/flaky-baseline.json \
  --revision "$(git rev-parse HEAD)" --accepted-by ArtemAlimpiev --fail-on none
# In the head checkout, replace BASE_SHA with that exact reviewed base commit.
uv run --frozen flakydetector . --baseline /tmp/flaky-baseline.json \
  --baseline-revision BASE_SHA --new-only --format sarif \
  --output artifacts/flakydetector.sarif
```

The GitHub Action can compute a baseline from trusted base Git objects. Use the unprivileged
`pull_request` event and pin the consumer Action to a reviewed immutable commit.
See [the complete workflow example](docs/SARIF_ACTION.md).

## Record runtime evidence

Run the recorder only against tests you have explicitly authorized to execute.
The web analyzer never executes uploaded tests or pytest collection.

```bash
uv run --frozen pytest tests/unit --flaky-trail \
  --flaky-trail-db=/tmp/flaky-events.db \
  --flaky-trail-repo owner/project --flaky-trail-workspace local \
  --flaky-trail-env controlled-services-v1 \
  --flaky-trail-image runner-image-v1 --flaky-trail-seed-id fixed-seeds-v1
uv run --frozen flakydetector-evidence --db /tmp/flaky-events.db \
  --workspace local --repo owner/project report --output /tmp/flaky-runtime.json
```

These identifiers **describe** your controlled setup. They do not freeze the clock, set a seed,
reset a database or attest to external service stability. Missing/dirty/incompatible provenance
cannot produce high-confidence comparable-run conclusions.

Upload source-free event metadata to the configured server, or export it and use the UI:

```bash
uv run --frozen flakydetector-evidence --db /tmp/flaky-events.db \
  --workspace local --repo owner/project upload --url http://127.0.0.1:8001
# Alternative offline export:
uv run --frozen flakydetector-evidence --db /tmp/flaky-events.db \
  --workspace local --repo owner/project export --output /tmp/flaky-events.jsonl
```

Remote upload requires HTTPS, a scoped token in `FLAKY_API_TOKEN` and `--allow-remote`.
Tracebacks are removed from upload/export; event identifiers can themselves be sensitive.
Avoid secrets in parametrized test IDs. In the UI select workspace `local` and the exact repo
`owner/project`. Runtime evidence is real only after you ingest actual recorded events.

## Quarantine, history and analysis limits

[Quarantine guide](docs/QUARANTINE.md) describes exact selectors and TTL. All tests still run;
quarantine changes a gate decision, not the recorded outcome. Static waivers and baselines are
not runtime quarantine. Renewal preserves the original debt age.

Each new event is limited to 256 KiB of canonical JSON. Event pages and HTTP replay
allow up to 10,000 events and 4 MB of stored JSON. Follow `next_cursor` for paged
history. Use `report --run-id RUN_ID` for one run or export larger histories for
offline analysis. The daily rollup counts call outcomes including retries. It
uses UTC completion dates and returns an exclusive `next_cursor` for older pages.
Quarantine controls remain available on each page. The first-attempt rate
requires an observed attempt 1. Missing history after pruning cannot turn a
successful retry into a successful first attempt.

```bash
uv run --frozen flakydetector-evidence --db /tmp/flaky-events.db \
  --repo owner/project rollup --limit 90
```

Requesting a static severity threshold without supplying a trusted analysis to
`report --policy` now exits 2. See the [gate example](docs/MONITORS.md).
An oversized legacy row returns an error and remains available for offline database inspection.
Pruning is an explicit operation, not a silently installed scheduler:

```bash
uv run --frozen flakydetector-evidence --db /tmp/flaky-events.db \
  --workspace local --repo owner/project prune --retention-days 30
```

Pruning is scoped to the named workspace and repository. Legacy phases, backups,
lifecycle and quarantine audit records have separate retention policies.

## Architecture

```mermaid
flowchart LR
  A[CLI or upload] --> B[Bounded source reader]
  B --> C[Static AST and fixture analysis]
  C --> D[Versioned findings]
  P[Authorized pytest runs] --> T[Phase recorder]
  T --> E[(SQLite events)]
  E --> M[Monitors and UTC rollups]
  D --> U[Dashboard and policy]
  M --> U
  U --> H[Hypotheses for human review]
```

## Limitations

Static discovery approximates pytest defaults. Dynamic mocks, generated tests,
aliases and indirect fixture effects can be missed. Helpers may be inconclusive.
The [108 synthetic controls](docs/RULE_METRICS.md) are development regressions.
They cannot estimate production precision or recall. Retries can be correlated.
Context recording cannot establish independence or causation. The project ships
no calibrated probability model. [Training](docs/BENCHMARK.md) requires freshly
recorded provenance v4 to separate seeds, images and experiment conditions.
See [architecture](docs/architecture.txt), the [current review](docs/REVIEW.md) and
the [historical audit](docs/AUDIT.md).

## Verify the candidate

Use the same source ZIP for both Python jobs. CI builds English and Russian documentation, verifies local links, applies coverage gates, records lockfile changes and generates two
CycloneDX inventories. A local HTTPS proxy can use the
[optional build CA mount](docs/MIGRATION_0.3.0.md).

```bash
uv run --frozen ruff check .
uv run --frozen ruff format --check .
uv run --frozen pyright
uv run --frozen pytest -q --cov=flakydetector
uv run --frozen python scripts/validate_sarif.py
(cd dashboard_frontend && REQUIRE_RENDER_TESTS=1 npm test && npm run build)
python scripts/build_release.py --output artifacts/flakydetector-0.3.0.zip
python scripts/check_release.py artifacts/flakydetector-0.3.0.zip
python scripts/verify_release.py artifacts/flakydetector-0.3.0.zip \
  --output artifacts/verification --python 3.12
```

The GitHub gate also requires real pytest/xdist/rerunfailures combinations. Missing plugins may
skip local integration cases, but cannot silently pass the mandatory matrix. The SARIF schema
check downloads the official Errata 01 schema from a pinned OASIS Technical Committee revision
and verifies its SHA-256. For offline validation, pass `--schema` with a reviewed local copy.
A schema-valid file is not proof that GitHub accepted an upload; actual Code Scanning ingestion
is a separate acceptance test.

Verification belongs beside the exact archive. Historical reports, synthetic rule examples,
JSX transpilation and Node-only tests do not certify Docker, a browser, an installed wheel or
independent precision. No production ML model or calibrated probability was created in this release.

[Repository](https://github.com/Artem7898/flakydetector) · MIT License · Artem Alimpiev
