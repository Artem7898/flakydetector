"""Projection parity, retention, bounded reads, recovery and scope."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from flakydetector.intelligence.metrics import reliability_metrics
from flakydetector.runtime import aggregate
from flakydetector.runtime.cli import main
from flakydetector.runtime.store import EvidenceStore
from tests.integration.test_event_storage_limits import new_client
from tests.unit.test_product_core import NOW, context, events, observation

SCOPE = {"workspace": "local", "repo": "a/b"}


def test_incremental_matches_replay_across_late_phases_and_pruning(tmp_path):
    s = EvidenceStore(tmp_path / "history")
    assert aggregate.ranking(s, **SCOPE).status == "disabled"
    data = []
    for i in range(26):
        args = {"run": str(i), "when": NOW + timedelta(minutes=i)}
        data.extend(events("failed" if i % 3 == 0 else "passed", **args))
        if i % 3 == 0:
            data.extend(events(attempt=2, **args))
    delayed = data.pop(1)
    s.ingest(data, workspace="local")
    assert aggregate.refresh(s, **SCOPE, batch=1) == 1
    assert aggregate.ranking(s, **SCOPE).pending == 25
    assert aggregate.refresh(s, **SCOPE) == 25
    row = aggregate.ranking(s, **SCOPE).rows[0]
    assert row.incomplete == 1 and row.retry_seconds is None
    s.ingest([delayed], workspace="local")
    assert aggregate.ranking(s, **SCOPE).status == "catching_up"
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(lambda _: aggregate.refresh(s, **SCOPE), range(2))) == 1
    data.append(delayed)
    metrics = reliability_metrics(data)
    window = observation(data, "failure_rate_window").metrics
    report = aggregate.ranking(s, **SCOPE)
    (row,) = report.rows
    assert row.first_rate == metrics["first_attempt_failure_rate"]
    assert row.final_rate == metrics["final_failure_rate"] == 0
    assert row.window_failures == window["failures"] and row.window_size == 20
    assert row.retries == row.affected_runs == 9 and row.runs == 26
    assert row.retry_seconds == pytest.approx(2.7)
    s.ingest(data, workspace="local")
    assert aggregate.ranking(s, **SCOPE) == report
    s.prune(workspace="local", older_than=NOW + timedelta(seconds=4), now=NOW + timedelta(days=1))
    assert aggregate.ranking(s, **SCOPE).rows == ()
    assert aggregate.refresh(s, **SCOPE) == 1
    assert aggregate.ranking(s, **SCOPE).rows[0].runs == 25


def test_scoped_cli_and_api_keep_experiments_out(tmp_path, capsys, monkeypatch):
    s = EvidenceStore(tmp_path / "d")
    args = ["--db", str(s.path), "--repo", "a/b"]
    assert main([*args, "ranking"]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "disabled"
    assert main([*args, "aggregate", "--watch", "0"]) == 2
    assert main([*args, "aggregate", "--batch", "0"]) == 2
    assert main([*args, "ranking", "--limit", "101"]) == 2
    data = (
        events("failed")
        + events(attempt=2)
        + events(node="a", run="a", when=NOW + timedelta(days=1))
    )
    data += events(run="b", node="excluded", provenance=context(experiment_id="try"))
    data += events(run="c", node="excluded", provenance=context(treatment_axis="order"))
    data += [e.model_copy(update={"repo": "different"}) for e in events(run="d")]
    s.ingest(data, workspace="local")

    def stop(_):
        raise KeyboardInterrupt

    monkeypatch.setattr("flakydetector.runtime.cli.time.sleep", stop)
    with pytest.raises(KeyboardInterrupt):
        main([*args, "aggregate", "--watch", "5"])
    assert json.loads(capsys.readouterr().out) == {"processed": 4}
    assert main([*args, "ranking", "--before", "2026-10-12"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert len(report["rows"]) == 1
    assert report["rows"][0]["first_rate"] == 1
    with new_client(s.path) as client:

        def get(**params):
            return client.get("/api/v1/ranking", params={**SCOPE, **params})

        assert get(repo="different").json()["status"] == "disabled"
        assert get(since="2026-10-12", before="2026-10-12").status_code == 422
        assert get(limit=101).status_code == 422
        assert get(limit=1).json()["more"]
        assert [r["nodeid"] for r in get().json()["rows"]] == ["test_x.py::test_x", "a"]
        assert get(before="2026-10-12").json() == report
        assert get(since="2026-10-12").json()["rows"][0]["nodeid"] == "a"


def test_interrupted_refresh_is_resumable(tmp_path, monkeypatch):
    s = EvidenceStore(tmp_path / "d")
    assert aggregate.refresh(s, **SCOPE) == 0
    s.ingest(events(attempt=2), workspace="local")
    with monkeypatch.context() as m:
        m.setattr(aggregate, "MAX_EVENT_PAGE_BYTES", 100)
        with pytest.raises(ValueError, match="budget"):
            aggregate.refresh(s, **SCOPE)
        assert aggregate.ranking(s, **SCOPE).pending == 1
    assert aggregate.refresh(s, **SCOPE) == 1
    row = aggregate.ranking(s, **SCOPE).rows[0]
    assert row.first_rate is None and row.final_rate == 0 and row.retry_seconds is None


def test_ranking_above_both_replay_limits(tmp_path):
    s = EvidenceStore(tmp_path / "d")
    for n in range(6):
        batch = [
            e for i in range(600) for e in events("failed" if n % 2 else "passed", run=f"{n}/{i}")
        ]
        s.ingest(batch, workspace="local")
    while aggregate.refresh(s, **SCOPE):
        pass
    with new_client(s.path) as client:
        assert client.get("/api/v1/stats/a/b").status_code == 413
        (row,) = client.get("/api/v1/ranking", params=SCOPE).json()["rows"]
        assert row["first_failures"] == 1800
        assert row["final_observed"] == row["first_observed"] == 3600
        assert row["first_rate"] == row["final_rate"] == 0.5


def test_projection_rollback_keeps_original_events_and_can_rebuild(tmp_path):
    s = EvidenceStore(tmp_path / "d")
    s.ingest(events(), workspace="local")
    aggregate.refresh(s, **SCOPE)
    assert main(["--db", str(s.path), "--repo", "a/b", "disable-aggregate"]) == 0
    assert aggregate.ranking(s, **SCOPE).status == "disabled"
    assert s.page(**SCOPE)[0] == events()
    assert aggregate.refresh(s, **SCOPE) == 1
    with s.connection() as db:
        db.execute("UPDATE fd_evidence_schema SET version=20 WHERE component='costs'")
    with pytest.raises(ValueError, match="format"):
        aggregate.refresh(s, **SCOPE)
    assert s.page(**SCOPE)[0] == events()
