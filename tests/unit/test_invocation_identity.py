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


@pytest.mark.parametrize("incomplete", [1, 3])
def test_retry_inside_partial_history_remains_observed(incomplete):
    failed, passed = (2, 3) if incomplete == 1 else (1, 2)
    history = [
        event
        for number in (3, 2, 1)
        for event in events(
            "error" if number == failed else "passed",
            attempt=number,
            when=NOW + timedelta(seconds=5 * number),
        )
        if number != incomplete or event.phase != "teardown"
    ]
    metrics = reliability_metrics(history)
    assert metrics["pass_on_retry_count"] == 1
    assert metrics["first_attempt_failure_rate"] == (None if incomplete == 1 else 1)
    assert metrics["final_failure_rate"] == (None if incomplete == 3 else 0)
    retry = observation(history, "pass_on_retry")
    assert retry.status == "detected"
    assert set(retry.evidence_ids) == {e.event_id for e in history if e.attempt in {failed, passed}}


def test_larger_number_with_earlier_timestamp_is_not_a_retry():
    history = events("failed", when=NOW + timedelta(seconds=10)) + events("passed", attempt=2)
    assert observation(history, "pass_on_retry").status == "not_detected"
    assert reliability_metrics(history)["pass_on_retry_count"] == 0


def test_each_failure_links_to_first_eligible_pass_and_counts_invocation_once():
    # Number 3 starts too soon for number 1, but after number 2.
    history = [
        event
        for number, offset in enumerate([10, 0, 5, 15, 20], start=1)
        for event in events(
            "failed" if number < 3 else "passed",
            attempt=number,
            when=NOW + timedelta(seconds=offset),
        )
    ]
    retry = observation(history, "pass_on_retry")
    assert retry.status == "detected"
    assert set(retry.evidence_ids) == {e.event_id for e in history if e.attempt <= 4}
    assert reliability_metrics(history)["pass_on_retry_count"] == 1
