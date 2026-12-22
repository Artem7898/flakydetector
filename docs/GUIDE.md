# Review a test and investigate a retry

Follow the steps below or [watch the walkthrough on YouTube](https://youtu.be/lSdBZUM38Z0) (2 min 28 s). The video uses a synthetic English voice. Use the player’s **CC** menu to switch captions on or off.

[Russian captions](_static/guide.ru.vtt) ·
[English captions](_static/guide.en.vtt)

## 00:00 · Start the dashboard

From a checkout on Linux with uv, Python 3.12 or 3.13 and Node 22.12 or later in the 22 series, start the API.

```bash
uv sync --locked --extra api --extra dev
uv run --frozen flakydetector-serve --host 127.0.0.1 --port 8001
```

Open a second terminal at the repository root.

```bash
cd dashboard_frontend
npm ci --ignore-scripts
npm run dev
```

Open [the dashboard](http://127.0.0.1:3000). The header controls language and theme.
If port 8001 is busy, pass `--port 8012` and start the frontend with `FLAKY_DEV_API_PORT=8012 npm run dev`.
Keep both terminals running until you finish, then press Ctrl+C in each.

## 00:23 · Scan without running the test

Choose **Paste code**, replace the sample and click **Run analysis**.
For files, switch to **File / ZIP**. The web analyzer reads Python source without executing it.

```python
import time

def test_total():
    prices = [12, 8]
    time.sleep(1)
    assert sum(prices) == 20
```

Find **FD-TIME-001** on line 5. Open **Suggested controlled experiments**.
Here the prices are already available, so the delay serves no purpose.
Remove `time.sleep(1)` and the import. The previous result becomes stale.
Run the analysis again. **No known risk found** means the enabled rules found
nothing in this example. If a real test needs an asynchronous operation to finish,
wait for that condition with a timeout.

## 01:16 · Get a recording

For the exact example in the video, save [receipt.jsonl](_static/receipt.jsonl)
and skip to the import. It contains six events from a local pytest session with
a deliberately simulated response. It is unrelated to the static example above.

To reproduce it, use a disposable checkout. Save the following as `test_receipt.py` in its root.
Only run trusted code. The first call fails with 503 and the second succeeds with 200.
The test performs no network requests.

```python
responses = iter([503, 200])

def test_receipt():
    assert next(responses) == 200
```

Use a fresh database. In a real project set the environment, image and seed labels to
match controlled conditions. Labels alone do not make runs comparable.

```bash
out=$(mktemp -d)
uv run --frozen --with pytest-rerunfailures==16.7 python -m pytest \
  test_receipt.py --reruns 1 --flaky-trail --flaky-trail-db="$out/events.db" \
  --flaky-trail-repo demo/store --flaky-trail-env simulated \
  --flaky-trail-image linux --flaky-trail-seed-id controlled
uv run --frozen flakydetector-evidence --db "$out/events.db" \
  --repo demo/store export --output "$out/receipt.jsonl"
echo "$out/receipt.jsonl"
```

Expect one rerun and one pass. Check identifiers, parameters and failure details before
sharing an export. Restore a clean checkout and collect more runs for comparisons across commits.

## 01:35 · Inspect the two attempts

1. Scroll to **Observed behavior** and import `receipt.jsonl`. On a fresh workspace you should see six added events for `demo/store`. Importing the same file again reports duplicates.
2. Choose **Pass on retry** and expand **Attempts and comparison boundaries**. Each attempt has a setup, call and teardown phase. Both attempts belong to one invocation.
3. Under **Reliability measurements**, compare the first failure rate (100%) with the final failure rate (0%). Expand **Daily trend (UTC)**. The denominator is one invocation. This is insufficient to estimate a long-term rate or establish a root cause.

For larger imports, see [CI history](CI_HISTORY.md). To interpret a missing result or
decide when to repeat a run, see [monitors](MONITORS.md).
