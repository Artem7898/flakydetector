"""Exercise the first WAL transition separately from concurrent data writes."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import pytest

from flakydetector.pytest_flaky_trail.storage import TrailStorage
from flakydetector.runtime.store import EvidenceStore
from flakydetector.utils.database import enable_wal


def test_both_schemas_can_be_initialized_on_the_same_empty_database(tmp_path):
    path = tmp_path / "new.db"
    barrier = Barrier(4, timeout=10)

    def opening(storage):
        barrier.wait()
        with storage(path).connection() as db:
            return db.execute("PRAGMA journal_mode").fetchone()[0]

    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(opening, [TrailStorage, EvidenceStore] * 2)) == ["wal"] * 4
    with EvidenceStore(path).connection() as db:
        assert db.execute("PRAGMA user_version").fetchone() == (3,)
        assert db.execute(
            "SELECT version FROM fd_evidence_schema WHERE component='events'"
        ).fetchone() == (1,)


def test_busy_initialization_retries_but_other_failures_are_immediate(monkeypatch):
    db = Mock()
    sleep = Mock()
    monkeypatch.setattr("flakydetector.utils.database.time.sleep", sleep)
    busy = sqlite3.OperationalError("database is locked")
    busy.sqlite_errorcode = sqlite3.SQLITE_BUSY
    cursor = Mock()
    cursor.fetchone.return_value = ("wal",)
    db.execute.side_effect = [busy, cursor]
    enable_wal(db)
    sleep.assert_called_once()
    db.execute.side_effect = sqlite3.OperationalError("read-only database")
    with pytest.raises(sqlite3.OperationalError, match="read-only"):
        enable_wal(db)
    sleep.assert_called_once()
    db.execute.side_effect = busy
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        enable_wal(db)
    assert sleep.call_count == 8
