# FlakyDetector fixes, code and verifiable outcomes

> **Historical record for 0.2.0 and 0.2.1.** The 0.2.2 candidate changed this scope. See the [capability matrix](CAPABILITY_MATRIX.md), [migration guide](MIGRATION_0.2.2.md) and [current security boundary](https://github.com/Artem7898/flakydetector/blob/main/SECURITY.md).
>
> This report covers the fixes from 0.1.0 to 0.2.0. For the subsequent candidate see the [0.2.1rc1 status](IMPLEMENTATION_STATUS.md).

The corrected package was **0.2.0**. Work started from the supplied ZIP. The remote GitHub repository was outside the scope of that work. The original archive was preserved unchanged. This document describes behavioral changes. `VALIDATION.json` records the actual run results.

All 11 original unit tests were preserved, with AST calls adapted to the new `SourceAnalysis`. New regression and integration tests exercise the corrected behavior. The old audit suite depended on incompatible contracts, so these results cannot be presented as an unchanged pass of that suite.

## Guiding principle

The application helps investigate instability and explain the evidence. It distinguishes three claims.

1. Static analysis identifies a risk factor in the code.
2. Observed instability means that the test both passed and failed across comparable repeat runs.
3. A possible cause is a hypothesis for human review.

Absence of a pattern gives no guarantee of stability. Skipped, unknown and incomplete outcomes stay separate from passes. Neither a rule weight nor a vector distance represents a probability.

## Work sequence and criteria

| Stage | Implemented in code | How to check | What still needs independent confirmation |
|---|---|---|---|
| 0. Secrets | Excluded `.env` and Git history, left example keys empty, built from an allowlist and added an offline release gate. | `scripts/check_release.py` and a separate check that original key values were absent | The owner must revoke or replace keys at the provider. |
| 1. Delivery | Working wheel and entry point, multipart support, one CLI/API service, a loader manifest, a CI corpus, Docker and Compose | `test_four_adapters_same_corpus`, `scripts/wheel_smoke.py` and a separate wheel installation | Docker and remote CI count only after real runs in the respective environments. |
| 2. Reliability | A 42-dimensional schema, correct phase handling, provenance, separate outcomes and explicit errors or incomplete results | `test_regressions.py`, `test_execution_evidence.py` and model/schema tests | Accuracy and calibration claims require a suitable benchmark. |
| 3. Rules | Lexical context, aliases, async support, precise mock and resource scope, a fixture graph and a shallow shared-state trap | Paired and metamorphic tests and `LIMITATIONS.md` | Dynamic Python, inheritance and plugin metadata have partial support. |
| 4. Contracts | GitHub DTO and redirect handling, SQLite connection lifetime, API/UI v2, limits, bounded workers, linting, typing and gates | Integration and frontend contract tests, Ruff, Pyright and a wheel smoke test | MockTransport results leave live GitHub and production deployment behavior unverified. |
| 5. Intelligence | Validated, resumable LLM processing, evidence IDs, nondestructive RAG updates and a benchmark pipeline | Fake adapters, rejection of invalid schemas and a temporary model round trip | No new operational `.cbm` was trained. Actual LLM and RAG effectiveness remains unmeasured. |

## Why these decisions were made

### One decision service

JSON and ZIP inputs previously could yield different flaky verdicts for the same test. Each transport now validates input and calls `AnalyzeService`.

```python
response = service.analyze(
    bundle.sources,
    diagnostics=bundle.diagnostics,
    use_ml=use_ml,
)
```

`SourceAnalysis` replaces an ambiguous tuple with named fields for `patterns`, `fixtures`, `tests` and `diagnostics`. A parse error remains in the result with its path and line. `AnalysisResponse.status` reports `ok`, `partial` or `error` alongside the findings. This public contract deliberately drops compatibility with the incorrect `flaky_probability` field.

### Final test outcome after teardown

A passing call phase cannot cancel a setup or cleanup failure. `storage.py` persists every phase and calculates the final record as follows.

```python
terminal = self._terminal(reports) if phase == "teardown" else "incomplete"
```

A setup or teardown failure takes precedence as `error`. A call failure becomes `failed`. Skip, xfail and xpass remain distinct. An unfinished record cannot count as a pass. The plugin recorder sets `eq=False` because pytest registers a specific plugin instance. It needs object identity, and field-by-field equality on a mutable dataclass would break that requirement. Real subprocess tests covered sequential runs and xdist.

### Shared feature schema and rejection of the old model

Training and serving now share `FeatureExtractor` and `FEATURE_NAMES`. Both compute AST and log counts, aggregates, categories and only the fixtures applicable to the test. Batch processing retains fixture features.

```python
features = tuple(values[name] for name in FEATURE_NAMES)
```

The model manifest records the semantic version, ordered names, schema hash, file checksum and dataset provenance. A mismatch stops loading with a specific status. A dimension of 42 alone cannot establish compatibility because the previous 42 columns had different meanings. The reserved `ast_float_comparison` feature avoids a false rule that would flag correct use of `assertAlmostEqual`.

The absence of `yield` does not establish a cause of flakiness. Fixture scope and mutability provide evidence of shared-state risk. Training retains early stopping. A temporary toy model in the tests checks serialization only. The release excludes that artifact, and application inference rejects it by default.

### Lexical analysis and precise scope

One visitor tracks function and class context and a table of aliases, avoiding repeated traversal of nested functions. Paired tests check that renaming an import preserves the signal, findings are counted once and local mutations are distinguished from module-level mutations.

`with unrelated()` gives no assurance that every nested `open()` is safe. `patch("time.time")` leaves `requests.get()` unmocked. A patch stops applying when its block ends. These local rules have testable boundaries. Shallow heuristics cannot prove the absence of races.

The fixture graph accounts for ancestor `conftest.py` files, dependencies, autouse and overrides. Unused fixtures stay out of test features. Cycles, unknown fixtures and dynamic scope produce diagnostics. Separate documentation lists limits on data flow, plugin fixtures, inherited collection and cross-module helpers.

### Safe delivery and explicit degraded behavior

ZIP files are read without extraction to disk. Checks cover paths, duplicates, symlinks, file count, size, compression ratio and encoding. The API limits request bodies before FastAPI processes them and sends CPU work to a bounded executor. A timeout retains the slot of a still-running task, keeping queue growth under control.

The minimal installation excludes CatBoost, Chroma, SDKs and GPU dependencies. Extras provide optional dependencies and adapters load on demand. This fixes startup and removes several reasons for static analysis to fail at launch. When a requested model is missing, the response is `partial` with a reason and retains the rule evidence.

### Explanations and their limits

The LLM receives the exact `passed/failed/ignored` counts from the observation record. Pydantic validates the response schema. Evidence IDs must exist in the input, and proposed code must parse. These checks establish structure and referential integrity. **The explanation can still be wrong.** The model's code is never executed.

RAG retains the explanation, recommendation, repository, node ID, source hash and evidence IDs. It returns `distance` with `metric="cosine"` and no percentage. A new collection is built and checked in full before `active.json` switches atomically. A failed rebuild preserves the active index.

## F01–F25 matrix

| Finding | Fix | Main evidence |
|---|---|---|
| F01 | Sanitized allowlisted archive excludes keys | Release gate and check for original values. Rotation is separate. |
| F02 | `packages=["src/flakydetector"]` and an existing `cli:main` | Build from sdist and installation outside the checkout |
| F03 | Multipart in the `api` extra and lazy ML loading | API startup in a wheel environment |
| F04 | One `SourceAnalysis` and updated callers | Original AST tests and parity checks |
| F05 | Real `tests/corpus` and CLI severity and exit code | `test_cli_exit_codes` and workflow scan |
| F06 | Features populated and fixture context preserved in batches | `test_features_filled_and_batch_preserves_used_fixtures` |
| F07 | Manifest and loading checks with explicit errors | Round trip and rejection of bad checksums, incompatible schemas and demo models |
| F08 | Withdrew earlier quality claims and added repository splits and baselines | Clone, single-class and review gates. A real benchmark is pending. |
| F09 | Shared transport verdict and risk policy | Four-adapter parity |
| F10 | Phase ledger, teardown finalization and isolated recorder | Real pytest and xdist tests |
| F11 | Removed the second 45-dimensional pipeline with data leakage and kept one export | Record and feature schema tests |
| F12 | `MutableMapping` proxy with correct deletion and reset | Paired state-trap operations |
| F13 | Explicit parse, empty-input and limit errors | Negative API and ZIP tests |
| F14 | Async support, aliases, lexical attribution and mock and resource scope | `test_regressions.py` |
| F15 | Fixture definition and use tracked separately | Graph dependency, override and cycle tests |
| F16 | Explicit outcomes, full node IDs and counts based on runs | Log regression tests |
| F17 | GitHub DTO and bounded streamed redirects without forwarding authentication | MockTransport tests of nested structure, redirects and errors |
| F18 | `try/finally close`, schema migration and short transactions | Connection closure and legacy migration |
| F19 | Repository, source and environment identity and extraction for async, class and parameterized tests | Export, extraction and fingerprint tests |
| F20 | Accurate failure counts, schema and evidence checks and resumption | LLM tests with a fake provider |
| F21 | Preserved metadata, cosine distance and atomic index activation | Failed RAG rebuild preserves the index |
| F22 | Locked non-editable Docker build, frontend dist and Compose | Source corrected. See VALIDATION for actual status. |
| F23 | AnalyzeService, protocol boundaries and injected clients | Adapter and service integration tests |
| F24 | UI displays all tests, locations, diagnostics, degraded states and nulls | Frontend contract tests and backend-generated example |
| F25 | Ruff configuration, strict Pyright, mandatory gates and a clean wheel package | Local gate log and workflow |

## Development practices

The implementation used contemporary Python practices from 2025. These included Python 3.12 type parameters, `Protocol` at external boundaries, Pydantic v2 and `frozen/slots/kw_only` for value objects where appropriate. It also used dependency injection, a single application service, a lockfile, a non-editable wheel, short transactions, atomic artifact switching and contract, paired and metamorphic tests. Each decision had a specific behavior to verify.

`frozen` leaves arbitrary nested dictionaries mutable. A thread timeout provides no process isolation. Fake adapters leave live integrations untested. Passing regression tests cannot establish that every bug has been fixed.

## Follow-up work identified at delivery

1. Revoke old keys at the provider, review usage logs and supply replacements through environment secrets.
2. Run the added workflow in the target repository, including Docker and Python 3.13 wherever `VALIDATION.json` lacks an actual result.
3. Collect an independently labeled corpus of comparable runs under the published protocol. Review calibration, reliability and repository-level uncertainty before evaluating a new operational model.
4. Extend support for dynamic fixture and call-graph cases through separate paired tests. Preserve unknown outcomes as unknown.
