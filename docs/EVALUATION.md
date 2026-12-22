# Independent evaluation and reviewed repairs

These local commands have no automatic deployment, merge, issue update or provider call.
Keep source, votes, model files and CI evidence in access-controlled storage. Only use
projects with explicit permission for the intended storage and processing. Use a fresh
output directory for each study. Protect the original inputs, digests and approvals in
reviewed CI artifacts. Reviewer IDs and SHA-256 checks establish consistency, while CI
and the human review process establish who approved the inputs.

## Freeze the population and collect blind reviews

The pilot in `tests/corpus/first_party_unreviewed.jsonl` contains three real, complete
test files from one MIT-licensed revision of this project. Selection covers recorder,
matrix and concurrent storage behavior without filtering on predictions. Each row embeds
the path, source, hash, selection, permission, observation dates and split. This small
purposeful sample has **no human labels or independent validation results**. It cannot
support a generalization claim or model deployment. The [synthetic rule corpus](RULE_METRICS.md)
continues to exercise individual rule boundaries.

To reproduce the pilot, point `SNAPSHOT` at a checkout of the exact revision. For a Git checkout the exporter checks each file against the recorded commit.
For an archive, verify its provenance separately. For a study, record the inclusion policy, sample size and dates before choosing files. Include
untouched tests, positives and negatives. Preserve a register of exclusions. Assign each
repository to exactly one split. Reserve entire unseen projects from a later period for
the test split. The validator rejects overlapping repositories, file content or normalized
test ASTs across splits. Review remaining near copies manually, including renamed forks
and parameter variants that the structural filter can miss.

```bash
study=flakydetector.intelligence.evaluation
python -m "$study" --output cases.jsonl export --root "$SNAPSHOT" \
  --repository Artem7898/flakydetector --revision 9be99f4c515c97c097b2373ba2ee7c2b4815f489 \
  --start 2026-12-22 --end 2026-12-22 --split test \
  --permission "MIT, see LICENSE at the recorded revision" \
  --selection "Purposeful pilot: entire storage, runtime matrix and plugin integration files. No prediction filters." \
  --path tests/unit/test_plugin.py --path tests/unit/test_runtime_matrix.py \
  --path tests/integration/test_concurrent_ledger.py
python -m "$study" --output a.jsonl ballot --cases cases.jsonl --reviewer "$REVIEWER_A"
python -m "$study" --output b.jsonl ballot --cases cases.jsonl --reviewer "$REVIEWER_B"
```

Supply each reviewer only the snapshots, [rule definitions](RULES.md) and their own
ballot. Each records an exhaustive set of applicable rule IDs in `rules`, an empty array
for a negative or `null` for uncertainty. Require a written reason in `note`. Keep both
originals. A third independent reviewer resolves each disagreement and supplies a third
file containing **only** those decisions. Append `--review adjudication.jsonl` after the
first two files where needed. The CLI checks distinct reviewer identifiers. Independence
and permission require human oversight.

```bash
python -m "$study" --output metrics.json score --cases cases.jsonl \
  --review a.jsonl --review b.jsonl
```

Combine frozen split manifests and their ballots before scoring to check overlap.
Only the test split contributes counts. Each file and catalog rule gives one binary
decision, including predictions outside the expected set. A file with several instances
of one rule counts once for that rule. The report records TP, FP, FN, TN, precision and
recall overall, per project and per rule. Unknown and incomplete cases stay in the
coverage denominator and are listed separately. Overall 95% percentile intervals
resample projects as clusters with 1,000 draws and seed 42. An undefined denominator
or fewer than two eligible projects leaves the respective interval null. Small numbers
of clusters limit interpretation.

## Collect first outcomes separately

Select a single snapshot and the corresponding votes by case ID. Supply the complete
execution-event JSONL for the predeclared period and context, including retries. For
imported GitHub jobs include `--registry path/to/evidence.db` from the same import.
Validate coverage and retained events in the import report before sampling.

```bash
python -m "$study" --output observation.jsonl observe --cases one-case.jsonl \
  --review one-a.jsonl --review one-b.jsonl --nodeid "$NODEID" --events events.jsonl
```

Each row needs five or more distinct, compatible first attempts, exact source and file
hashes, a clean revision, the same environment and dates within the window. The CI
registry maps jobs to canonical workflow IDs. Only jobs marked complete in workflow attempt
one can contribute. With `--registry`, use a dedicated database for the study period and context.
Supply the full export of every registered job in that workspace and repository,
including neighboring tests, retries and shards. The evaluator checks
`coverage.is_complete`, retained counts and each event against one read-only
snapshot. It compares the normal CLI export, which omits tracebacks. Row order
does not matter. Pending imports, pruned events, missing or duplicated entries
and changed data stop labeling. Complete the import or rebuild the study database
from the approved artifacts, then export again. Local runs without a registry
keep their original checks.

Identical shard duplicates collapse and conflicting outcomes fail.
Local runs with duplicate IDs fail. Missing first outcomes, skips, retries and excluded
jobs contribute no successes or failures. Keep the ignored counts. Analyze mixed
outcomes against all-pass observations and report always-failing cases separately.
This measures observed intermittency over the chosen window. A short all-pass history
cannot establish long-term stability.

## Freeze, evaluate and approve a model

Install the `ml` extra. Concatenate observations for the disjoint train, validation and
calibration repositories into `development.jsonl`. Keep `holdout.jsonl` with a separate
custodian until the candidate and threshold are frozen. Resolve fixture context and
review missing cases before freezing. Incomplete feature extraction blocks training.
Use new filenames for all artifacts.

```bash
model=flakydetector.classifier.calibration
python -m "$model" train --study development.jsonl --candidate v1.cbm --threshold 0.7
python -m "$model" evaluate --study development.jsonl --candidate v1.cbm \
  --holdout holdout.jsonl --report evaluation.json
```

Each split must contain both outcome classes after excluding always-failing cases.
Training fits CatBoost on train, uses validation for early stopping and fits a logistic
mapping on a separate calibration split with at least 20 observations per class.
Set the threshold using only development data and freeze the model and sidecar before
opening the holdout. Repeated tuning on the same holdout invalidates the evaluation.
Archive the frozen input and artifact digests and require fresh held-out data for a new
selection decision.

`evaluation.json` and `evaluation.json.svg` report the raw and calibrated scores by
project and overall, with a prevalence predictor, rule score and depth-three tree as
baselines in JSON. Inspect AP, ROC-AUC, Brier score, precision, recall and reliability
bins. Ranking measures for a single-class project are null. Review coverage and class
balance. The pilot gate requires two eligible holdout projects, 20 observations of
each class in total, precision at least 0.90, recall at least 0.50 and Brier score no
worse than the raw model. A failed gate exits 1. Invalid inputs exit 2. These are
operational floors and do not establish universal reliability.

After independent review, pass the exact SHA-256 printed for the accepted report.

```bash
python -m "$model" approve --candidate v1.cbm --report evaluation.json \
  --approve-report-sha256 "$APPROVED_REPORT" --reviewer "$REVIEWER" --output approved-v1.cbm
flakydetector tests --use-ml --model approved-v1.cbm --format json
```

Keep the paired `.cbm.json` sidecar with each artifact. The approved copy binds the
schema, threshold, model, mapping, development data and approval. A candidate cannot be
loaded by normal inference. The original score stays in `model_score`. Only an approved
mapping supplies `calibrated_probability` for resolved test candidates without runtime log features. Without one it remains null. To roll back,
point `--model` or `FLAKY_MODEL_PATH` at a previous approved pair or omit `--use-ml`
to run rules alone. The older `scripts/train_model.py` experiment emits raw scores.

## Review and replay a candidate in trusted CI

Select one successful advisory JSON object from `scripts/llm_analyze.py` with an explicit
complete-file `fixed_code` ending in a newline. To generate an advisory from a reviewed
observation, extract its `record` object as a JSONL row and use the existing local
provider command. Sending evidence to a provider is a separate authorized operation.
The existing remote opt-in and HTTPS checks still apply. Preserve the original source
and select matching failure events from the same clean revision and environment.

```bash
repair=flakydetector.intelligence.repairs
python -m "$repair" --output proposal.json propose --source "$SOURCE" \
  --advisory one-advisory.json --events events.jsonl --diff candidate.patch
```

The local proposal records the original revision, evidence IDs, file hashes and diff
digest. The AST filter rejects structural edits outside the selected test,
changes to recognized assertions and control-flow constructs, and common skip
or retry calls. It also preserves the order and syntax of local assignments
that feed checks or control whether they run, including chains of assignments.
For example, replacing `result = read_value()` with `result = 1` is rejected
even if `assert result == 1` stays intact. This conservative check may reject a
valid refactor. Dynamic aliases, side effects, fixtures and external helpers
still require review. Test a deliberately wrong value in a trusted fixture and
confirm that the reviewed test still fails before approval. Comments and formatting
are ignored by the AST comparison.

In a separate disposable
checkout at the base SHA, inspect the patch, run `git apply --check candidate.patch`,
then apply and commit only the approved change under normal project controls. Compare
the exact diff digest. Keep artifacts outside the clean checkout. Record both commit
SHAs, a fixed image, environment identifier, time budget per cell, improvement floor
and unique hash seeds before any trial.

```bash
python -m "$repair" --output plan.json review --proposal proposal.json \
  --patched "$PATCHED_SHA" --reviewer "$REVIEWER" --approve-diff-sha256 "$DIFF_SHA256" \
  --image "$IMAGE" --environment "$ENVIRONMENT" --timeout-seconds 300 \
  --minimum-improvement 0.20 --seed 1 --seed 2 --seed 3 --seed 4 --seed 5
```

Protect the printed plan digest as an approved CI input. Use a trusted installed
runner with the pytest plugin and Git history for both commits. Run one disposable
isolated job per arm (`base` or `patched`) and seed with `CI=true`, no credentials,
network access or untrusted workflow overrides. Do not run arbitrary PR code in an
API worker. Each job checks out its exact approved revision at the same path. CI
enforces isolation, image, resource limits and environment reset. The CLI checks
the approval, clean HEAD, single changed file and exact reviewed patch before
launching the full configured pytest suite. It sets `PYTHONHASHSEED`. Fix other
random generators in the trusted harness and reset services identically for each
arm. Keep collection order and dependency versions fixed.

```bash
python -m "$repair" --output "trial-$ARM-$SEED.json" run --trusted-ci \
  --approved-plan "$APPROVED_PLAN" --plan plan.json --root "$CHECKOUT" \
  --arm "$ARM" --seed "$SEED"
```

Gather all trial artifacts in a fresh directory. Supply one `--trial` per cell.

```bash
trials=()
for file in trial-*.json
do
  trials+=(--trial "$file")
done
python -m "$repair" --output receipt.json verify --plan plan.json "${trials[@]}"
```

Verification compares complete first outcomes, collection order and recorded contexts
within each pair. Skips, retries, incomplete executions and unexpected exit codes
block a usable trial. Each cell is limited to 10,000 events and 4,000,000 stored
JSON bytes. Missing cells, incomparable pairs or fewer than five reproduced
baseline failures yield `insufficient_evidence` (exit 2).
Verification requires all non-target regressions to pass and all patched target runs
to pass, with at least the planned absolute failure-rate reduction. A failed criterion
yields `rejected` (exit 1). A `verified` receipt (exit 0) covers only this matrix.
The PR and merge stay manual.

If the patch fails again, repeat `verify` with the original verified trials, a
new output and `--recurrence later-patched-trial.json`. The new run must start
after the matrix finishes, use distinct run and evidence IDs, match the patched
cell's seed, revision, context and test count, and pass the rest of the suite.
Untimed legacy trials remain readable for the original verdict. Re-run and review
the matrix before using automatic revocation. Invalid recurrences produce no receipt.
Archive a valid `reopened` receipt (exit 1), reopen the linked incident manually
and revoke the card below. Revocation checks the curated trial evidence, independent
of argument order. A different run of the same plan cannot revoke that card.

## Retrieve curated cases in one scope

Keep one authorized index root per tenant and serialize rebuilds. Workspace and
repository keys isolate collections and are rechecked on load. Local filesystem access
is the authorization boundary. The legacy advisory collection remains separate. The
HTTP similarity endpoint stays disabled.

```bash
rag=flakydetector.intelligence.verified_rag
scope=(--root "$PRIVATE_INDEX" --workspace "$WORKSPACE" --repo "$REPO")
python -m "$rag" curate --receipt receipt.json --curator "$REVIEWER" \
  --symptom "$REVIEWED_SYMPTOM" --resolution "$REVIEWED_RESOLUTION" > card.json
python -m "$rag" build "${scope[@]}" --card card.json
python -m "$rag" search "${scope[@]}" --query "$QUERY" -k 5
python -m "$rag" search "${scope[@]}" --query "$QUERY" --context > local-evidence.json
python -m "$rag" evaluate "${scope[@]}" --queries heldout.jsonl -k 5
python -m "$rag" build "${scope[@]}" --reopened reopened.json
```

Use concise, sanitized descriptions. A rebuild with cards replaces the active set,
so pass every active card with repeated `--card`. Revocation alone preserves unrelated
cards. Reopened IDs remain excluded on later builds. Only a consistent verified receipt
can enter. Missing indexes return empty hits. Search ranks symptom character trigrams
using TF-IDF cosine similarity. `--context` emits an optional evidence object for
`scripts/triage_evidence.py --evidence`. Inspect it before any authorized use. There
is no automatic prompt insertion or change to verdicts.

Freeze independent relevance judgments before searching. Each JSONL query has
`split` set to `test`, a `scope` object containing `workspace` and `repo`, a `text`
string and a nonempty `relevant` array of plan IDs from that scope. Keep queries
separate from indexed descriptions and remove paraphrase duplicates manually.
The CLI rejects duplicate or indexed query text and foreign IDs. Compare mean
Recall@k and truncated mean reciprocal rank against word-set Jaccard on the same
queries. No production retrieval quality is claimed without reviewed judgments.
