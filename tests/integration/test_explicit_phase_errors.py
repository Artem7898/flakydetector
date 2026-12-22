"""Replay admitted phase errors through the API, SQLite, monitors and the policy CLI."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from flakydetector.pytest_flaky_trail.storage import TrailStorage
from flakydetector.runtime.cli import main
from tests.integration.test_event_storage_limits import new_client
from tests.unit.test_product_core import NOW, events


@pytest.mark.parametrize(
    ("phase", "outcome", "terminal", "calls", "failed_calls"),
    [
        ("call", "error", "error", 21, 1),
        ("setup", "error", "error", 20, 0),
        ("teardown", "error", "error", 21, 0),
        ("call", "failed", "failed", 21, 1),
        ("call", "rerun", "failed", 21, 1),
    ],
)
def test_unexpected_phase_failure_blocks_zero_failure_policy(
    tmp_path, capsys, phase, outcome, terminal, calls, failed_calls
):
    path = tmp_path / "evidence.db"
    recorded = [
        event
        for i in range(20)
        for event in events(run=f"r{i}", invocation=f"i{i}", when=NOW + timedelta(minutes=i))
    ]
    recorded.extend(
        event.model_copy(update={"outcome": outcome}) if event.phase == phase else event
        for event in events(run="last", invocation="last", when=NOW + timedelta(minutes=20))
        if phase != "setup" or event.phase != "call"
    )
    with new_client(path) as client:
        posted = client.post(
            "/api/v1/events", json={"events": [e.model_dump(mode="json") for e in recorded]}
        )
        assert posted.status_code == 200
        assert posted.json() == {"added": len(recorded), "duplicates": 0}
        monitors = client.get("/api/v1/monitors", params={"repo": "a/b"}).json()
        metrics = client.get("/api/v1/stats/a/b").json()["metrics"]
        rollup = client.get("/api/v1/rollup", params={"repo": "a/b"}).json()

    last = next(a for a in monitors["attempts"] if a["run_id"] == "last")
    assert last["outcome"] == terminal
    assert last["complete"]
    window = next(o for o in monitors["observations"] if o["monitor"] == "failure_rate_window")
    assert window["metrics"]["failures"] == 1
    assert metrics["terminal_invocations"] == 21
    assert metrics["ignored_or_incomplete"] == 0
    assert metrics["first_attempt_failure_rate"] == metrics["final_failure_rate"] == 1 / 21
    assert metrics["daily"][0]["failures"] == 1

    # Rollups count call phases only. Setup failures have no call and teardown may follow a pass.
    (day,) = rollup["daily"]
    assert (day["calls"], day["failed_calls"]) == (calls, failed_calls)
    assert day["failed_call_rate"] == failed_calls / calls

    args = ["--db", str(path), "--repo", "a/b"]
    assert main([*args, "rollup"]) == 0
    assert json.loads(capsys.readouterr().out) == rollup
    policy = tmp_path / "policy.json"
    policy.write_text('{"max_first_attempt_failure_rate":0,"minimum_terminal_invocations":20}')
    assert main([*args, "report", "--policy", str(policy)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["metrics"] == metrics
    assert report["quality_gate"]["status"] == "failed"


@pytest.mark.parametrize("phase", ["setup", "call", "teardown"])
def test_expected_error_is_excluded_and_missing_boundary_stays_incomplete(phase):
    reports = {"setup": ("passed", False), "teardown": ("passed", False)}
    if phase != "setup":
        reports["call"] = ("passed", False)
    reports[phase] = ("error", True)
    assert TrailStorage.terminal_outcome(reports) == "xfailed"

    reports[phase] = ("error", False)
    del reports["setup" if phase == "teardown" else "teardown"]
    assert TrailStorage.terminal_outcome(reports) == "incomplete"
