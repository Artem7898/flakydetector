# Upgrade to 0.3.0

This is a candidate for review. Work from a reviewed commit and back up existing
evidence databases. Update both application and dashboard together, run
`uv sync --locked --extra api --extra dev`, install the UI with
`npm ci --ignore-scripts` in `dashboard_frontend` and rebuild it. For containers,
rebuild the combined image. Python 3.12/3.13 and Node 22.12+ on the 22 line are
the tested targets. React 19 and Vite 8 replace React 18 and Vite 7.

## Replace old baselines

Fingerprint **2** uses a stable structural representation across supported Python
versions. The rule set is **3.3.0**. A baseline requires explicit
`ruleset_version` and `fingerprint_version`. Each stored finding must match
the current fingerprint and the version of its built-in or custom rule.
A missing or mismatched version fails comparison with exit 2 even if the
finding disappeared. Rebuild from the reviewed base tree with the new analyzer and inspect
findings before accepting. Editing version fields loses the identity guarantee.

```bash
# Use a trusted 0.3.0 installation in both checkouts.
flakydetector . --write-baseline /tmp/reviewed.json \
  --revision "$(git rev-parse HEAD)" --accepted-by reviewer --fail-on none
# In the head checkout use the same scope and trusted base SHA.
flakydetector . --baseline /tmp/reviewed.json --baseline-revision "$BASE_SHA" \
  --new-only --format sarif --output /tmp/result.sarif
```

SARIF stays at 2.1.0. A consumer may see one-time identity changes with the
`flakydetector/v2` fingerprint. The GitHub Action retains a complete baseline scan.

## Worktree scans and reports

```bash
flakydetector . --changed-only --base-ref origin/main --isolated \
  --format markdown --output /tmp/risks.md --fail-on high
flakydetector . --format html --output /tmp/risks.html --fail-on none
flakydetector . --format junit --output /tmp/static.xml --fail-on high
```

Run from the Git root and fetch the base and its history first. With no
`--base-ref`, changes are measured from HEAD. The diff includes staged, unstaged
and untracked, non-ignored files. For test-file-only changes the scan keeps
ancestor `conftest.py` files within the selected scope. Common fixtures, config,
other files, deletions and an empty diff trigger a full scan of that scope.
Missing history fails with exit 2. Directory discovery limits still apply to the
whole input. Baseline reads and writes are rejected with this flag.

JSON `scan_scope` includes `requested_mode`, `effective_mode` and `files_available`.
For Git comparisons `base_commit` identifies the resolved ref and `merge_base`
identifies the commit used for the diff. A fallback preserves the request
`changed_only` and sets the effective mode to `full`. Counts exclude context
files such as `conftest.py`. A successful subset can still have `status=ok`.
SARIF reports `scopeComplete=false` for that subset. For full policy checks
regenerate older JSON reports and use a full scan at the intended project root.
Coverage uses the original input to that scan, so a subdirectory cannot establish
coverage outside its own tree.

HTML, Markdown, JUnit XML and SARIF exclude source. JUnit cases are policy
checks. Incomplete analysis supplies an error, a threshold violation a failure.
No test is executed. Paths and test IDs may themselves be sensitive.

The repository's GitLab merge-request job uses the recorded base SHA and
uploads JUnit. It and the local pre-commit configuration use `--fail-on none`
to accommodate intentionally risky fixtures. For a consuming project using
a trusted installation, a pre-commit configuration can use the following hook.
Replace the placeholder with a reviewed commit containing the hook manifest.

```yaml
repos:
  - repo: https://github.com/Artem7898/flakydetector
    rev: REPLACE_WITH_REVIEWED_COMMIT_SHA
    hooks:
      - id: flakydetector
        args: [--fail-on, high]
```

## Add a local rule

Use a trusted application process with a pure predicate. The API accepts no
plugin paths, source callbacks or dynamic imports. Only syntactic calls inside
discovered test bodies are visited. Nested functions, lambdas and classes are
excluded. Name matching alone cannot resolve aliases, branches or execution.

```python
import ast
from flakydetector.application import AnalyzeService
from flakydetector.reporting.sarif import to_sarif
from flakydetector.rules import CallRule

rule = CallRule(
    id="CUSTOM-QUEUE",
    title="Shared queue cleared",
    version="1.0.0",
    matches=lambda call: isinstance(call.func, ast.Name) and call.func.id == "drain",
)
service = AnalyzeService(custom_rules=[rule])
analysis = service.analyze({"test_jobs.py": "def test_job(): drain()"})
assert analysis.findings[0].rule_id == "CUSTOM-QUEUE"
report = to_sarif(analysis)
```

Keep rule titles and limitations constant and source-free. Change the version
when matching or severity changes. A match describes the syntax only. In-process
analysis retains private source snapshots. Use the SARIF renderer for sharing.
Custom rules cannot be combined with ML inference.

## Runtime and API

- Event schema 1, provenance 4 and legacy ledger 3 remain separate. No historic
  event is backfilled. Pruning now applies to the selected workspace and repository
  only. Specify each repository intentionally after checking backups.
- Page large histories via `/api/v1/events`, filter one run before replay with
  `run_id` or use `/api/v1/rollup`. Daily calls include retries. Keep these
  counts separate from the first-attempt metric. See [monitors](MONITORS.md).
- An explicit static threshold with missing analysis is inconclusive (exit 2).
  Pass a trusted complete JSON report with `report --policy policy.json --analysis static.json`.
  For runtime-only gates omit the static threshold, coverage target and report.
- Analysis and feature schemas remain 3.0.0. Clients should allow additional
  counters, custom rule versions and the documented [error variants](api_reference.md).
  Affected-test totals use the final verdict. A model and a static rule can both
  affect the same candidate. A model signal alone creates no static SARIF finding.
- Record new attempts with the updated recorder. The SQLite schema stays at 3
  and the comparison key for training advances to provenance 4. Older trails
  export as inconclusive. Reviewing or re-exporting old samples cannot recover
  omitted seed, image or experimental conditions. Review the new snapshots
  as described in [the protocol](BENCHMARK.md).
  Changes to discovery and rule semantics can change feature distributions even
  at the same dimension. Re-evaluate any existing model before using it.

## Browser and container verification

Build the dashboard and serve it alongside a local API using a fresh, disposable
evidence DB. In a tooling environment with Playwright 1.62.0 and Chromium, run
`python scripts/browser_smoke.py --url http://127.0.0.1:8001 --runtime-demo --output artifacts/browser`.
The runtime demo writes synthetic events and creates and revokes a quarantine
entry in a disposable workspace. It needs `events:read`, `events:write` and
`quarantine:write`. Keep it away from real workspaces.

If an HTTPS proxy uses a private CA, supply a trusted PEM bundle as an ephemeral
BuildKit mount with `docker build --secret id=ca,src=/path/to/bundle.pem .`.
Set `FLAKY_BUILD_CA_FILE` to the same file for `scripts/verify_release.py`.
Without the option the build uses standard certificate stores.
