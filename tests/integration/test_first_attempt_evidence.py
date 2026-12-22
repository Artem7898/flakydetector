"""A retained retry is evidence of the final outcome even if attempt 1 is gone."""

import json
from datetime import timedelta

import pytest

from flakydetector.intelligence.metrics import reliability_metrics
from flakydetector.runtime.cli import main
from flakydetector.runtime.store import EvidenceStore
from tests.unit.test_product_core import NOW, events, observation


@pytest.mark.parametrize("source", ["prune", "import"])
def test_retry_only_history_cannot_satisfy_first_attempt_gate(tmp_path, source):
    db = EvidenceStore(tmp_path / "ledger.db")
    policy = tmp_path / "policy.json"
    policy.write_text('{"max_first_attempt_failure_rate":0,"minimum_terminal_invocations":20}')
    output = tmp_path / "report.json"
    args = ["--db", str(db.path), "--repo", "a/b"]
    report = [*args, "report", "--policy", str(policy), "--output", str(output)]
    retries = [
        e
        for i in range(20)
        for e in events(run=f"r{i}", invocation=f"i{i}", attempt=2, when=NOW + timedelta(seconds=5))
    ]
    if source == "prune":
        failures = [e for i in range(20) for e in events("failed", run=f"r{i}", invocation=f"i{i}")]
        db.ingest(failures + retries, workspace="local")
        assert main(report) == 1
        assert json.loads(output.read_text())["metrics"]["first_attempt_failure_rate"] == 1
        cutoff = NOW + timedelta(seconds=4)
        assert db.prune(workspace="local", repo="a/b", older_than=cutoff, now=cutoff) == 60
    else:
        path = tmp_path / "retry_only.jsonl"
        path.write_text("".join(e.model_dump_json() + "\n" for e in retries))
        assert main([*args, "ingest", str(path)]) == 0

    assert main(report) == 2
    result = json.loads(output.read_text())
    assert result["quality_gate"]["unavailable"] == ["first_attempt_failure_rate"]
    metrics = result["metrics"]
    assert metrics["invocations"] == metrics["ignored_or_incomplete"] == 20
    assert metrics["terminal_invocations"] == 0
    assert metrics["first_attempt_failure_rate"] is None
    assert metrics["daily"] == []
    assert metrics["final_failure_rate"] == 0
    window = next(o for o in result["observations"] if o["monitor"] == "failure_rate_window")
    assert window["status"] == "insufficient_evidence"
    assert window["metrics"] == {"invocations": 0, "failures": None, "ratio": None}


def test_window_excludes_missing_and_incomplete_first_attempts():
    failures = [e for i in range(10) for e in events("failed", run=f"r{i}", invocation=f"i{i}")]
    partial = events(run="partial", invocation="partial")[:2]
    retries = [
        *events(run="partial", invocation="partial", attempt=2),
        *events(run="missing", invocation="missing", attempt=2),
    ]
    history = failures + partial + retries
    metrics = reliability_metrics(history)
    assert metrics["terminal_invocations"] == 10
    assert metrics["ignored_or_incomplete"] == 2
    assert metrics["first_attempt_failure_rate"] == 1
    assert metrics["final_failure_rate"] == 10 / 12
    window = observation(history, "failure_rate_window")
    assert window.metrics == {"invocations": 10, "failures": 10, "ratio": 1}
    assert set(window.evidence_ids) == {e.event_id for e in failures}
