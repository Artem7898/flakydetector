# FlakyDetector capability and acceptance matrix

Consult the linked GitHub Actions run and the verification report for the exact source ZIP. Synthetic examples
cannot certify independent precision, calibrated confidence or production isolation.

| Backlog | Implemented scope | Boundary / remaining acceptance |
|---|---|---|
| 001 mock control-flow | Branch reachability/intersection, selected lifetime/undo and paired regressions | Not a complete Python CFG or interprocedural mock engine |
| 002 security profile | Local/shared validation, scoped tokens, source grants, workspace authorization | One workspace per shared instance; no user-account admin/OIDC service |
| 003 privacy | Source-free defaults, redaction hooks, safe errors, confirmed expiring source exports | Best-effort secrets; exported files cannot be remotely erased |
| 004 process/input | Killable resource-limited Linux child; bounded ZIP/path validation | Not a full FS/network sandbox; hardened container/ingress acceptance remains |
| 005 Finding IR | Stable IDs, 24 built-in Python rule IDs, evidence/limitations, fixture associations | Arbitrary rename/refactor identity not guaranteed |
| 006 SARIF | Source-free 2.1.0 emitter and mandatory CI validation against the SHA-256-pinned OASIS Errata 01 schema | Actual GitHub ingestion remains a separate acceptance check |
| 007 baseline | Trusted revision/scope, new/worsened/existing/resolved/inconclusive policy | Static waiver governance and automated long-lived baseline review are separate |
| 008 consumer Action | Trusted analyzer isolation, trusted-base scan, summary/annotations/artifact/upload | Live consumer/fork/private-repository runs; no automatic PR-comment lifecycle |
| 009 events | Versioned raw events, idempotency/conflicts, provenance components and HTTP ingest | Operator context not independent attestation; no arbitrary telemetry source trust |
| 010 integrations | Serial subprocess tests and required real plugin CI matrix | xdist/retry matrix results must be produced in a full environment |
| 011 monitor core | Retry, same-commit intermittence, first-attempt failure-window | No causal inference or automatic definition of stable tests |
| 012 extended monitors | Controlled order/image, timing and suspected infra correlation | Exploratory statistics; verified external infra adapter not included |
| 013 quarantine | Exact selector, owner/TTL/approval, renew/revoke/audit, post-execution gate | No two-person workflow or automatically provisioned quarantine lane |
| 014 AST semantics | Selected HTTP clients/task handles/env/cwd/cache/DB/file/random/polling cases | Dynamic SDKs, general Faker/NumPy inference, alias/lifetime paths remain limited |
| 015 impact | Fixture reverse dependencies, changed tests, conservative full fallback | Never permission to silently skip the runtime regression suite |
| 016 UX | Static Finding and Runtime views, reasons, source rights, exact content matching | Playwright smoke covers selected flows. Screen reader testing remains separate |
| 017 metrics/SLO | Explicit populations/nulls, lifecycle medians/debt, UTC daily, bounded change hints | UTC daily rollups and run filters available. Full replay limited to 10,000 events or 4 MB |
| 018 corpus | Source/review/split validation and labeled synthetic regression examples | Independent production results, confidence intervals and approved calibration require reviewed data |
| 019 triage | Claim-level evidence/quotes/counterevidence/abstention, explicit provider calls | Quote presence is not semantic entailment; live-provider evaluation not certified |

## Optional workflows

| Workflow | Available | Evidence still required |
|---|---|---|
| [CI history](CI_HISTORY.md) | Job inventory, gaps, separate changed-test trials and final JUnit results | Producer artifacts from a trusted workflow and live GitLab acceptance |
| [Retry costs](OPERATIONS.md) | Per-invocation projection, first and final outcomes, controlled automatic waiver | Independent pilot, false-waiver budget and trusted producer |
| [JavaScript and TypeScript](OPERATIONS.md) | Separate Node CLI with four callback rules and source-free SARIF | Direct calls only. The Python API does not accept JS/TS uploads |
| [Delivery](DELIVERY.md) | Explicit Jira and Slack queue, trusted-main build attestation workflow | Approved service routes and a verified main-branch bundle |
| [Evaluation](EVALUATION.md) | Separate calibration and holdout, paired repair verification and scoped retrieval | Independent reviews and a real multi-project holdout |

## External validation

PyPI publication, remote deployment, live GitHub Code Scanning ingestion, historical-data relabeling,
independent benchmarking and model training require separate evidence. The archived 0.2.0 reports
document that version. See the [GitHub releases](https://github.com/Artem7898/flakydetector/releases) for published versions.
The existing CI gate is extended, not disabled. A release with failed/missing required gates
must not be merged by an administrator bypass.
