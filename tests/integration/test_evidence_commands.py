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


def test_static_policy_requires_analysis_but_runtime_only_does_not(tmp_path, capsys):
    db = tmp_path / "ledger.db"
    policy = tmp_path / "p.json"
    args = ["report", "--policy", str(policy)]
    policy.write_text('{"max_expired_quarantine": 0}')
    assert command(db, *args) == 0
    assert json.loads(capsys.readouterr().out)["quality_gate"]["status"] == "passed"
    policy.write_text('{"static_fail_on":"low","new_only":false}')
    assert command(db, *args) == 2
    gate = json.loads(capsys.readouterr().out)["quality_gate"]
    assert gate["status"] == "inconclusive"
    assert gate["unavailable"] == ["static_risk_policy"]


def test_report_consumes_the_real_static_cli_output(tmp_path, capsys):
    from flakydetector.cli import main as analyze

    db = tmp_path / "ledger.db"
    policy = tmp_path / "p.json"
    policy.write_text('{"static_fail_on":"low","new_only":false}')
    source = tmp_path / "test_a.py"
    source.write_text("import time\ndef test_a(): time.sleep(1)\n")
    report = tmp_path / "static.json"
    assert (
        analyze([str(source), "--format", "json", "--output", str(report), "--fail-on", "none"])
        == 0
    )
    args = ["report", "--policy", str(policy), "--analysis", str(report)]
    assert command(db, *args) == 1
    gate = json.loads(capsys.readouterr().out)["quality_gate"]
    assert gate["violations"] == ["static_risk_policy"]
    report.write_text(json.dumps({**json.loads(report.read_text()), "workspace": "different"}))
    assert command(db, *args) == 2


def test_run_gate_filters_before_replay_limits(tmp_path, monkeypatch, capsys):
    import subprocess

    from flakydetector.runtime import store as storage

    ledger = EvidenceStore(tmp_path / "ledger.db")
    ledger.ingest(events("failed"), workspace="local")
    monkeypatch.setattr(storage, "MAX_EVENT_PAGE_BYTES", 4000)

    def run_pytest(command, *, env, check):
        ledger.ingest(events(run=env["FLAKY_RUN_ID"]), workspace="local")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(subprocess, "run", run_pytest)
    assert command(ledger.path, "run", "--env-id", "local", "--image", "x", "--seed-id", "y") == 0
    assert json.loads(capsys.readouterr().out)["metrics"]["first_attempt_failure_rate"] == 0
    assert command(ledger.path, "report") == 2
    assert command(ledger.path, "report", "--run-id", "r1") == 0
    assert json.loads(capsys.readouterr().out)["metrics"]["first_attempt_failure_rate"] == 1
    output = tmp_path / "old.jsonl"
    assert command(ledger.path, "export", "--output", str(output), "--run-id", "r1") == 0
    assert [json.loads(line)["run_id"] for line in output.read_text().splitlines()] == ["r1"] * 3


def test_large_export_import_is_atomic_and_repeatable(tmp_path, capsys):
    source = EvidenceStore(tmp_path / "source.db")
    for i in range(2):
        batch = [event for j in range(334) for event in events(run=f"{i}-{j}")]
        source.ingest(batch, workspace="local")
    output = tmp_path / "all.jsonl"
    assert command(source.path, "export", "--output", str(output)) == 0
    destination = EvidenceStore(tmp_path / "destination.db")
    for added, duplicates in [(2004, 0), (0, 2004)]:
        assert command(destination.path, "ingest", str(output)) == 0
        assert json.loads(capsys.readouterr().out) == {"added": added, "duplicates": duplicates}

    empty = EvidenceStore(tmp_path / "empty.db")
    with output.open("a") as stream:
        conflict = events(run="0-0")[0].model_copy(update={"duration": 42.0})
        stream.write(conflict.model_dump_json() + "\n")
    assert command(empty.path, "ingest", str(output)) == 2
    assert empty.page(workspace="local", repo="a/b") == ([], None)


def test_offline_import_rejects_wrong_repository_and_oversized_lines(tmp_path):
    source = tmp_path / "one.jsonl"
    db = tmp_path / "test.db"
    row = events()[0]
    source.write_text(row.model_copy(update={"repo": "other"}).model_dump_json())
    assert command(db, "ingest", str(source)) == 2
    source.write_text(row.model_dump_json() + " " * (256 * 1024))
    assert command(db, "ingest", str(source)) == 2


def test_cli_and_http_agree_on_repository_lifecycle(tmp_path, capsys):
    from flakydetector.governance.lifecycle import LifecycleEvent, LifecycleStore
    from tests.integration.test_event_storage_limits import new_client

    db = tmp_path / "ledger.db"
    store = LifecycleStore(EvidenceStore(db))
    opened = LifecycleEvent(
        event_id="open",
        workspace="local",
        repo="a/b",
        finding_id="a" * 64,
        kind="opened",
        at=datetime.now(UTC) - timedelta(hours=1),
        actor="maintainer",
    )
    store.append(
        opened.model_copy(update={"event_id": "elsewhere", "repo": "c/d"}), actor=opened.actor
    )
    with new_client(db) as client:
        for kind, unresolved, seconds in [(None, 0, None), ("opened", 1, None), ("fixed", 0, 600)]:
            if kind:
                event = opened.model_copy(
                    update={
                        "event_id": kind,
                        "kind": kind,
                        "at": opened.at + timedelta(seconds=seconds or 0),
                    }
                )
                store.append(event, actor=event.actor)
            assert command(db, "report") == 0
            local = json.loads(capsys.readouterr().out)["metrics"]
            remote = client.get("/api/v1/stats/a/b").json()["metrics"]
            assert local["unresolved_count"] == remote["unresolved_count"] == unresolved
            assert (
                local["median_time_to_fix_seconds"]
                == remote["median_time_to_fix_seconds"]
                == seconds
            )
