# Functional review after PRs 18 and 19

The reviewed source is [main at 44a61a2](https://github.com/Artem7898/flakydetector/commit/44a61a2f9f6ed758ca08f982f7558754f317e121).
Both [PR 18](https://github.com/Artem7898/flakydetector/pull/18) and [PR 19](https://github.com/Artem7898/flakydetector/pull/19) were merged.
[The main CI run](https://github.com/Artem7898/flakydetector/actions/runs/51129754745) succeeded.
This review covers application behavior, documentation and delivery boundaries.
The [earlier audit](AUDIT.md) describes a different revision.

## What works today

| Area | Available now | Remaining evidence or limitation |
| --- | --- | --- |
| Builds | Strict Pyright covers `src` and `scripts`. CI checks the ZIP, installed wheel, Docker, UI and two dependency inventories. | Signed delivery needs an explicit trusted main run and verification of the downloaded artifacts. |
| Static analysis | 24 Python rule IDs, rule set 3.2.0, fingerprints v2, scoped baseline comparisons and SARIF 2.1.0. | The 108 rule controls are synthetic. A schema check alone cannot confirm Code Scanning ingestion. |
| History | Opt-in GitHub job inventory, successful and failed pytest imports, resume checkpoints and separate early repeats. | The main recording job was skipped by configuration. Live collection and backfill need a pilot in the target CI. |
| Scale | Incremental aggregation, runner time spent on retries, bilingual ranking and retention. | Full HTTP replay is bounded by 10,000 events and 4 MB. One workspace per deployment. No multi-tenant service. |
| Decisions | Reviewed manual exceptions, limited automatic policy for recovered assertions and a Jira Cloud / Slack outbox. | External delivery was simulated. Check test endpoints, acknowledgements and revocation before enabling operational policies. |
| Evaluation | Three real first-party files, blind ballots, disagreement resolution, per-project splits and an approval path for calibrated scores. | No independent labels or approved production model. The dashboard exposes raw model scores. |
| Repairs and retrieval | Reviewed proposals, paired pytest trials and a scoped index of verified cases. | External provider calls and automatic merging are outside the review. HTTP similarity search remains disabled. |
| Languages | Four JavaScript/TypeScript checks in a separate Node command and a JUnit final-result adapter. | The web analyzer accepts Python. JUnit does not reconstruct attempts. Live GitLab execution is unconfirmed. |

## Resolution of the five findings

The table records the original reproduction steps on the audited revision.
The subsequent changes address all five in the current tree.
[Evaluation](EVALUATION.md) describes the complete CI export, assertion inputs
and timed evidence required to revoke a case. [Rule coverage](RULES.md) covers
loop expressions and JS callbacks. Regenerate baselines with rule set 3.3.0.

Run the focused regression checks from the repository root with the locked dependencies installed.

```bash
python -m pytest -q tests/integration/test_evaluation_history.py tests/unit/test_evaluation.py tests/unit/test_repairs.py tests/unit/test_loop_headers.py
node --test dashboard_frontend/src/js-risk.test.js
```

## Original findings

Priority reflects risk to a decision made from this evidence. The reviewed revision predates the fixes.

| Priority | Reproduction and observed behavior | Change and acceptance criterion |
| --- | --- | --- |
| 1 · Study eligibility | Record five jobs with two tests each. Remove the setup phase of the neighboring test in one job. History status drops to 4/5 complete. With a fresh export `observe --registry` still uses all five jobs and labels the target `observed_flaky`. | In `intelligence/evaluation.py`, compare retained counts and the exported population with a consistent registry snapshot before labeling. Reject inconsistent input and keep the valid five-job control. |
| 1 · Repair recurrence | In `intelligence/repairs.py`, one base trial gives `insufficient_evidence`. A later failed patched trial with matching identifiers changes this to `reopened` even without a previously verified matrix. A local index rebuild can remove that plan. | Require the original verified receipt and a comparable later trial. Incomplete or rejected baselines must leave curated cards unchanged. |
| 1 · Patch review | `result = read_value()` can become `result = 1` while `assert result == 1` stays intact. The structural filter allows the change for review. | Keep human approval. Check assignments feeding assertions, add an adverse input and require the proposed test to catch it. The unchanged assertion alone cannot certify the test. |
| 2 · Python loops | Under `c = httpx.Client()` the analyzer reports `FD-NET-002` for `c.get('/')` and for an `if` guard. It misses the same call inside `while c.get('/').is_success` or `for n in c.get('/').json()`. | Visit the condition and iterable in `analyzer/semantics.py`. Test ordinary, mocked, unreachable and asynchronous loops without duplicate findings. |
| 2 · JS callbacks | `test('x', () => fetch('/'))` triggers `FD-JS-NET-001`. Adding a third argument `5000` removes it. An uncalled nested function can produce the inverse error. | In `dashboard_frontend/src/js-risk.js` identify the callback by test API signature and distinguish nested declarations from executed code. Add positive and negative controls. |

The first issue affects study labels. The automatic quarantine policy has its own coverage check.
Reopening here refers to the local repair record. No external ticket was modified.

## Acceptance sequence

1. Keep the regression checks for labels and repair decisions in CI. Keep automatic exceptions and model activation opt-in.
2. Extend detector coverage and measure false positives alongside misses. Freeze a multi-project study and collect two independent ballots per case. Use a third reviewer for disagreements.
3. Test live history capture, GitLab, Code Scanning, Jira and Slack in designated test projects. Verify both hosted documentation paths and the signed build independently.
4. Complete a keyboard and screen-reader review with users. The 13 automated Chromium scenarios cover workflows, language switching, reflow and keyboard interaction. They do not establish WCAG conformance.

See [evaluation](EVALUATION.md), [delivery](DELIVERY.md), [operations](OPERATIONS.md) and the [capability matrix](CAPABILITY_MATRIX.md) for procedures and rollback.
