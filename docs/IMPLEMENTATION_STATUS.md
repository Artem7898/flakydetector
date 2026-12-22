# 0.2.1rc1 implementation and verification scope

> **Historical record for 0.2.0 and 0.2.1.** The 0.2.2 candidate changed this scope. See the [capability matrix](CAPABILITY_MATRIX.md), [migration guide](MIGRATION_0.2.2.md) and [current security boundary](https://github.com/Artem7898/flakydetector/blob/main/SECURITY.md). This page records the state of the candidate at the time of writing.

The starting point was the supplied 0.2.0 source ZIP and the reproductions from its audit. F01–F12 refer to that audit. This record makes no claim of production readiness or publication to PyPI or GitHub.

| Area | Implemented | Remaining acceptance work |
|---|---|---|
| F01 | Tracked the original symbol and its lookup namespace separately. Added paired mock regression tests. | Full dynamic Python semantics and nonstandard import modes remain outside the claimed scope. |
| F02 | Removed the fallback that assigned every log to a lone test. Kept unmatched evidence separate. | Additional log formats need dedicated adapters. |
| F03 | Captured effective pytest options and ini settings, overrides, plugins and order in the snapshot. Added provenance v3 and safe ledger migration. | Explicitly control external service and data state and random seeds. |
| F04 | Checked for clones using the AST of the selected test instead of the entire module. | Obtain an independently reviewed corpus and check for near-duplicates with similar semantics. |
| F06/F12 | Handled XFAIL/XPASS without a reason, execution phases, strict XPASS and tracebacks for `outcome=rerun`. | Run integration tests with the actual pytest-rerunfailures and xdist dependencies installed. |
| F05/F11 | Added LICENSE, an allowlist, a SHA-256 manifest, wheel and container smoke checks from the final ZIP and an archive of past reports. | Build the wheel, install from the lockfile, run Docker smoke checks and enforce quality gates in a suitable environment. |
| F07/F08 | Separated candidates from groups. Distinguished selected, parsed and rejected files and unique locations from associations. | Actual collection still needs a collection manifest. The AST provides an estimate. |
| F09/F10 | Added snapshot, revision and request IDs, cancellation, stale-data banners, nested validation, the source of each finding and an SSR check using a real fixture. | Run a real Vite build, React SSR and browser end-to-end tests with npm dependencies installed. |
| Benchmark/ML | Updated the semantic schema to 2.1.0. Rejected old models and unreliable labels. | No independently reviewed dataset was supplied. Accuracy, calibration and performance of a new production model remain unmeasured. |

## Checks and reporting

The accompanying verification report contains the actual results and links them to the final archive by SHA-256. This document in the package distinguishes planned checks from completed checks. `docs/history/0.2.0/` contains only past records.

The preparation environment provided Python 3.13 and preinstalled libraries. Importing from the source tree leaves wheel installation and reproduction of `uv.lock` unverified. Docker, npm dependencies, Ruff and Pyright were unavailable, so their checks cannot count as passes. Node tests of the reducer and validator leave browser end-to-end behavior unverified.

## Further acceptance steps

Run the README commands in an isolated environment. Fix any actual Ruff, formatting or Pyright errors first. Even formatting changes the source bytes. After any change, rebuild the ZIP and run `verify_release.py` on that exact archive.

Keep UI redesign separate from claims about reliable flake rates. The dashboard at this stage lacked access to execution history. Never assign provenance 3 manually to old observations or edit an old model manifest to bypass compatibility checks.
