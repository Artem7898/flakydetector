# Changelog

Changes to FlakyDetector are recorded here. Entries describe implementation, not an
accuracy benchmark or a guarantee that every release gate has passed.

## [0.3.0] - Unreleased

See the [upgrade guide](docs/MIGRATION_0.3.0.md) before reusing baselines, policy
reports or training data. No release or tag has been published for this candidate.

### Corrections after the follow-up review

- Check the complete retained CI population and export in one read snapshot before assigning a study label.
- Require a verified trial matrix and a comparable, later failure before reopening a repair. Match the curated evidence before changing the case index. Untimed trials remain readable for their original verdict.
- Preserve the local assignments and conditions that feed test assertions during patch review.
- Analyze Python loop headers and short-circuit paths. Rebuild baselines with rule set 3.3.0 and the existing fingerprint format 2.
- Recognize JS and TS test callbacks with timeouts and options. Follow direct local calls and skip uncalled function bodies.

### Opt-in modernization

- Type-check all shipped scripts. Retain the verified ZIP, wheel and sdist.
  Add a trusted-main attestation rehearsal and detached verification.
- Import GitHub Actions job evidence with completeness tracking. Add advisory
  changed-test repeats and a separate final-outcome JUnit import for GitLab and other CI.
- Compute retry costs and first/final outcomes in a resumable SQLite projection,
  available via CLI, a read-only ranking endpoint and the English/Russian dashboard.
- Add recommendation-only quarantine review and separately enabled expiring
  exceptions for recovered assertions. Queue Jira and Slack notifications explicitly.
- Add a first-party unreviewed pilot, independent review and holdout tooling,
  paired CI verification and a scoped verified-case index. No model is bundled.
- Add a separate source-free SARIF adapter for explicit JS and TS test paths.
  Existing Python baselines, manual quarantine and required test jobs are preserved.

### Breaking changes and migration

- Recreate reviewed baselines from their trusted revision. Fingerprint 2 replaces
  version 1 across Python 3.12 and 3.13. Rule set 3.3.0 includes the updated matching semantics
  and adds FD-TIME-003. Baselines need explicit ruleset and fingerprint versions
  and matching versions for every finding, including those absent in the next scan.
  Existing SARIF consumers may see one-time ID changes.
- Pruning acts on the selected workspace and repository. Repeat deliberately for
  other repositories. Explicit static thresholds require matching analysis. Missing
  analysis now yields an inconclusive gate with exit 2.
- Collect fresh training observations with provenance 4. Older comparison keys
  could pool seeds, runner images and experiment treatments. Benchmark input
  requires a verified snapshot digest and the recorded and requested run minima.
  A confirmed cause remains optional. Review existing model suitability again.
- Update UI and API together. React 19 and Vite 8 replace React 18 and Vite 7.
  Use Node 22.12+ on the 22 line. Vite requires the configured UI port and
  supports a local API port override. Refresh the Python environment from uv.lock.
  The locked development suite now uses pytest 9.2.0.

### Fixes

- Keep strict XPASS failures and collection errors visible beside quarantined
  failures. Count explicit phase errors and require attempt 1 for first-attempt
  rates. Identify retries within one run, test, worker and invocation.
- Preserve network and delay findings for delegating patches. Check chained
  HTTP client constructors with the same transport rules as assigned clients.
- Report the original and effective scan scope. A partial or unscoped analysis
  yields exit 2 for a full static gate. Regenerate older JSON policy inputs.
- Bind quarantine drafts to the exact target, keep controls on paged histories
  and localize monitor verdicts, confidence levels and outcomes.

- Scope SQLite retention and idempotency cleanup to one repository. Initialize WAL
  before xdist worker startup and retry transient locks within bounded deadlines.
- Track HTTP client bindings and transport scopes independently. Refine clock,
  RNG, environment, shared fixture, resource, task, ordering and precision rules.
  Align static file discovery with default pytest names and index source locations
  and fixture associations once per file.
- Filter runs before applying replay bounds. Stream offline JSONL imports atomically.
  Include lifecycle data in CLI metrics and describe actual API errors in OpenAPI.
- Distinguish affected tests from static and model signal counts. Clear stale views
  after refresh errors and select the imported repository explicitly.

### Additions

- Local Git changed-only scans with conservative fallback, HTML, Markdown and JUnit
  policy reports, pre-commit and GitLab integration, and trusted Python call rules.
- Paged UTC call and event summaries for large histories. Russian and English UI,
  light and dark modes, accessible upload feedback, daily charts and browser checks.
- Per-rule synthetic controls and measurements, constant training feature reporting,
  search and upgrade documentation, contributor guidance and review templates.
- Locked plugin matrix, npm/uv caches, package and per-rule-module coverage gates,
  rendered documentation link checks, lockfile change review, CycloneDX inventories
  and optional BuildKit CA mounts.

Analysis and feature schemas remain 3.0.0, SARIF 2.1.0, event schema 1, event
provenance 4 and legacy ledger 3. No new calibrated model or independent estimate
of production accuracy is included.

## [0.2.3] - 2026-12-09

- Refresh the Python and Node dependency locks and the hashed Read the Docs export.
  The frontend toolchain now uses Vite 7 and requires Node.js 22.12+ on the supported Node 22 line.
- Require pytest 9.0.3 or later and run the dedicated CI matrix on pytest 9.0.3 and 9.1.0.
- Bind source export grants to the authenticating credential and prevent reuse of an
  operator token as a scoped token. Require verified offline attestations for independent reviews.
- Bound HTTP body reception and event storage and pagination. Move analysis worker output
  to a bounded anonymous pipe, and omit full snapshots when source views are disabled.
- Create new SQLite ledgers with owner-only permissions.
- Require HTTPS for opted-in remote LLM requests and block provider redirects. Package
  only inventoried files and publish only complete SARIF results to Code Scanning.
- Pin GitHub actions to full commit SHAs and Docker base images to OCI digests.
  Apply signed Debian OS updates and remove unused system pip during the runtime image build.

## [0.2.2] - working tree; publication not implied

### Fixed
- Stop hiding files behind native picker extension filters. Validate one Python file or ZIP
  after selection, report invalid type/size explicitly, and offer drag-and-drop as an alternative.
- Clearly separate Python/ZIP analysis from recorder JSONL import. Cancel preserves selection;
  rejection clears the old upload and prevents a stale pending response from being accepted.
- Accept case-insensitive `.py`/`.zip` upload extensions consistently in UI and HTTP handlers.
- Correct the mistakenly generated `0.3.0rc1` product label to the maintainer's **0.2.2**.
  Align Python/npm metadata, locks, UI, health, OpenAPI, SARIF tool version and documentation.
  API/feature `3.0.0`, rule-set, SARIF-format and database/event versions are unchanged.

### Added
- Source-free SARIF 2.1.0, versioned finding identity and trusted-base new/worsened policy.
- Consumer Action with isolated trusted analyzer, annotations, summary and optional Code Scanning upload.
- Event schema 1/provenance 4, idempotent uploads, replayable monitors and explicit metrics/SLO policies.
- Scoped credentials, hard Linux process limits, source grants/expiry and privacy-safe errors/exports.
- Exact-test quarantine with TTL, ownership, renew/revoke audit and a post-execution gate.
- Runtime evidence UI, selected semantic rules, fixture impact hints and claim-level triage.
- Required real-plugin CI matrix, SARIF schema gate and synthetic regression corpus tools.

### Changed
- Fix control-flow mock suppression; API and feature semantic schema are now 3.0.0.
- Source return is disabled by default. Shared instances are restricted to one workspace.
- Raw source is not persisted by the shared API; runtime event uploads omit tracebacks.
- An observed positive label no longer requires an invented root-cause label.
- Shared RAG/model diagnostics return unavailable pending isolated serving; offline adapters remain.

### Acceptance boundaries
- This is a working-tree update; the version number does not certify a published release. Real Code Scanning ingestion, browser/container/wheel/Sphinx,
  supported plugin matrix and strict static checks require their actual verification records.
- No independent corpus, calibrated model, encrypted source store, generalized Python data-flow,
  full multitenant sandbox or automatic deployment was produced.

## [0.2.1rc1] - historical candidate

### Documentation

- Build Sphinx documentation as a required check of the final source ZIP on both
  CI Python versions; keep the existing `CI gate` mandatory.
- Read the documentation version from `pyproject.toml` and add explicit MyST
  navigation for all current pages, including limitations and historical claims.
- Install hashed documentation requirements exported from `uv.lock` on Read the
  Docs, without installing or importing the application or ML integrations.
- Exclude archived raw verification logs and requirements from Markdown parsing;
  keep all archived evidence unchanged.
- Document `main` / `latest`, GitHub integration, PR previews and the unrelated
  retained `v1.0.0` tag. Hosted settings/build success are not claimed by this edit.

### Release status

- Prepare **0.2.1rc1**, an audit-remediation candidate based on the supplied 0.2.0
  source. A Git commit or pull request does not publish a stable package or a
  GitHub Release. No release date is assigned before publication.
- Keep historical 0.2.0 verification under `docs/history/0.2.0/`; it does not
  certify this candidate. Fresh evidence must identify the final archive SHA-256.

### Fixed

- **PR #6 CI follow-up:** remove loop-variable capture from the log matcher;
  normalize Python imports/formatting with the pinned Ruff version. Keep all
  lint, typing, test, packaging and container checks mandatory.
- Retry transient readiness connection resets under a monotonic deadline,
  check that the container is still running, and retain diagnostics until
  cleanup. Non-transient HTTP errors and readiness timeouts still fail.
- Print verifier subprocess output in the CI log as well as preserving the
  per-check evidence files; record the failing container-smoke stage.

- **F01 — mock binding:** distinguish imported origins from supported runtime
  lookup namespaces; add paired wrong/right patch regressions.
- **F02 — log attribution:** remove the single-test fallback. Unmatched logs stay
  in a diagnostic group instead of changing another test's result.
- **F03 — execution provenance:** include effective pytest configuration,
  overrides, plugin identities and collection order in the recorded context.
  Preserve legacy observations without silently trusting their comparability.
- **F04 — clone isolation:** normalize the selected test AST rather than the
  entire module when checking for clones across dataset splits.
- **F06/F12 — execution outcomes:** retain empty-reason XFAIL/XPASS distinctions
  and retry tracebacks after pytest report outcomes are rewritten.
- **F07/F08 — accounting:** separate static candidates, parsed/rejected/context
  files, unique risk locations, affected tests and evidence links.
- **F09/F10 — workspace contract:** bind results to request/source snapshots;
  mark stale results, reject stale responses, validate nested payloads, and open
  captured source at the finding location.
- **F05/F11 — delivery:** include the MIT license, build allowlisted source ZIPs,
  validate complete manifests and provide final-archive/wheel/container checks.

### Added

- Migration guidance for the revised API, feature semantics and observation
  ledger; explicit analysis limitations and a reviewed-corpus benchmark protocol.
- A stable **CI gate** check depending on packaging and both Python 3.12/3.13
  final-artifact verification jobs. Failed or skipped prerequisite jobs do not
  turn this check green.
- Correct FlakyDetector citation metadata in `CITATION.cff`, replacing metadata
  copied from Scientific API Gateway. No unrelated DOI or release date is reused.

### Changed

- Application version: **0.2.1rc1**. API schema: **2.1.0**. Feature semantic
  schema: **2.1.0**, still 42 features. SQLite ledger schema: **3**.
- Upgrade frontend and backend together. Back up an existing ledger before its
  additive migration; re-record observations for trusted v3 provenance. Reassess
  older model manifests instead of assuming dimension equality is compatibility.
- Align Read the Docs with Python 3.12+ and the `docs` dependency extra.
- Generate `RELEASE_MANIFEST.json` for source archives rather than maintaining a
  stale hand-edited copy in the Git working tree. Keep generated training output,
  local environments and release-verification output out of the source branch.

### Not claimed by this candidate

- No calibrated flakiness probability, new production model, independent
  real-world accuracy result, administrator UI or user/role management.
- Browser smoke, live-provider integrations and real retry-plugin compatibility
  are separate checks; the existence of their code is not evidence of a pass.
- The GitHub Release titled "Scientific API Gateway v1.0.1 ..." (tag `v1.0.0`)
  is unrelated to FlakyDetector. Removing that release is repository maintenance,
  not a FlakyDetector feature release; it must not delete the tag or rewrite Git
  history as a side effect.

[Unreleased]: https://github.com/Artem7898/flakydetector/compare/c87bc3e463e2afa5960841a862c173e8f0d7bcbb...main
