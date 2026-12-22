"""Daily call counts are distinct from first-attempt reliability metrics."""

import json
from datetime import UTC, datetime, timedelta, timezone

from flakydetector.runtime.cli import main
from flakydetector.runtime.store import EvidenceStore
from tests.integration.test_event_storage_limits import new_client
from tests.unit.test_product_core import events


def test_rollup_uses_utc_days_separates_scopes_and_excludes_expected_calls(tmp_path, capsys):
    path = tmp_path / "db.sqlite"
    db = EvidenceStore(path)
    day = datetime(2026, 3, 15, tzinfo=UTC)
    prior = datetime(2026, 3, 15, 1, tzinfo=timezone(timedelta(hours=2)))
    retry = events("rerun", when=day) + events(when=day, attempt=2)
    expected = [
        e.model_copy(update={"expected": True})
        for e in events("failed", run="expected", when=prior)
    ]
    other = [e.model_copy(update={"repo": "other"}) for e in events(run="other", when=day)]
    db.ingest(retry + expected + other, workspace="local")
    db.ingest(
        [e.model_copy(update={"workspace": "elsewhere"}) for e in retry], workspace="elsewhere"
    )
    with new_client(path) as client:
        url = "/api/v1/rollup"
        params = {"repo": "a/b", "limit": 1}
        first = client.get(url, params=params).json()
        assert first == {
            "schema_version": "1",
            "daily": [
                {
                    "date": "2026-03-15",
                    "events": 6,
                    "runs": 1,
                    "calls": 2,
                    "failed_calls": 1,
                    "failed_call_rate": 0.5,
                }
            ],
            "next_cursor": "2026-03-15",
        }
        second = client.get(url, params={**params, "cursor": first["next_cursor"]}).json()
        assert second["next_cursor"] is None
        assert second["daily"] == [
            {
                "date": "2026-03-14",
                "events": 3,
                "runs": 1,
                "calls": 0,
                "failed_calls": 0,
                "failed_call_rate": None,
            }
        ]
        assert client.get(url, params={"repo": "empty"}).json()["daily"] == []
        for bad in ({"limit": 0}, {"limit": 366}, {"cursor": "bad"}):
            assert client.get(url, params={**params, **bad}).status_code == 422
        assert (
            main(
                [
                    "--db",
                    str(path),
                    "--repo",
                    "a/b",
                    "rollup",
                    "--limit",
                    "1",
                    "--cursor",
                    first["next_cursor"],
                ]
            )
            == 0
        )
        assert json.loads(capsys.readouterr().out) == second


def test_large_rollup_counts_all_events_even_when_replay_is_too_large(tmp_path):
    path = tmp_path / "db.sqlite"
    db = EvidenceStore(path)
    for i in range(6):
        batch = [
            e for j in range(600) for e in events("failed" if i % 2 else "passed", run=f"{i}-{j}")
        ]
        db.ingest(batch, workspace="local")
    with new_client(path) as client:
        assert client.get("/api/v1/stats/a/b").status_code == 413
        response = client.get("/api/v1/rollup", params={"repo": "a/b"}).json()
        assert response["next_cursor"] is None
        assert response["daily"] == [
            {
                "date": "2026-10-11",
                "events": 10800,
                "runs": 3600,
                "calls": 3600,
                "failed_calls": 1800,
                "failed_call_rate": 0.5,
            }
        ]
