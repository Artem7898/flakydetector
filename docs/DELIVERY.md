# Verified builds and incident delivery

## Run the same strict checks as CI

Use Linux, Node 22.12 or newer in the 22 series, uv 0.12.18 and Python 3.12 or
3.13. The dev extra includes Playwright and JSON Schema typing information.
Pyright checks all of `src` and `scripts` in strict mode. Run the following in a
clean checkout for each Python version, changing `PYTHON_VERSION` accordingly.

```bash
PYTHON_VERSION=3.12
uv sync --locked --python "$PYTHON_VERSION" --extra api --extra dev --extra ml --extra github --extra docs
.venv/bin/pyright --pythonversion "$PYTHON_VERSION"
.venv/bin/python -m pytest -q tests/unit/test_provenance_workflow.py tests/integration/test_notifications.py
```

Chromium installation is a separate CI step. The browser smoke test with
`--runtime-demo` writes synthetic records to its local test database. Use a
fresh database for this check.

## Rehearse a signed delivery

The source ZIP, wheel and sdist are the three delivery formats. The Docker
image exercises installation and HTTP behavior locally. The smoke test
records the image ID and removes the temporary image. No registry image,
PyPI upload, Git tag or GitHub Release is created.

Both Python jobs validate the ZIP inventory, build the sdist and wheel with
`uv build`, install the wheel in an independent environment, and run the
container, documentation, SARIF, coverage and frontend checks. The verifier
records the hashes before wheel testing and checks the retained copies again.
The build retains the API and dashboard CycloneDX inventories next to the
packages. These inventories cover their respective dependencies. They do
not cover the base operating system. The signed set uses the Python 3.12 job.

1. In GitHub Actions choose **FlakyDetector CI**, select **Run workflow** on
   the trusted `main` branch of `Artem7898/flakydetector`, and enable `attest`.
   Review the commit before running. GitHub stores the provenance statement.
   Public repositories also use the public Sigstore transparency log.
2. Both package jobs and the runtime matrix must pass. Only the signing job
   gets OIDC and attestation write permissions. It downloads the checked
   bytes and signs six subjects with GitHub's build provenance action.
3. A fresh runner downloads `candidate-attestation`. It checks every subject
   and rehearses rejection of changed bytes, a different commit, and a missing
   bundle. A requested rehearsal fails the CI gate if verification fails or
   is skipped. Rerun the complete workflow when the attempt number changes.
4. Download `candidate-attestation` within 14 days. Retain the entire directory
   including `delivery.json` and `attestation.jsonl`. Check the CI gate and
   independently verify the downloaded set before accepting it.

Use an independently trusted copy of the verifier from the reviewed commit,
Python 3.12+ and a recent GitHub CLI supporting `gh attestation verify` with
`--source-digest`, `--source-ref` and `--deny-self-hosted-runners`. Set the
three environment variables to the expected full commit, numeric workflow run
ID and numeric attempt from the reviewed CI run. Do not derive these values
from the download.

```bash
python scripts/provenance.py verify ./downloaded \
  --sha "$EXPECTED_SHA" --run-id "$EXPECTED_RUN_ID" --attempt "$EXPECTED_ATTEMPT"
```

The verifier checks the exact GitHub repository, certificate identity of the
workflow on `refs/heads/main`, OIDC issuer, source commit, SLSA provenance
predicate and SHA-256 digest of each subject. The signed manifest binds the
build URL and both inventory filenames to their hashes. A missing or extra
file blocks acceptance. The local bundle can require network access for
Sigstore trust material. Ordinary push and pull request runs leave signing
disabled. Local checks of the manifest or the verifier's arguments alone
cannot establish the signer identity.

## Review a Jira or Slack notification

Incident delivery is optional and runs independently of test execution.
Keep the existing manual issue field for operator-managed quarantine. An
outage leaves work for review and cannot change a test outcome. Configure
one destination per file, owned by a trusted operator. Each route must match
the incident's workspace, GitHub repository and owner exactly.

A Slack route in `slack.json` can contain the following fields.

```json
{"workspace":"local","repo":"demo/tests","owner":"QA","service":"slack","channel":"C12345678"}
```

For Jira Cloud, put the project key, site and issue type ID in `jira.json`.

```json
{"workspace":"local","repo":"demo/tests","owner":"QA","service":"jira","site":"example.atlassian.net","project":"OPS","issue_type":"10001"}
```

Produce a new event file from an eligible recommendation. This command
requires a configured recommendation policy and recorded CI evidence.
It writes the file only for a positive recommendation and refuses to replace
an existing file. No quarantine entry or notification is created by this step.

```bash
flakydetector-evidence --db history.db --workspace local --repo demo/tests \
  recommend --policy policy.json --incident incident-v1.json --version 1
```

The strict incident schema accepts `workspace`, `repo`, `owner`, a 64-character
lowercase hexadecimal `incident_id`, a positive integer `version`, `state`,
`observations`, `failures` and an optional positive numeric GitHub `run_id`.
Use the same ID with increasing versions for `recommended`, `active`,
`resolved` or `reopened` events. Only the state, opaque incident marker and
version, first-attempt failure counts and a generated GitHub link go into the
message. Free-form content, source code and tracebacks are excluded.

```bash
uv sync --locked --extra notifications
worker=flakydetector.governance.notifications
.venv/bin/python -m "$worker" preview --route slack.json --incident incident-v1.json
```

Review the destination and message. Set `CONFIRM` to the exact `confirm` digest
from this preview. Use a persistent, backed-up SQLite outbox shared by all
delivery attempts for the same integration. Keep the event and route files
for reconciliation. The following operations stay local.

```bash
.venv/bin/python -m "$worker" enqueue --db outbox.db --route slack.json \
  --incident incident-v1.json --confirm "$CONFIRM"
.venv/bin/python -m "$worker" history --db outbox.db --route slack.json
```

Enqueue commits the incident version and queue row in one transaction. A
conflicting or older version is rejected. To add Jira, preview and enqueue
the same event using its Jira route and the corresponding digest. Changing
the destination of an existing incident requires manual review.

### Explicit network operation

Only run `deliver` after authorizing the exact external write. Install the
`notifications` extra and configure the provider credentials through the
worker environment. Do not put them in routes, event files or arguments.

- Jira Cloud uses `JIRA_EMAIL` and `JIRA_API_TOKEN`. Grant create, edit,
  browse and search access for the project. The adapter creates one labeled
  issue and updates its summary and description. An incident marked resolved
  updates the summary. Jira workflow transitions remain under project control.
- Slack uses `SLACK_BOT_TOKEN` with posting access to the selected channel.
  Grant history and thread-read access for reconciliation. Supply a separate
  `SLACK_READ_TOKEN` when channel replies require a user token. Later versions
  are replies under the first message.

```bash
.venv/bin/python -m "$worker" deliver --db outbox.db --route slack.json \
  --incident incident-v1.json --confirm "$CONFIRM"
```

A delivered version is a no-op on repeat. A definite rejection allows a
fresh explicit request. A timeout, server error, malformed acknowledgement
or interrupted send leaves the row `uncertain`. Invoking `deliver` again
performs a read-only lookup by the exact version marker. An unresolved
earlier version blocks later delivery to that service. A missing entry in a
bounded Slack history response never triggers an automatic resend.

If the remote record is still missing, wait at least five minutes, stop
other workers and manually check the complete provider history. Only after
confirming absence, use `confirm-absent` with the same arguments as `deliver`.
It performs another lookup and releases a confirmed missing row for explicit
review. It never posts. Check `history` before any new write. Treat a failed
lookup or ambiguous match as unresolved. External delivery cannot guarantee
exactly-once service behavior across crashes or loss of the outbox.

To pause delivery, stop invoking the worker and remove its credentials.
There is no automatic backlog drain. Superseded entries and queued entries
at least 24 hours old cannot be sent. Review the latest state and create a
new version when necessary. The CLI returns 0 for successful operations,
1 for pending or refused delivery, and 2 for invalid input or configuration.
