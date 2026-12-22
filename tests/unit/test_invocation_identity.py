"""External recorders can reuse invocation IDs across runs, tests and workers."""

from datetime import timedelta

import pytest

from flakydetector.intelligence.metrics import reliability_metrics
from flakydetector.runtime.monitors import attempts_from_events
from tests.unit.test_product_core import NOW, events, observation


@pytest.mark.parametrize(
    ("field", "other"),
    [
        ("run_id", "r2"),
        ("nodeid", "test_x.py::test_other"),
        ("worker", "gw1"),
        ("invocation_id", "i2"),
    ],
)
@pytest.mark.parametrize("attempt", [1, 2])
def test_independent_invocations_do_not_merge_phases_or_form_retries(field, other, attempt):
    first = events("failed")
    second = [
        e.model_copy(update={field: other, "event_id": "second:" + e.event_id})
        for e in events("passed", attempt=attempt, when=NOW + timedelta(seconds=5))
    ]
    history = second + first
    attempts = attempts_from_events(history)
    assert [a.outcome for a in attempts] == ["failed", "passed"]
    assert [a.event_ids for a in attempts] == [
        tuple(e.event_id for e in rows) for rows in (first, second)
    ]
    metrics = reliability_metrics(history)
    assert metrics["invocations"] == 2
    assert metrics["terminal_invocations"] == (2 if attempt == 1 else 1)
    assert metrics["first_attempt_failure_rate"] == (0.5 if attempt == 1 else 1)
    assert metrics["final_failure_rate"] == 0.5
    assert metrics["pass_on_retry_count"] == 0
    assert observation(history, "pass_on_retry").status == "not_detected"
    intermittent = observation(history, "intermittent_same_commit")
    assert (intermittent.status == "detected") == (field == "run_id")


def test_each_run_keeps_its_own_genuine_retry():
    history = [
        e
        for run in ("r1", "r2")
        for e in (
            *events("failed", run=run),
            *events("passed", run=run, attempt=2, when=NOW + timedelta(seconds=5)),
        )
    ]
    metrics = reliability_metrics(history)
    assert metrics["invocations"] == metrics["pass_on_retry_count"] == 2
    assert metrics["terminal_invocations"] == 2
    assert metrics["first_attempt_failure_rate"] == 1
    assert metrics["final_failure_rate"] == 0
    retry = observation(history, "pass_on_retry")
    assert retry.status == "detected"
    assert set(retry.evidence_ids) == {e.event_id for e in history}


@pytest.mark.parametrize(("field", "other"), [("workspace", "elsewhere"), ("repo", "a/c")])
def test_attempt_reconstruction_keeps_scopes_separate(field, other):
    rows = events("failed")
    other_rows = [
        e.model_copy(update={field: other, "event_id": "other:" + e.event_id})
        for e in events("passed")
    ]
    assert sorted(a.outcome for a in attempts_from_events(rows + other_rows)) == [
        "failed",
        "passed",
    ]
    with pytest.raises(ValueError, match="One workspace/repository"):
        reliability_metrics(rows + other_rows)
