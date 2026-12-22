"""Event storage and replay bounds with the SQLite and API paths."""

from __future__ import annotations

import os
import sqlite3
import stat

import pytest
from fastapi.testclient import TestClient

from flakydetector.dashboard.main import create_app
from flakydetector.governance.lifecycle import LifecycleEvent, LifecycleStore
from flakydetector.pytest_flaky_trail.storage import TrailStorage
from flakydetector.runtime import store as storage
from flakydetector.runtime.store import EventSizeLimit, EvidenceStore
from flakydetector.utils.config import Settings
from tests.unit.test_product_core import events


def new_client(path):
    return TestClient(
        create_app(Settings(evidence_db=path)),
        client=("127.0.0.1", 1234),
        base_url="http://127.0.0.1",
    )


def event_with_metadata(event, memo):
    provenance = event.provenance.model_copy(update={"components": {"notes": memo}})
    return event.model_copy(update={"provenance": provenance})


def test_event_limit_applies_to_each_event_and_rolls_back_batch(tmp_path, monkeypatch):
    path = tmp_path / "ledger.db"
    db = EvidenceStore(path)
    first, second, _ = events()
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MAX_EVENT_BYTES", 1100)
        second = event_with_metadata(second, "Résumé " * 100)

        with pytest.raises(EventSizeLimit):
            db.ingest([first, second], workspace="local")
        assert db.page(workspace="local", repo="a/b") == ([], None)

        with new_client(path) as client:
            response = client.post(
                "/api/v1/events",
                json={"events": [first.model_dump(mode="json"), second.model_dump(mode="json")]},
            )
    assert response.status_code == 413
    assert db.page(workspace="local", repo="a/b") == ([], None)


def test_byte_limited_api_pages_continue_and_replay_refuses_partial_results(tmp_path, monkeypatch):
    path = tmp_path / "ledger.db"
    db = EvidenceStore(path)
    recorded = events()
    db.ingest(recorded, workspace="local")
    monkeypatch.setattr(storage, "MAX_EVENT_PAGE_BYTES", 1200)

    with new_client(path) as client:
        cursor = 0
        received = []
        while cursor is not None:
            response = client.get("/api/v1/events", params={"repo": "a/b", "cursor": cursor})
            assert response.status_code == 200
            page = response.json()
            assert len(page["events"]) == 1
            received.append(page["events"][0]["event_id"])
            assert page["next_cursor"] is None or page["next_cursor"] > cursor
            cursor = page["next_cursor"]
        assert received == [event.event_id for event in recorded]
        assert client.get("/api/v1/monitors", params={"repo": "a/b"}).status_code == 413
        assert client.get("/api/v1/stats/a/b").status_code == 413


def test_legacy_events_can_use_a_full_page_before_oversize_diagnostic(tmp_path, monkeypatch):
    path = tmp_path / "ledger.db"
    db = EvidenceStore(path)
    small, legacy, too_large = events()
    legacy = event_with_metadata(legacy, "older recorder metadata " * 80)
    too_large = event_with_metadata(too_large, "older recorder metadata " * 200)
    db.ingest([small, legacy, too_large], workspace="local")
    with monkeypatch.context() as patch:
        patch.setattr(storage, "MAX_EVENT_BYTES", 1100)
        patch.setattr(storage, "MAX_EVENT_PAGE_BYTES", 3000)

        page, cursor = db.page(workspace="local", repo="a/b")
        assert page == [small]
        assert cursor is not None
        page, cursor = db.page(workspace="local", repo="a/b", cursor=cursor)
        assert page == [legacy]
        assert cursor is not None
        with pytest.raises(EventSizeLimit, match="inspect the database offline"):
            db.page(workspace="local", repo="a/b", cursor=cursor)
        with new_client(path) as client:
            response = client.get("/api/v1/events", params={"repo": "a/b", "cursor": cursor})
    assert response.status_code == 413
    with db.connection() as connection:
        assert connection.execute("SELECT count(*) FROM execution_events").fetchone() == (3,)


@pytest.mark.skipif(os.name != "posix", reason="POSIX file mode")
@pytest.mark.parametrize("store_type", [EvidenceStore, TrailStorage])
@pytest.mark.parametrize("preexisting", [False, True])
def test_ledger_mode_is_established_before_sqlite_opens(
    tmp_path, monkeypatch, store_type, preexisting
):
    path = tmp_path / "history?#.db"
    expected = 0o640 if preexisting else 0o600
    if preexisting:
        path.touch()
        path.chmod(expected)
    connect = sqlite3.connect

    def check_mode(*args, **kwargs):
        assert stat.S_IMODE(path.stat().st_mode) == expected
        return connect(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", check_mode)
        store_type(path)
    assert stat.S_IMODE(path.stat().st_mode) == expected


def test_lifecycle_decodes_only_rows_in_the_requested_repository(tmp_path, monkeypatch):
    store = LifecycleStore(EvidenceStore(tmp_path / "ledger.db"))
    event = LifecycleEvent(
        event_id="review-1",
        workspace="local",
        repo="org/review's-dataset",
        finding_id="c" * 64,
        kind="triaged",
        at=events()[0].started_at,
        actor="maintainer",
    )
    store.append(event, actor=event.actor)
    store.append(
        event.model_copy(update={"event_id": "review-2", "repo": "org/another-project"}),
        actor=event.actor,
    )
    validate = LifecycleEvent.model_validate_json

    def validate_scoped_row(payload):
        selected = validate(payload)
        assert selected.repo == event.repo
        return selected

    monkeypatch.setattr(LifecycleEvent, "model_validate_json", validate_scoped_row)
    assert store.list("local", event.repo) == (event,)


def test_run_scope_is_applied_before_page_and_replay_limits(tmp_path, monkeypatch):
    path = tmp_path / "filtered.db"
    db = EvidenceStore(path)
    db.ingest(events("failed") + events(run="second"), workspace="local")
    monkeypatch.setattr(storage, "MAX_EVENT_PAGE_BYTES", 4000)
    with new_client(path) as client:
        params = {"repo": "a/b", "run_id": "second"}
        first = client.get("/api/v1/events", params={**params, "limit": 1}).json()
        second = client.get(
            "/api/v1/events", params={**params, "cursor": first["next_cursor"]}
        ).json()
        assert [r["run_id"] for r in first["events"] + second["events"]] == ["second"] * 3
        assert second["next_cursor"] is None
        assert (
            client.get("/api/v1/monitors", params=params).json()["attempts"][0]["run_id"]
            == "second"
        )
        assert (
            client.get("/api/v1/stats/a/b", params=params).json()["metrics"][
                "first_attempt_failure_rate"
            ]
            == 0
        )
