# Reproducible evaluation protocol

The earlier synthetic 120-example experiment cannot establish production accuracy or causation.
For example, a feature importance score for fixture `yield` cannot establish that omitting it
causes a failure. No independent benchmark results accompany this protocol. The
[capability matrix](CAPABILITY_MATRIX.md) describes the separate static regression corpus.

## Data and independent review

1. Fix the repository revision and record the source fingerprint, dependencies, Python version,
   platform, seed, collection order, worker configuration and external service snapshot.
   Keep deliberately varied seed or order treatments in separate groups.
2. Record setup, call and teardown outcomes. Only passed and failed/error terminal attempts
   contribute to `runs_total`. Skipped, xfailed, xpassed, unknown and incomplete attempts stay
   outside this count. Retries may be correlated. Five comparable attempts are required by
   default. An all-pass history does not establish stability.
3. Export the observations from the original source tree. Each row starts unreviewed. Only a
   mix of passed and failed/error attempts receives label 1. All-pass and all-fail groups
   receive label 0 if they meet the same threshold. Inconclusive rows have no binary label.
4. Review the observed outcomes and context independently before setting `reviewed=true`
   and writing nonblank `review_notes`. **An unknown cause is valid even for label 1.**
   Leave `root_causes` empty unless separate evidence supports a cause. Keep hypotheses
   about causes separate from confirmed labels. Rule names, feature importance and LLM
   suggestions alone cannot establish a cause.
5. Hold out whole repositories for validation and testing, with both classes in each split.
   Check for template clones across splits. The guard normalizes names and literal values
   in the selected test AST. Review possible false groupings and transformed clones manually.

## Export and reload

Run extraction on a trusted checkout with the matching SQLite ledger (schema 3).
The recorder hashes the declared seed ID, runner image, experiment ID, treatment axis
and treatment value into the comparison key. Supply meaningful IDs for these inputs.
The recorder cannot infer an undeclared change to a random seed or an external service.

```bash
uv run --frozen python scripts/extract_dataset.py --db data/trails.db \
  --source-root . --min-runs 5 --output data/unreviewed.jsonl
```

The exporter compares the tree fingerprint with `source_hash` before capturing the module
and ancestor fixtures. The separate `snapshot_sha256` covers the module text, context
sources, full node ID, repository, tree and environment hashes, provenance version,
outcome counts and export threshold. Changing review fields leaves it intact. The digest
detects accidental mismatches and supplies no proof of origin. Store exports privately,
as they include code and may contain local tracebacks.

Benchmark preparation requires **provenance version 4** and verifies each snapshot again.
Older trails remain readable. Their comparison keys omitted experimental controls,
so export marks them inconclusive. Old JSONL rows are ineligible even after review.
Record fresh attempts, export with the matching source tree and review each new group.
For current observations missing the digest, export again from the original ledger.
Each row must satisfy both its exported `min_runs` and the
training command's `--min-runs`. Each threshold defaults to 5 and must be at least 2.
The report records the training threshold and the set of export thresholds.
`constant_train_features` lists columns without variation on the training split.
`ast_float_comparison` remains reserved at index 10 for schema compatibility.

## Shared features and comparisons

`FEATURE_NAMES`, semantic schema version and its hash identify the same 42 dimensions in training and serving. Vectors contain source/log counts, confidences, categories, ratios and **used** fixture features. There is no traceback keyword appended as a target-leaking feature. Training currently uses static source evidence only; logging-derived feature dimensions are zero when no log evidence is supplied, just as in the API.

`train_model.py` refuses to run without a reviewed dataset and explicit validation/test repository lists. It rejects incomplete source/fixture analysis, duplicates, monoclass splits and detected template leakage. It compares a high/critical-severity rule baseline (pattern confidence at least 0.5), depth-3 decision-tree tabular baseline, constant prevalence baseline and CatBoost. CatBoost keeps early stopping and seed 42. Install the ML extra before training. The repository ships no production dataset or model.

```bash
uv run --frozen python scripts/train_model.py --dataset data/reviewed.jsonl --min-runs 5 \
  --validation-repo owner/validation --test-repo owner/heldout \
  --output data/candidate.cbm --report data/evaluation.json
```

## Required reporting

The report records dataset hash, schema hash, split identities, seed, ROC-AUC, average precision, precision/recall at the fixed evaluation threshold of 0.7, false-positive rate, uncalibrated Brier score, descriptive reliability bins, all-observed-passed-suite false positives, recall by reviewed cause, baseline results and accepted/submitted analysis coverage. An unresolvable record aborts the benchmark to prevent silent selection bias.

Real-world release review additionally needs externally validated stable-suite membership, calibration analysis and repository-level confidence intervals and repeated holdouts at realistic prevalence. Sample confidence is not established by a handful of synthetic examples. The original training script exposes raw scores with `calibrated_probability=null`. The separate [reviewed calibration path](EVALUATION.md) requires a frozen development population, a distinct calibration split, a later holdout and explicit approval.

The script writes its evaluation report before checking the minimum precision/recall gate. A failed gate does not save a new inference artifact. Deployment requires a matching feature schema, checksum and evaluated manifest. Reviewers must additionally approve the report and dataset. No new deployment model was trained during remediation. A tiny temporary model is used solely to regression-test save/load compatibility.

## Sources used to verify adapter contracts

- [pytest phase hooks](https://docs.pytest.org/en/stable/reference/reference.html)
- [CatBoost feature names](https://catboost.ai/docs/en/concepts/python-reference_catboostclassifier_set_feature_names)
- [uv non-editable Docker installation](https://docs.astral.sh/uv/guides/integration/docker/)
- [Chroma collection configuration](https://docs.trychroma.com/reference/python)
