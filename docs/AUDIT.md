# FlakyDetector 0.2.3 audit

22 December 2026 · Phases 0–1 · [Revision reviewed, 83d8216](https://github.com/Artem7898/flakydetector/tree/83d8216dc8f55d4f3f84b3d7d38ffeac0db70578)

> **Historical report.** Findings, estimates and recommendations refer to the specified 0.2.3 revision. Behavior may have changed in later releases.

## Decision summary

**Postpone the 0.3.0 release.** The priorities are to preserve data during cleanup, make CI results unambiguous and stabilize recording when pytest workers start in parallel. Until RT-1 is fixed, avoid `prune` on a database shared by multiple repositories. Until RT-3 is fixed, check the static policy in a separate `flakydetector` run. For saved baselines, use the same Python minor version on both sides.

The functional review confirmed **5 High** findings. No Critical findings were established. This review draws no conclusion about the absence of vulnerabilities. The ten priorities below are ranked by risk of data loss, misleading results and blocked builds. Effort estimates are in days for one engineer including regression tests. Package paths without a prefix are relative to `src/flakydetector/`. All line numbers refer to the revision reviewed.

| ID | Area | Severity | Location | Reproduced behavior | Next step | Days |
|---|---|---|---|---|---|---:|
| RT-1 | Storage | High | `runtime/store.py:157–170` | Cleaning one repository deleted 6 events instead of 3 | Scope deletion to the workspace/repository pair | 1 |
| RT-3 | Policy | High | `governance/policy.py:52–67` | An explicit static threshold passed without analysis | Require a report or exit with code 2 | 1–2 |
| D1 | HTTP | High | `analyzer/semantics.py:360–435` | A stale mock hid a new ordinary client, returning 0 instead of 1 | Clear state on rebinding | 2–3 |
| RT-2 | pytest | High | `pytest_flaky_trail/storage.py:31–35` | xdist encountered a locked SQLite database before tests started | Initialize WAL before starting workers | 1–2 |
| A1 | Baseline | High | `reporting/findings.py:55–60,98–109` | An unchanged call appeared new after changing Python versions, returning 1 instead of 0 | Stabilize and version the serialization | 2–3 |
| RT-4 | CLI | Medium | `runtime/cli.py:154–158` | 5,400 old events blocked a new successful run | Select the current session before applying the limit | 1–2 |
| RT-5 | Transfer | Medium | `runtime/cli.py:70–79,139–153` | The tool could not import its own 5,403-line export in full | Align batch sizes | 1–2 |
| API-1 | Contract | Medium | `dashboard/main.py:255–271` | 422 response shapes differed from OpenAPI | Describe every variant and test the contract | 2–3 |
| UI-01 | History | Medium | `dashboard_frontend/src/Observed.jsx:39–51` | After six events were imported successfully, the UI showed zero attempts | Select the repository from the file and show the result | 0.5–1 |
| QA-1 | CI | Medium | `scripts/verify_release.py:75–79` | CI skipped coverage measurement. The two rule modules reached 82.89%. | Define two thresholds and cover boundary cases | 1–2 |

**What already works.** Frontend, documentation and wheel builds were verified from the source archive. A `time.sleep` example ran through Vite and the API from a fresh extraction. All four local pytest/Python combinations passed a dedicated run. RT-2 and QA-2 document two intermittent results in individual runs. The 92 synthetic static-rule examples produced 11 missed and 11 extra signals. These counts cannot estimate failure rates in real projects.

**Scope.** The review covered local commands, isolated archive extractions, temporary databases, Chromium and Docker. Remote GitHub Actions, SARIF ingestion in Code Scanning, Read the Docs publication, a production model and deployment remain unverified. The protection review inventoried documented controls. It excluded searches for vulnerabilities or secrets in source or history, `pip-audit`, `npm audit` and attempts to bypass controls. Static risk, observed outcomes and hypotheses about causes remain distinct as described in `README.md:10–12`. `no_known_risk` gives no guarantee of stability.

## Baseline

The separate branch `audit/modernization-2026-12-22` was created with a clean `git status`. Both `git rev-parse HEAD` and `git ls-remote origin refs/heads/main` returned `83d8216dc8f55d4f3f84b3d7d38ffeac0db70578`. The environment was Linux x86_64, Python 3.12.14, uv 0.12.18, Node 22.24.0, npm 10.9.4, Ruff 0.15.15 and Pyright 1.1.410. The main run used warm caches. Bash `time` measurements include process startup. Some checks ran in parallel. The separate measurement archive contains output, exit codes and timings in `*.log`, `*.exit` and `*.time` files. The following results refer to the tree before this report was added.

| Command | Exit code | Time, s | Observation | Log |
|---|---:|---:|---|---|
| `uv sync --locked --extra api --extra dev --extra ml --extra github --extra docs` | 0 | 0.020 | 152 packages resolved, 98 checked | `sync` |
| `ruff check .` | 0 | 0.012 | No issues | `ruff` |
| `ruff format --check .` | 0 | 0.007 | 121 files | `fmt` |
| `pyright` | 0 | 6.639 | 0 errors, 0 warnings | `pyright` |
| `pytest -q --cov=flakydetector` | 0 | 78.133 | 421 passed, 3 skipped, 1 warning, 84.42% | `cov` |
| `python scripts/validate_sarif.py` | 0 | 0.744 | 3 cases, OASIS schema SHA-256 matched | `sarif` |
| `cd dashboard_frontend && npm ci --ignore-scripts` | 0 | 1.790 | 94 packages installed | `npmci` |
| `npm test` in the same directory | 0 | 0.764 | 71 passed, 0 skipped | `npmtest` |
| `npm run build` in the same directory | 0 | 1.938 | 95 modules | `npmbuild` |

In `cov.log`, pytest reported a deprecated combination of Starlette TestClient and httpx. Coverage also issued `module-not-measured` for the previously imported flakydetector package. The skipped cases were `tests/integration/test_audit_provenance.py:134` and two cases at `tests/integration/test_product_runtime.py:20` without pytest-rerunfailures. The separate matrix below covers them. Its test count overlaps with the 421 and should be reported separately.

### Clean run and additional checks

- `README.md:33–55` and `README.RUS.md:10–20`. Running `bash quickstart.sh flakydetector.zip` on a fresh extraction with empty uv/npm caches and no .venv or node_modules took 8.271 s. `quickstart.log` records .venv creation, installation and HTTP 200 for health, analysis and events. Results included version 0.2.3, FD-TIME-001, source disabled and an empty SQLite page. This was the same cloud OS with tools preinstalled. System port 8001 was occupied, so the run used port 8012 and an in-memory Vite proxy on 3000. A separate standard `npm run dev` served HTML on 3012. The original arrangement on 8001 and a full OS installation from scratch remain unverified.
- Four separate environments reproduced the dependencies and command in `.github/workflows/flaky_detection.yml:77–109` with `REQUIRE_RUNTIME_PLUGINS=1`, xdist 3.8.0, rerunfailures 16.7 and asyncio 1.3.0. Each had 26 passed with no skips. Python 3.12.14 with pytest 9.0.3/9.1.0 took 35.45/21.26 s respectively. Python 3.13.5 took 16.31/18.70 s (`matrix-*.log`).
- A separate `pytest -q --cov=flakydetector` run on Python 3.13.5 using the same ZIP initially had 420 passed, 1 failed and 3 skipped in 89.08 s. A repeat had 421 passed and 3 skipped in 55.84 s. Both recorded 84.42% (`cov313.log`, `cov313-repeat.log`). See QA-2 below.
- Reproduce the source snapshot with `python scripts/build_release.py --output flakydetector.zip` at the reviewed revision. Two runs and `cmp` gave identical archives with 204 entries and SHA-256 `7a9db11bdaf93737ff80c2131fd7c1b136f59078e8208ca3edd07977a519fbf0`. `python scripts/check_release.py flakydetector.zip` passed. See `package.log`, `package2.log` and `release.log`. This local check used one machine.

## Architecture, identity and quality

`pyproject.toml:43–49` lists the main entry points. The CLI chooses between calling the service directly and using a separate process (`cli.py:98–120`). HTTP delegates work to a process (`dashboard/main.py:118–126`). The service sorts files, collects ancestor fixtures, associates signals with tests and builds findings (`application.py:78–119,275–325`). Syntax errors become diagnostics (`analyzer/ast_analyzer.py:646–661`). Incomplete analysis causes the policy to return 2 even when the threshold is disabled (`reporting/baseline.py:78–94`). HTTP maps a busy worker, a timeout and a worker error to 503, 504 and 422 respectively.

A static traversal of `ast.ImportFrom` in `graph.py` found 68 modules, 141 directed pairs, 30 importers of `models.domain` and one cycle. AST comparisons of function bodies whose first and last line numbers differed by at least four found no exact duplicates. This check misses dynamic imports, renamings and logical duplication. `rg 'utils.logger|get_logger' src tests scripts` points to the definition of a thin wrapper in `utils/logger.py:5–6`. External consumers are unknown.

| ID | Area | Severity | Evidence and impact | Fix and effort |
|---|---|---|---|---|
| A1 | Identity | High | `reporting/catalog.py:7–8`, `reporting/findings.py:55–60,98–109`, `reporting/baseline.py:40–68`. Matching versions of rules 3.0.0 and fingerprint 1 allow different AST representations to be compared. On an unchanged file, Python 3.13 declares the old finding resolved and creates a new one. This changes the CLI decision. | Serialize explicit fields and empty lists consistently across minor versions. Add a fingerprint migration and cross-version reference cases for SARIF and baselines. 2–3 days. |
| A2 | Coupling | Low | `dashboard/main.py:111–137,273` and `dashboard/routes.py:29,47,92,125`. The factory imports the router and the handlers import context from the factory. Local imports enable loading but couple the tests for these modules. | Extract request dependencies into a separate module and preserve the TestClient contract. 0.5 days. |
| A3 | File selection | Medium | `analyzer/ast_analyzer.py:686–697` and `input.py:30–39,51–71`. For a directory containing `test_x.py`, `y_test.py` and `conftest.py`, a direct `analyze_directory` call returns only the first file. The CLI loader returns all three (`difference.log`). The visible fixtures and candidates differ. | Use a shared default selection function and document explicit globs separately. Up to 1 day. |
| A4 | ML and UI | Medium | `application.py:164–179,309–314`, `dashboard_frontend/src/Results.jsx:47,62,96–97`. A classifier stub returned True and 0.9 for `def test_ok(): assert True`. The sole test received `risk_detected`, yet Affected candidates showed 0 (`difference.py`). The filter and the counter use different definitions. | Label static and model counts separately and share the predicate with the corresponding filter. 1 day. |
| QA-1 | Coverage | Medium | `pyproject.toml:84–91` sets an overall threshold of 80%. `scripts/verify_release.py:75–79` runs pytest without coverage. Local core coverage of 82.89% falls short of the target. | Enforce overall and separate weighted thresholds, keep JSON and test the two surviving mutations. 1–2 days. |
| QA-2 | Intermittent test | Medium | `tests/integration/test_product_api_and_workers.py:227–243` expects status Z immediately. In `cov313.log`, line 242 got R. `workers/supervisor.py:117–129` waits for the leader to exit while the test reads the descendant's status. Under parallel load this can break the build. | Confirm that both PIDs appear. Wait for disappearance or Z within a short monotonic deadline, checking process identity. Keep the test failing for a live descendant. 0.5–1 day. |
| QA-3 | Type checking scope | Low | `pyproject.toml:61–76`. Pyright already uses strict mode for src, targets 3.12 and disables stub checking. Delivery scripts and tests fall outside include. | Start expanding type checks with CI adapters. Add a run targeting 3.13. Consider deprecating the logger wrapper after checking for consumers. 1–2 days. |

### Reproduce A1

Save the following as `test_x.py` with no extra leading lines and four spaces before the call. Use two installations of this revision with `PY312` and `PY313` pointing to the corresponding interpreters. Run the commands in a separate directory.

```python
import time
def test_x():
    time.sleep(1)
```

```bash
"$PY312" -m flakydetector.cli test_x.py --revision 83d8216 --accepted-by audit --write-baseline base.json --fail-on none
"$PY312" -m flakydetector.cli test_x.py --baseline base.json --baseline-revision 83d8216 --new-only --fail-on medium
"$PY313" -m flakydetector.cli test_x.py --baseline base.json --baseline-revision 83d8216 --new-only --fail-on medium
```

The exit codes were 0, 0 and 1 (`baseline`, `same`, `other`). `ast.dump` in 3.12 includes `keywords=[]`. In 3.13 it omits that field for this call. The fingerprints start with `6e6f5099e434` and `1d7c18eb6d80`. The comparison in `ids.log` yielded `['new'] ['resolved']`. Within each version, moving the line and using `import time as t` preserved the ID. A combined Hypothesis 6.177.3 check with 100 deterministic examples on 3.12 passed (`properties.py`, `prop.log`). The bundled Action pins 3.12 on both sides. The defect affects saved baselines transferred between interpreters.

### Coverage and sensitivity to changes

Coverage equals the sum of covered lines and branch exits divided by all executable lines and branch exits in the group (`coverage.json`). The core consists of the two files that generate and refine rules. The broader scope is listed separately to make the effect of that choice visible.

| Scope | Covered / total | Coverage |
|---|---:|---:|
| Entire package | 4,616 / 5,468 | 84.42% |
| Entire analyzer directory | 904 / 1,060 | 85.28% |
| ast_analyzer.py + semantics.py | 620 / 748 | 82.89% |
| ast_analyzer.py | 321 / 416 | 77.16% |
| semantics.py | 299 / 332 | 90.06% |

`cov.log` also reports application at 98%, dashboard/main at 95%, routes at 96%, runtime/store at 90%, plugin at 95%, storage at 93% and input at 79%. It recorded 0% for runtime/cli, serve, workers/child, ci_integration/github_actions and utils/logger. Server runs outside coverage and isolated processes limit what those zeros mean. They cannot establish whether these modules work or execute. The output for every module is attached.

In `mutation.py`, six individual substitutions ran entirely in memory in separate interpreters. The control recorded 142 passed across `test_ast_analyzer.py`, `test_product_core.py` and `test_regressions.py`. Four mutations were detected. Removing time.sleep, ignoring mocks, inverting the zero-duration async sleep check and ignoring the open context caused 7, 7, 3 and 3 failures respectively. Replacing `>` with `>=` for complexity (`analyzer/ast_analyzer.py:251`) and removing time.time from the time rule (`:460–470`) left all 142 tests green. The results cover only these three test files. For QA-2, the failure was followed by five successful targeted repeats (`timeout1.log` … `timeout5.log`) and one successful full run. A scheduler-level cause remains unconfirmed.

## Static rule and ML review

### Results on synthetic examples

All 23 IDs from `src/flakydetector/reporting/catalog.py:21–55` were checked through `AnalyzeService`, one file per call. Each ID had two positive examples followed by two negative examples. The criterion was the presence of that exact ID in `findings`, subject to the confidence threshold at `reporting/findings.py:73–76`. The snippets were never executed. Labels follow the risk described by each rule's title, including forms beyond the implementation's documented coverage (`docs/RULES.md:8–18`). For example, yielding control with a zero delay does not count as waiting on a timer, SELECT is a read, and checking list length is independent of order.

The measurement archive includes `corpus.py:35–169` with the original labels and `corpus-results.txt`. To repeat the check, set `AUDIT_DIR` to the extracted files' directory and run `.venv/bin/python "$AUDIT_DIR/corpus.py"` from the project root. The script verifies catalog completeness and the status of every analysis. In the rightmost column, a plus denotes a detection. The expected sequence for every group is `++--`.

| ID | TP/FP/FN/TN | Precision | Recall | Actual |
|---|---|---:|---:|---|
| FD-NET-001 | 2/0/0/2 | 1.00 | 1.00 | `++--` |
| FD-NET-002 | 1/1/1/1 | 0.50 | 0.50 | `+--+` |
| FD-TIME-001 | 2/1/0/1 | 0.67 | 1.00 | `++-+` |
| FD-TIME-002 | 2/0/0/2 | 1.00 | 1.00 | `++--` |
| FD-ASYNC-001 | 2/1/0/1 | 0.67 | 1.00 | `++-+` |
| FD-ASYNC-002 | 2/0/0/2 | 1.00 | 1.00 | `++--` |
| FD-ASYNC-003 | 1/0/1/2 | 1.00 | 0.50 | `+---` |
| FD-STATE-001 | 2/0/0/2 | 1.00 | 1.00 | `++--` |
| FD-FIXTURE-001 | 1/0/1/2 | 1.00 | 0.50 | `+---` |
| FD-DB-001 | 1/1/1/1 | 0.50 | 0.50 | `+--+` |
| FD-CACHE-001 | 1/0/1/2 | 1.00 | 0.50 | `+---` |
| FD-FS-001 | 1/0/1/2 | 1.00 | 0.50 | `+---` |
| FD-FS-002 | 1/0/1/2 | 1.00 | 0.50 | `+---` |
| FD-ENV-001 | 2/0/0/2 | 1.00 | 1.00 | `++--` |
| FD-ENV-002 | 1/0/1/2 | 1.00 | 0.50 | `+---` |
| FD-ENV-003 | 2/1/0/1 | 0.67 | 1.00 | `++-+` |
| FD-ORDER-001 | 1/1/1/1 | 0.50 | 0.50 | `+--+` |
| FD-ORDER-002 | 1/1/1/1 | 0.50 | 0.50 | `+--+` |
| FD-RANDOM-001 | 1/1/1/1 | 0.50 | 0.50 | `+--+` |
| FD-PRECISION-001 | 2/1/0/1 | 0.67 | 1.00 | `++-+` |
| FD-MAINT-001 | 2/0/0/2 | 1.00 | 1.00 | `++--` |
| FD-CONCURRENCY-001 | 2/0/0/2 | 1.00 | 1.00 | `++--` |
| FD-POLL-001 | 2/2/0/0 | 0.50 | 1.00 | `++++` |

All 92/92 analyses returned `ok`. Totals were 35 TP, 11 FP, 11 FN and 35 TN. Micro-precision and micro-recall were both 35/46 ≈ 0.761. The examples deliberately probe rule boundaries with an artificial class balance. With two positives, recall changes in steps of 0.5. The result cannot be generalized to other projects or used to estimate the probability of flakiness. For comparison, the standard command `python scripts/evaluate_corpus.py --input tests/corpus/product_controls.jsonl --synthetic-regression --output control.json` produced 6/6 complete analyses and precision/recall of 1.0/1.0 (`control.json`, only three pairs).

### Rule findings

Paths in the table are relative to `src/flakydetector/`. Numbers following rule IDs in the descriptions identify positions within each group of four examples.

| ID | Severity | Location | Observation and impact | Proposal and effort |
|---|---|---|---|---|
| D1 | High | `analyzer/semantics.py:360–385,394–435`, `cli.py:28,187–191` | A new `with httpx.Client() as c` inherits the controlled-transport flag from the previous `with`. A named MockTransport in a `with` block goes unrecognized. This changes CI outcomes at the default high threshold. NET-002 case 2 also loses the type through `d=c`. | Share state updates for assignments and `as`, clear stale flags and propagate proven aliases. Test CLI exit codes. 2–3 days. |
| D2 | Medium | `analyzer/semantics.py:217–218,394–406,450–466` | RANDOM cases 2 and 4. `random.seed(5)` masks NumPy risk. A false association survives `v=random.random(); v=0`. | Maintain per-generator state and track each value's origin until the next write. 1–2 days. |
| D3 | Medium | `analyzer/semantics.py:115–128,437–447` | ENV-002 case 2. Restoring X in finally hides a write to Y because analysis tracks the entire `os.environ` mapping. | Match a specific key and a guaranteed restoration path. Keep the signal if the key is unknown. 1 day. |
| D4 | Medium | `analyzer/ast_analyzer.py:421–430`, `analyzer/semantics.py:331–348,481–501` | TIME-001 case 4, ASYNC-001 case 4 and POLL cases 3 and 4. A mocked sleep, `delay=0` and an unreachable loop generate noise. | Share checks for arguments, reachability and applicable mocks. 1–2 days. |
| D5 | Medium | `application.py:123–130`, `analyzer/semantics.py:129–142,251–279,399–404` | FIXTURE and DB case 2 miss shared `scope='package'`. DB case 4 flags SELECT as a write. ASYNC-003 case 2 loses the specific warning for a task whose handle is discarded. | Add package scope, distinguish reads, writes and unknown SQL and track discarded `create_task` results separately. 2–4 days. |
| D6 | Medium | `analyzer/ast_analyzer.py:544–579,608–628` | ORDER cases 2 and 4. A set literal in a for loop and a named set in an assert are missed. A reassigned list and `len(list({...}))` generate noise. | Track types until the next write and account for the operation's sensitivity to order. 1–2 days. |
| D7 | Medium | `analyzer/semantics.py:237–249,282–301`, `analyzer/ast_analyzer.py:472–481` | CACHE and FS case 2. Named `name=` and `mode=` arguments are missed, as is `Path(...).open()` outside a context manager. | Normalize arguments for known APIs and associate Path with its context manager. 1–2 days. |
| D8 | Low | `analyzer/ast_analyzer.py:586–606`, `analyzer/semantics.py:228–236` | PRECISION case 4 with `pytest.approx` on the left and ENV-003 case 4 reading the locale receive extra warnings. | Check both sides of the comparison and whether a locale-changing argument is supplied. 0.5 days. |
| D9 | Medium | `application.py:96–119`, `reporting/findings.py:36–60,92–106` | Matching tests to patterns and walking the AST for every finding slows down large files. | Index patterns and node coordinates in one pass. Compare fingerprints before and after. 2–3 days. |

**D1 observed CLI output.** The command `.venv/bin/flakydetector <file> --isolated` ran on three inputs from the archive (`net-exit.log`). In `test_direct.py:3–4`, a single block with an ordinary client produced FD-NET-002 and exit code 1. In `test_rebind.py:3–6`, a completed `with httpx.Client(transport=httpx.MockTransport(...)) as c: pass` precedes the same block. The result was 0 findings and exit code 0. In `test_mock.py:3–5`, a separately assigned `transport=httpx.MockTransport(...)` was passed as `transport=transport`. The result was FD-NET-002 and exit code 1. All three had status ok. These separate observations are outside the denominator of 92.

**D9 timing.** `anabench.py` generates one file with N distinct tests, each containing one `time.sleep(1)`. After warm-up, the measurement used the median of three in-process `AnalyzeService.analyze` runs on Python 3.12 with ML off. For N = 25, 50, 100 and 200 the times were 9.09 / 30.57 / 175.74 / 577.45 ms, each with exactly N findings (`anabench.txt`). Increasing N eightfold increased runtime about 64-fold. This local result describes one template under concurrent load and offers no API performance guarantee.

### Data and ML

`dataset/benchmark.py:54–120,143–158` checks for a review, v3 provenance, duplicates, successful test and fixture resolution, both labels in each split and overlaps in normalized ASTs across repositories. Normalization replaces names and constants in the selected function (`dataset/benchmark.py:29–51`). This limited clone check cannot establish data independence. Training extracts features from static analysis without passing in saved tracebacks (`dataset/benchmark.py:74–97`).

`classifier/catboost_model.py:105–129,154–184` uses seed 42 and early stopping after 50 rounds. It checks the schema and feature names, rejects a manifest claiming calibration and provides global feature importance. Global importance cannot explain the cause of a particular failure. `scripts/train_model.py:36–81` saves hashes, splits and results from three baseline models and checks a threshold on the test split. Retuning based on that threshold would introduce selection bias. Before release, freeze the criteria on validation and preserve an independent final holdout. `git ls-files '*.cbm' '*.jsonl'` returned only `tests/corpus/product_controls.jsonl`. This audit includes no independent model evaluation.

| ID | Severity | Location | Observation and impact | Proposal and effort |
|---|---|---|---|---|
| M1 | Medium | `dataset/records.py:38–54,83–124`, `dataset/benchmark.py:54–75` | Export checks the source tree and requires five attempts by default. When JSONL is reimported, sample preparation may accept one attempt without verifying snapshot contents. Two separate `prepare_samples` calls in `ml_probe.py` yielded the same identity `r::test_x.py::test_x::abc::e` for different source files with different vectors (`ml-results.txt`). Manual preparation can associate labels with the wrong code. | Save a separate hash of the exported snippet and context, verify it on import and record the minimum-attempt policy. Keep the tree hash in its own field. 1–2 days. |
| M2 | Low | `classifier/schema.py:8–21`, `classifier/feature_extractor.py:56–62`, `analyzer/ast_analyzer.py:586–604` | The schema has 42 features. `rg float_comparison src/flakydetector` finds only the declaration. For `assert 1/3 == 0.333` the pair `ast_float_equality, ast_float_comparison` equals `(1, 0)`. For `pass` it equals `(0, 0)` (`ml-results.txt`). The separate counter receives no data from this analyzer. | Carry the reserved-slot designation from `docs/LIMITATIONS.md:14` into the current schema and check variation during sample preparation. Change ordering only with a version bump and reevaluation. 0.5 days. |

## Runtime, storage, API and CLI

Paths in the table are relative to `src/flakydetector/` except for documentation. All deletion, import and retry experiments used separate temporary databases with synthetic events. Estimates include regression tests.

| ID | Severity | Evidence and impact | Recommendation and effort |
|---|---|---|---|
| RT-1 | High | `runtime/cli.py:26,81–94`, `runtime/store.py:157–170`, `README.md:164–172`. `prune` loses the required `--repo`. Of six old events across two repositories, the command with `--repo a/b` deleted all six. This loses the second project's history in the same workspace. | Filter by workspace and repository together. Delete only the associated idempotency records. Define a separate workspace-wide mode. Test two scopes and the cutoff date. 1 day. |
| RT-2 | High | `pytest_flaky_trail/plugin.py:324–328`, `pytest_flaky_trail/storage.py:31–35`. xdist workers open a new database concurrently. Switching to WAL before `BEGIN IMMEDIATE` aborted pytest with exit code 3. No test in the nested run started. | Create the schema and enable WAL once before local workers start. Use bounded initialization retries on SQLITE_BUSY for a database shared across processes. Test concurrent startup with an empty file. 1–2 days. |
| RT-3 | High | `runtime/cli.py:169–179`, `governance/policy.py:52–67,87–92`, `docs/MONITORS.md:62–63`. On an empty database, `report --policy p.json` with `{"static_fail_on":"low","new_only":false}` returned `passed`, exit code 0 and `unavailable=[]`. The CLI supplies no analysis. The command reports success while skipping an explicitly requested threshold check. | Separate runtime-only and combined policies. Require an input report for an explicitly requested static check or return code 2 with a reason. Test both modes. 1–2 days. |
| RT-4 | Medium | `runtime/cli.py:139–159`, `runtime/store.py:126–155`, `dashboard/routes.py:269–273,291–295`. `run` applies the limit to the entire history before selecting the current session. With 5,400 old events, a new passing test produced shell exit code 2. | For `run`, filter by run_id in SQL before limiting volume. Add windows and aggregates with explicit denominators for long histories. 1–2 days for `run` and 5–10 days for aggregates. |
| RT-5 | Medium | `runtime/cli.py:70–79,139–153`, `runtime/store.py:73–75`. `export` saved 5,403 lines. `ingest` of the same file returned 2. Export is paginated while import accepts one batch of 2,000 records. | Stream JSONL with documented atomicity and resumption. Test transfer of 2,001 records and a conflict in the second batch. 1–2 days. |
| RT-6 | Medium | `runtime/cli.py:161–166`, `dashboard/routes.py:296–302`, `intelligence/metrics.py:63–88,139–145`. One `opened` event in LifecycleStore gives `unresolved_count=1` in the API and 0 in the CLI on the same database. The CLI omits lifecycle data and shows a false zero. | Share data collection across both adapters. Compare open, closed and absent records in one contract check. 0.5–1 day. |
| API-1 | Medium | `dashboard/main.py:255–271`, `dashboard/routes.py:61–62,223–279,359–380`, `docs/api_reference.md:3,14–17`. OpenAPI describes a 422 response with a detail array. POST /analyze with `{}` actually returns a string, and `{"file_content":"def broken(:"}` returns an analysis object. POST /events lists only 200 and 422, omitting 409 and 413. The 200 response for GET /events lacks a typed events/next_cursor pair. A generated client cannot rely on these types. | Define page and aggregate models and error variants via responses. Check actual responses against OpenAPI and preserve JSON shape compatibility. 2–3 days. |
| CLI-1 | Low | `cli.py:87–97`, `dashboard/routes.py:129–131`. The same archive containing only `test_x.py` with `assert True` gave CLI exit code 0 for `.zip` and 2 for `.ZIP`. HTTP normalizes case. | Compare the suffix after lower() and extend `tests/integration/test_cli_measurement_contract.py:13–30`. Up to 2 hours. |

### Checks and reproducibility

- **Plugins.** Python 3.12.14, SQLite 3.53.1 and the versions in `scripts/runtime_requirements.txt:3–6`. A separate environment with dedicated temporary directories ran `REQUIRE_RUNTIME_PLUGINS=1 python -m pytest -q tests/integration/test_execution_evidence.py tests/integration/test_audit_provenance.py tests/integration/test_product_runtime.py`. The first run gave `1 failed, 25 passed in 20.50s`. In `test_actual_xdist_preserves_sessions_without_duplicate_phases[load]` the error was `storage.py:33 ... PRAGMA journal_mode=WAL ... sqlite3.OperationalError: database is locked`. Isolated repeats passed 10/10 and repeating the whole set gave `26 passed in 32.83s`. Real rerunfailures scenarios with and without xdist check two failures and a successful third attempt in `tests/integration/test_product_runtime.py:148–187`.
- **Initialization and writes.** For each of 30 new files, two threads simultaneously called `TrailStorage(path)` after `threading.Barrier(2)`. There were 3 lock errors in 60 opens. Precreating tables in one thread gave 0/60. This is a local reproducibility check. In a separate, already initialized EvidenceStore, eight threads repeated one batch of six events. Six were inserted and 42 were duplicates. An ID conflict after a new insert rolled back the entire transaction, leaving 6 rows. See `runtime/store.py:49–61,73–124` and `tests/unit/test_product_core.py:459–485`.
- **Migration and storage.** Legacy schema 3 adds columns to older tables and recalculates the attempt outcome. Old rows lacking provenance remain unmarked for comparability (`pytest_flaky_trail/storage.py:31–74,152–201`, `tests/integration/test_execution_evidence.py:122–134`). The separate version 1 event component with provenance 4 appends events without overwriting them until explicit cleanup (`runtime/models.py:17–32`, `runtime/store.py:41–54,95–124,157–171`). Describing every SQLite table as append-only would be incorrect.
- **RT-1 and RT-4/5.** The experiments used the `events` factory in `tests/unit/test_product_core.py:54–85`. For RT-1, create two sets of three events dated 2020-01-01 UTC with different run and invocation IDs. Set `repo="c/d"` on the second set. On a database copy, run `flakydetector-evidence --db copy.db --workspace local --repo a/b prune --retention-days 30`. The result was `{"deleted":6}`. For the volume check, write `events(run=str(i), invocation=str(i))` for i from 0 through 1,799 in three batches of 1,800 events. The first page with limit=10000 had 4,183 records due to the 4,000,000-byte limit. HTTP /stats and /monitors correctly returned 413, preventing partial statistics. The command `run --env-id test --image test --seed-id test -- -q test_x.py` with a single `assert True` showed `1 passed` in both cases. The final exit code was 0 on an empty database and 2 on a populated one. The full export after the run had 5,403 lines and 5,176,975 bytes, below the 20,000,000-byte file limit.
- **Versions.** The info.version field at `GET /api/openapi.json` is 0.2.3. Routes use /api/v1. Both analysis response and feature schemas use 3.0.0. `tests/integration/test_upload_and_version.py:74–95` checks version alignment. `tests/integration/test_event_storage_limits.py:59–80` checks cursor continuation and rejection of partial replay. Historical external clients were not run.

## User interface and browser checks

Component paths below are relative to `dashboard_frontend/src/`. Vite 7.3.8 built 95 modules in 1.49 s. The output directory contained one 245.10 kB JavaScript file (81.40 gzipped) and 9.78 kB of CSS (3.01 gzipped). All 71 Node tests passed, including React SSR (`render.test.js:10–40`). `state.js:15–54` handles request and snapshot state. `App.jsx:47–54` handles structured 422 errors. Execution history has separate state (`Observed.jsx:6–37`).

**Playwright, Chromium 156.0.8078.79.** The real API ran on local port 8011 and Vite on port 3000 with an in-memory proxy override. Two runs of `scripts/browser_smoke.py --url http://127.0.0.1:3000 --output <directory> --runtime-repo <repo>` each passed 7/7 checks without page exceptions. The first used empty history and the second used six synthetic events for `a/b`. The script checks analysis, source hidden by default, stale state and rerun, settings, upload and draft restoration, syntax errors and the metrics heading (`scripts/browser_smoke.py:56–112`). Separate checks covered metric values, starting analysis with Tab and Enter, rejection of a dropped `.txt` file and successful drop of a `.py` file. Input without tests showed `no_tests` and `Inconclusive`. Empty history showed `Unavailable` for failure rates.

**Lighthouse 13.9.1.** Three mobile runs used the production build's start page via Vite preview on port 4173 with the `performance,accessibility,best-practices` categories. Scores were Performance 96/90/97, Accessibility 100/100/100 and Best Practices 96/96/96. Medians were LCP 1.5 s, TBT 230 ms and CLS 0. Two runs warned about a slow CPU. This local sample excluded the load of a large report. axe-core 4.14.1 reported no violations on the start page, with a standard result, with a long filename or with history open. Full WCAG 2.2 AA compliance remains unestablished. No screen reader testing was performed.

| ID | Area | Severity | Evidence | Impact | Fix and effort |
|---|---|---|---|---|---|
| UI-01 | Event import | Medium | `Observed.jsx:39–51,82–86`. JSONL from `tests/unit/test_product_core.py:54–85` was imported into an empty database (failed → passed, attempts 1 and 2). With no repository selected the response was `added=6`, then a request with `repo=` showed 0 attempts. Selecting `a/b` showed 1 pass-on-retry. | A successful import looks empty. Users may upload the same data again without understanding the result. | Show added/duplicates, suggest repositories from the file and automatically select the sole repository. Test empty and mismatched selections. 0.5–1 day. |
| UI-02 | History refresh | Medium | `Observed.jsx:18–37,85–88,105–108`. After a successful read, Playwright went offline and Load history was clicked again. An error appeared, but the previous first and final failure rates of 100.0% and 0.0% remained on screen with no load timestamp. | Users can mistake old measurements for current ones. | Label the last successful snapshot with its date and refresh status or hide it on error. 0.5 days. |
| UI-03 | Responsive layout | Medium | `Results.jsx:65`, `Observed.jsx:108`, `App.css:59,124–125`. At 320 px wide, analyzing a filename consisting of `test_` + 80 `v` characters + `.py` made the document 679 px wide. Opening Daily trend separately widened the page to 363 px. The initial screen and the standard result fit at eight widths from 320 to 1440 px. | The entire page scrolls horizontally on phones, posing a risk for WCAG 1.4.10. | Wrap long names, confine table scrolling to its container and check scrollWidth in Playwright. 0.5 days. |
| UI-04 | Accessibility | Medium | `Observed.jsx:82–83`, `App.jsx:126`, `App.css:9–10,28`. For the visible label Repository identity, Playwright finds 0 fields by that name and 1 by Runtime repository. The Search field has the name Related explanation query. Calculated WCAG contrast on white is 1.64:1 for border #bdcdd3, 3.45:1 for focus #009c84 and 5.67:1 for text #536a78. | A voice command using the visible label may fail. The edge of an empty field is hard to distinguish (2.5.3, 1.4.11). | Use the visible label as the accessible name. Move details to aria-describedby. Ensure 3:1 contrast for meaningful borders. Update E2E locators. 0.5–1 day. |
| UI-05 | Explanation search | Low | `App.jsx:125–132`, `api.js:12`, `src/flakydetector/dashboard/routes.py:370–380`. The query `time` received 503. Search is disabled by design on the server. | Users see an active form for an unavailable operation. | Explain availability before query entry and point to the offline option. 0.5 days. |
| UI-06 | Localization and appearance | Low | `dashboard_frontend/index.html:2,10`, `App.css:1`, `App.jsx:92–100`. Chromium configured for ru-RU and dark mode received lang=en, colorScheme=light. | The interface ignores the user's language and theme. | Extract Russian and English strings, synchronize lang and formatting, add color variables and check contrast in both themes. 3–5 days. |
| UI-07 | Dependencies | Low | `dashboard_frontend/package.json:12–25`. At review time `npm outdated --json` returned code 1 and six entries. Only @types/react 18.3.28 → 18.3.33 could update within the current ranges. New major versions were available for React/ReactDOM and types (19), Vite (8) and plugin-react (6). | Major version changes require compatibility checks. | Separate the types update from the React and Vite migrations. Check Node, SSR, the build and browser scenarios. 1–3 days. |
| UI-08 | Page load | Low | `App.jsx:5–7`, `dashboard_frontend/index.html:3–12`. Every Lighthouse run identified 44 KiB of potentially unused JavaScript at startup and a 404 for favicon.ico. | An extra request and results code loaded before the first analysis. | Add an icon and measure the effect of React.lazy for Results, including the delay before the first report. 0.5–1 day. |

## Delivery, GitHub Action and operations

### ZIP and container checks

The command `python scripts/verify_release.py flakydetector.zip --output v312 --python 3.12` verifies an extracted archive separately from the working directory (`scripts/verify_release.py:45–126`). In `v312/verification.json` every step except container passed and the source files remained unchanged. Exit code 1 after 108.024 s. With `--output v313 --python 3.13 --without-docker` the result was exit code 0 after 96.983 s, final status `partial` and an explicit container skip. Both logs confirm separate wheel installation, the CLI JSON/file/ZIP cases and the pytest entry point (`v312/installed-wheel.txt`, `v313/installed-wheel.txt`).

In `v312/container.build.log`, `apt-get update` at `Dockerfile:18–22` reported `certificate verify failed` for deb.debian.org. The first attempt to mount the CA file at the standard path also failed (`docker-ca.log`). A separate temporary Dockerfile used a BuildKit secret containing the system CA bundle with mode 0444 so apt could read it, an explicit `Acquire::https::CaInfo`, plus `NODE_EXTRA_CA_CERTS` and `SSL_CERT_FILE` for installations. TLS verification stayed enabled. The fresh build passed (`Dockerfile.proxy`, `docker-proxy.log`). A separate container with a read-only filesystem, tmpfs and cap-drop ALL returned health 0.2.3, HTML, both static assets and FD-TIME-001, schema 3.0.0, with source disclosure disabled (`docker_smoke_audit.py`, `docker-smoke.log`). This was a separate experiment. The standard gate still failed. The Compose configuration was reviewed, but a run through Compose remains unconfirmed.

`Dockerfile:1–16,23–29` contains three stages, Node/Python/uv digests, installation without dev dependencies, a dedicated user and HEALTHCHECK. `compose.yaml:4–21` specifies loopback, a separate data volume, read_only, temporary /tmp, cap_drop, no-new-privileges, 2 GB and 64 PIDs. Debian package revisions depend on the repository at build time. A reproducible ZIP alone cannot establish byte-for-byte image reproducibility.

### Testing the Action on this repository

`action.yml:7–26,30–74` defines path, baseline-ref, fail-on and upload-sarif inputs and exit-code and sarif outputs. The last step distinguishes 0/1/2. Saving a diagnostic report is a separate operation from uploading full SARIF. The consumer example in `docs/SARIF_ACTION.md:25–56` requires a verified SHA. `tests/integration/test_product_action.py:131–173` covers comparison, new risk, incomplete analysis and the workflow event.

The driver ran locally at the repository root on actual files, using the same revision as a no-change control.

```bash
D=$(mktemp -d)
GITHUB_WORKSPACE="$PWD" RUNNER_TEMP="$D" GITHUB_OUTPUT="$D/outputs" GITHUB_STEP_SUMMARY="$D/summary" \
  .venv/bin/python -I scripts/action_runner.py --scope . --base "$(git rev-parse HEAD)" --threshold high
cat "$D/outputs" "$D/summary"
```

`action/outputs` recorded policy exit code 0 and both paths. `action/summary` showed status ok, 217 static candidates, 17 existing and 0 each new/worsened/resolved. The count refers to static candidates independently of pytest collection. No annotations or SARIF were published. `anchors.py` compared eight distinct helpUri fragments from this SARIF with HTML from a local Sphinx build. None matched (`anchors.log`). The OASIS schema validates document structure and leaves link resolution unchecked.

| ID | Area | Severity | Evidence and impact | Fix and effort |
|---|---|---|---|---|
| CI-1 | Docker | Medium | `Dockerfile:4,15,18–22` and the log above. The standard build in this environment stopped before application startup. This reflects the network route and CA trust on this machine. | Support an optional BuildKit secret for trusted CAs and test direct and proxied builds. Save the list of image package versions. 1–2 days. |
| CI-2 | Checks | Medium | `.github/workflows/flaky_detection.yml:38–75,77–119`, `scripts/verify_release.py:75–126`. The suite includes SSR and a container smoke test but lacks a browser scenario. History refresh errors can slip through. | Run Playwright against the final build and real API. Check numbers and empty states. 1–2 days. |
| CI-3 | Reproducibility | Low | `.github/workflows/flaky_detection.yml:95–106`, `scripts/runtime_requirements.txt:3–6`. Plugin versions appear in two places, transitive versions are resolved at installation and the matrix explicitly disables the setup-uv cache. | Generate constraints from one definition, save the package freeze and measure a cache keyed by OS, Python and dependencies. 0.5–1 day. |
| CI-4 | Artifact provenance | Low | `scripts/build_release.py:107–137`, `scripts/check_release.py:1–5`, `.github/workflows/flaky_detection.yml:31–36,69–75`. The manifest verifies contents. The reviewed workflow lacks a step for signing the ZIP or shipping an SBOM. | Attach an SBOM and verifiable provenance for the exact release digest. 1–2 days. |
| GH-1 | SARIF | Medium | `reporting/sarif.py:33` and `docs/RULES.md:1–23`. The local HTML lacks anchors for all 23 IDs. A Code Scanning link fails to reach the specific rule description. | Generate a rule index with stable anchors and test links against built HTML. 0.5 days. |

`.github/workflows/flaky_detection.yml:3–12,23–31,38–68,77–119` specifies push/main, pull_request, manual dispatch, Python 3.12/3.13, Node 22 and uv 0.12.18. The CI gate requires three successful jobs. Both this YAML and `action.yml` pin external actions by full SHA. The triggers exclude `pull_request_target` and the driver explicitly rejects it (`scripts/action_runner.py:26–30`). `.pre-commit-config.yaml:1–6` runs Ruff fixes and formatting at tag v0.15.15. `git ls-files .github .pre-commit-config.yaml` shows no separate FlakyDetector hook or Dependabot/Renovate configurations. This leaves GitHub settings outside the repository unverified.

## Documented protections and dependencies

This inventory covers only the indicated code and scenarios. No vulnerability discovery was conducted. It draws no conclusions about CSRF, CSP, XSS, SSRF, injections, secret contents, Git history, completeness of redaction or log protection.

| Area | Observed behavior and source |
|---|---|
| Files and ZIP | `SECURITY.md:56–63`, `input.py:106–172`. Documented limits are 1 MB per file, 10 MB per archive, 20 MB total, 500 files, 1,000 entries and a ratio of 100. Reading takes place in memory with path and symlink checks. Web analysis does not run uploaded tests. |
| Processes | `workers/child.py:16–21`, `workers/supervisor.py:84–125`, `SECURITY.md:64–72`. CPU, address space, file and time limits apply. The process retains the service user's permissions. One shared workspace per instance (`dashboard/main.py:154–169`). |
| HTTP | `security/auth.py:105` and `security/grants.py:49` use compare_digest. `dashboard/main.py:187–192,222–250` sets CORS, no-store, nosniff and no-referrer. Under `SECURITY.md:69–72`, rate limits at the ingress proxy supplement the concurrent request body limit. The external proxy configuration remained unchecked. |
| Source | `SECURITY.md:9–16,39–54` describes redaction, TTL and export. Access was disabled in smoke tests. `reporting/sarif.py:40–84` emits coordinates and fingerprints without source text. Test metadata can be sensitive. |
| Storage | `utils/database.py:1–20`, `runtime/store.py:134–145,161–170`, `SECURITY.md:80–86`. Parameterized queries for reading and cleanup, owner permissions on new files. Existing databases and backups need a separate policy. RT-1 covers the cleanup scope error. |

**Dependency inventories.** On 22 December 2026, `uv export --frozen --format cyclonedx1.5 --extra api --extra dev --extra ml --extra github --extra docs` yielded 100 components, including resolution variants. uv warned that the export was experimental. `npm sbom --sbom-format cyclonedx` yielded 94 installed components in the frontend directory. Results were saved as `python.cdx.json` and `frontend.cdx.json`. These development inventories leave the final image contents unverified.

**LIC-1 · Low · 0.5–1 day.** Of 97 installed Python distributions excluding the project itself, 51 lacked the License-Expression field. Each had at least one of License, License-File, a license Classifier or License-Expression (`license-fields.json`, importlib.metadata). In `dashboard_frontend/package-lock.json`, the 143 paths excluding the root listed 135 MIT, 5 ISC and one each of Apache-2.0, CC-BY-4.0 and BSD-3-Clause. Mixed metadata formats complicate automated attribution. Prepare notices for the components actually shipped and review bundled licenses separately. The audit made no assessment of legal compatibility. `docs/security_audit.md:1–5` is dated 9 December and does not count as a current run.

## Documentation and positioning

`pyproject.toml:7–10` and `CITATION.cff:1–13` agree on version 0.2.3 and MIT. `.readthedocs.yaml:1–16` uses Python 3.12 and a requirements file with hashes. In a fresh environment with only `docs/requirements.txt`, the command `python -m sphinx -n -W --keep-going -b html docs OUT` generated HTML and an English search index (`rtd.log`). `docs/index.md:1–28` already serves as a landing page. Basic search can use the existing documentation site. Availability of the published site and the selected stable version remain unconfirmed.

| ID | Severity | Evidence and impact | Fix and effort |
|---|---|---|---|
| DX-1 | Low | `README.md:93–173` covers the CLI, baseline, recorder and retention. `README.RUS.md:10–68` provides an overview and file selection after startup. Russian-speaking readers miss the equivalent CLI scenarios. | Provide matching commands and explain the scope of prune after RT-1. 0.5 days. |
| DX-2 | Medium | `docs/BENCHMARK.md:1,11–14` permits an unknown cause while requiring root_causes for a positive label. This can bias manual annotation. | Explain observed alternation, a hypothesis and an independently confirmed cause in a single current protocol. 0.5 days. |
| DX-3 | Low | `docs/architecture.txt:1–12` is marked historical and describes threads. `docs/index.md:23–27` includes it among current pages. After 0.2.2, `CHANGELOG.md` contains Unreleased for the older 0.2.1rc1. | Separate historical pages and describe the current CLI/HTTP → process → service → report path and the independent recorder → SQLite path. 0.5–1 day. |
| DX-4 | Low | `git ls-files` at 83d8216 includes no CONTRIBUTING, CODE_OF_CONDUCT, issue templates or PR templates. Contributors lack a single place to find the requirements for paired examples. | Add contribution guidance, a code of conduct and a template covering commands, versions and evidence limitations. 1 day. |
| DX-5 | Low | `README.md:10–27` separates risk from observation. The public GitHub page title in `refs.log` emphasizes ML. `git ls-files assets` already includes demo.gif, demo.mp4 and a logo. | Lead the description with analysis without execution and recording pytest phases. Show a lightweight screenshot linked to the demo. Check the python, pytest, flaky-tests, static-analysis and sarif topics with the owner. 0.5 days. |

### Comparable tools

The comparison uses public descriptions of intended use. No comparative accuracy test was conducted. Sources were retrieved on 22 December 2026 (`refs.log`, `compare.log`, `compare2.log`). The retrieved repository HTML contained no /topics/ links. The topic list was not confirmed through the GitHub API.

| Tool | Main purpose | FlakyDetector use case |
|---|---|---|
| [pytest-randomly](https://pypi.org/project/pytest-randomly/) | Changes order and controls the seed | Records context. Recorder flags alone do not set the seed (`docs/MONITORS.md:39–46`). |
| [pytest-flakefinder](https://pypi.org/project/pytest-flakefinder/) | Repeated execution | Distinguishes attempts from independent sessions (`docs/MONITORS.md:9–20`). |
| [pytest-flakefighters](https://github.com/test-flare/pytest-flakefighters) | Failure detection and classification, differential coverage | FlakyDetector provides a separate static signal before execution. The name FlakeFighter is ambiguous, so the closest pytest project found was selected. |
| [iDFlakies](https://github.com/UT-SE-Research/iDFlakies) | Detection and classification for Maven/Gradle | Analysis targets Python code and pytest candidates (`pyproject.toml:11–25,48–49`). |
| [Flaky Test Handler](https://github.com/jenkinsci/flaky-test-handler-plugin) | Retries and statistics in Jenkins, including Maven | Results are available through the API, CLI and UI. The Action provides static signals (`README.md:14–23,93–151`). |

## 30-, 60- and 90-day plan

These recommendations were for the next phase. The application had not yet been changed at the time of this report.

| Horizon | Sequence | Acceptance criteria |
|---|---|---|
| Days 0–30 | RT-1, RT-3, D1, RT-2, A1, QA-1/2. Preserve reproductions as failing regression tests first. Decide separately how to handle v1 fingerprint compatibility. | Cleanup in either of two repositories preserves the other's history. A missing required input returns 2. Both Python versions classify the same baseline as existing. Cold xdist startup is stable across a series of new databases. Overall coverage ≥84.42%, core coverage ≥85%. |
| Days 31–60 | RT-4/5/6 and API-1, align CLI and UI. D2–D9, A3/4, M1. Fix imports and freshness indicators first, then Russian/English support, theme, accessibility and charts with explicit denominators. | 2,001 events survive a round trip. New sessions are independent of old history volume. Verify 200/409/413/422 contracts. Check at 320 px wide, with the keyboard and with different locales. Lighthouse ≥90 on an agreed profile. |
| Days 61–90 | Update dependencies by ecosystem after capturing regressions. Check delivery, browser CI, documentation and attribution. Evaluate JUnit/Markdown export and changed-file mode with a full scan as fallback when impact is unclear. | Passing matrix on both versions in real CI, standard Docker and quick start, compatibility checks, manual Code Scanning acceptance and independent checks before release. Decide on 0.3.0, tagging and publication separately. |

### Quick improvements taking less than one day each

- CLI-1. Normalize ZIP extension case and check both archive names.
- UI-02 and UI-03. Mark stale history, wrap filenames and confine table scrolling to its container.
- GH-1. Generate and check HTML anchors against the catalog.
- DX-2. Resolve the conflicting requirements for unknown causes.
- QA-1. As a separate first step, add tests for complexity exactly 10 and a direct `time.time()` call.
- DX-5. Align the short description and sample result with `README.md:10–23`.

## Reproduction materials

A separate archive, `flakydetector-audit-83d8216.zip`, accompanied the original report. It contains `SHA256SUMS`, logs and verification programs, excluding working databases and virtual environments. Reproduction assumes revision 83d8216 and the dependencies from the baseline table. For identity comparisons run `ids.py` first on 3.12 and then on 3.13 from the same materials directory. Keep temporary-data tests away from operational databases.

```bash
# Run at the project root. AUDIT_DIR is the absolute path to the extracted materials.
.venv/bin/python "$AUDIT_DIR/corpus.py"
.venv/bin/python "$AUDIT_DIR/anabench.py"
.venv/bin/python "$AUDIT_DIR/ml_probe.py"
.venv/bin/python "$AUDIT_DIR/difference.py"
.venv/bin/python "$AUDIT_DIR/rt/check_runtime.py"
.venv/bin/python "$AUDIT_DIR/rt/wal.py"
```

`rt/run.log` contains the results for RT-1, RT-3 through RT-6, API-1 and CLI-1. An additional RT-2 repeat (`rt/wal-repeat.log`, 30 new databases with two simultaneous opens each) recorded 9 errors out of 60 for TrailStorage and 5 out of 60 for EvidenceStore. Preinitialization reduced both to 0 out of 60. Another 12 isolated xdist load repeats passed (`rt/x*.log`). The observation record above documents the first xdist failure. Full stdout from that run was not preserved separately. These experimental rates cannot characterize every system.

For each `i` from −1 (control) through 5, call `.venv/bin/python "$AUDIT_DIR/mutation.py" "$i"` in a fresh process. A nonzero exit code due to a failed functional check indicates a detected mutation. `properties.py` also requires Hypothesis 6.177.3 installed outside the project. `browser-audit*/browser.json` records the Playwright checks. `ui-test.log` and `ui-rt.log` contain additional scenarios. `lighthouse1.json` … `lighthouse3.json` cover only the local start page. The report contains the findings and measurements needed for reading or printing on its own. External services and independent quality evaluation remain separate acceptance criteria.
