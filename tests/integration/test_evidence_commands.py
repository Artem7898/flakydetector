"""Regression checks for offline evidence commands on real SQLite ledgers."""

import json
from datetime import UTC, datetime, timedelta

from flakydetector.runtime.cli import main
from flakydetector.runtime.store import EvidenceStore
from tests.unit.test_product_core import events


def command(path, *args):
    return main(["--db", str(path), "--repo", "a/b", *args])


def test_prune_keeps_other_repositories_and_their_idempotency_keys(tmp_path, capsys):
    store = EvidenceStore(tmp_path / "ledger.db")
    old = datetime.now(UTC) - timedelta(days=60)
    first = events(when=old)
    second = [e.model_copy(update={"repo": "c/d"}) for e in events(when=old, run="other")]
    store.ingest(first + second, workspace="local")
    assert command(store.path, "prune", "--retention-days", "30") == 0
    assert json.loads(capsys.readouterr().out) == {"deleted": 3}
    assert store.page(workspace="local", repo="a/b") == ([], None)
    assert store.page(workspace="local", repo="c/d") == (second, None)
    with store.connection() as db:
        assert {r[0] for r in db.execute("SELECT event_id FROM event_payload_hashes")} == {
            e.event_id for e in second
        }
    assert store.ingest(first + second, workspace="local") == (3, 3)


def test_retention_preserves_the_exact_cutoff_and_other_workspaces(tmp_path):
    store = EvidenceStore(tmp_path / "ledger.db")
    rows = events()
    other = [e.model_copy(update={"workspace": "other"}) for e in rows]
    store.ingest(rows, workspace="local")
    store.ingest(other, workspace="other")
    cutoff = rows[1].ended_at
    assert store.prune(workspace="local", repo="a/b", older_than=cutoff, now=cutoff) == 1
    assert store.page(workspace="local", repo="a/b") == (rows[1:], None)
    assert store.page(workspace="other", repo="a/b") == (other, None)
