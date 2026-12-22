# Contributing to FlakyDetector

Start from a current checkout of `main` and work on a topic branch. Keep each
commit small enough to test and review independently. The [code of conduct](CODE_OF_CONDUCT.md)
applies to discussions, issues and reviews. Use [SECURITY.md](SECURITY.md) for private reports.

## Local checks

Use Linux, uv, Python 3.12 or 3.13 and Node 22.12+ on the 22 line.

```bash
uv sync --locked --extra api --extra dev --extra ml --extra github --extra docs
uv run --frozen pre-commit install
uv run --frozen ruff check .
uv run --frozen ruff format --check .
uv run --frozen pyright
uv run --frozen pytest -q --cov=flakydetector --cov-report=json:coverage.json
python scripts/check_coverage.py coverage.json
uv run --frozen python scripts/validate_sarif.py
(cd dashboard_frontend && npm ci --ignore-scripts && REQUIRE_RENDER_TESTS=1 npm test && npm run build)
uv run --frozen python -m sphinx -n -W --keep-going -b html docs docs/_build/html
uv run --frozen python scripts/check_docs_links.py docs/_build/html
```

The hook runs the analyzer in advisory mode for this repository because its
fixtures intentionally exercise high-severity rules. The plugin jobs require real
xdist and rerunfailures. Reproduce a matrix cell in a separate temporary environment
with `python scripts/runtime_matrix.py --python 3.13 --pytest 9.2.0 --freeze /tmp/runtime.txt`.
For the browser check use a disposable local database as described in the
[migration guide](docs/MIGRATION_0.3.0.md).

## What to include

- Add a failing reproducer and a negative control. Keep fixtures synthetic and
  exclude source, personal data, tokens, local DBs and tracebacks from issue reports.
- For rules, update the catalog, version, paired corpus, measurements and limitations.
  Distinguish static risk, recorded outcomes and hypotheses in code and UI.
- Preserve source-free exports, explicit source grants, bounded input and single-workspace
  deployment. The analyzer must never execute uploaded code or collect its tests.
- Update both README files and user-visible strings in English and Russian. Check
  keyboard use, focus and narrow viewports for UI changes.
- Explain dependency changes and regenerate the appropriate lock deliberately.
  Keep GitHub Actions pinned to reviewed full commit IDs.
- List commands, results, skips and limits in the PR. Recheck the candidate ZIP
  using the [README procedure](README.md#verify-the-candidate). Publication and tags
  require separate maintainer approval.
