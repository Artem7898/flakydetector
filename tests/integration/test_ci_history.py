"""GitHub inventory, checkpoint recovery and trust boundaries, without networking."""

import hashlib
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import httpx
import pytest

from flakydetector.ci_integration import artifacts, history
from flakydetector.ci_integration.artifacts import Manifest, receive
from flakydetector.ci_integration.github_history import import_actions
from flakydetector.ci_integration.registry import Job, Registry, ci_coverage, ci_run_ids
from flakydetector.runtime.monitors import attempts_from_events
from flakydetector.runtime.store import EvidenceStore
from tests.unit.test_product_core import context, events

SHA = "c" * 40
OPTIONS = {"workflow": "early-history.yml", "branch": "main"}
SCOPE = {"workspace": "local", "repo": "a/b"}


def archive(run=12, attempt=1, shard="unit", rows=None, **changes):
    if rows is None:
        rows = events("failed" if run == 12 else "passed")
    payload = b"".join(e.model_dump_json().encode() + b"\n" for e in rows)
    values = dict(
        **SCOPE,
        revision=SHA,
        workflow_run_id=run,
        run_attempt=attempt,
        matrix="py312",
        shard=shard,
        pytest_run_id="r1",
        pytest_exit=int(run == 12),
        events=len(rows),
        sha256=hashlib.sha256(payload).hexdigest(),
    )
    values.update(changes)
    manifest = Manifest(**values)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as output:
        output.writestr("events.jsonl", payload)
        output.writestr("manifest.json", manifest.model_dump_json())
    return buffer.getvalue()


@pytest.mark.parametrize("event", ["push", "workflow_dispatch"])
def test_history_resume_shards_workflow_and_pytest_retries(tmp_path: Path, event):
    options = {**OPTIONS, "event": event}
    db = EvidenceStore(tmp_path / "ledger.db")
    with db.connection() as connection:
        assert ci_run_ids(connection, **SCOPE) == {}
        assert ci_coverage(connection, **SCOPE).coverage is None
    registry = Registry(db, **SCOPE)
    downloads = []
    payloads = {
        21: archive(rows=events("failed") + events("passed", attempt=2)),
        22: archive(shard="integration"),
        23: archive(attempt=2, rows=events(), pytest_exit=0),
        24: archive(run=11),
    }

    def handler(request: httpx.Request):
        path = request.url.path
        if path.endswith("/early-history.yml/runs"):
            assert request.url.params["status"] == "completed"
            assert request.url.params["event"] == event
            first = request.url.params["page"] == "1"
            return httpx.Response(
                200,
                json={
                    "total_count": 2,
                    "workflow_runs": [
                        {
                            "id": 12 if first else 11,
                            "workflow_id": 7,
                            "head_sha": SHA,
                            "event": event,
                            "head_branch": "main",
                            "run_attempt": 2 if first else 1,
                            "conclusion": "failure" if first else "success",
                        }
                    ],
                },
            )
        if path.endswith("/artifacts"):
            artifacts = (
                [(21, "1-py312-unit"), (22, "1-py312-integration"), (23, "2-py312-unit")]
                if "/12/" in path
                else [(24, "1-py312-unit")]
            )
            return httpx.Response(
                200,
                json={
                    "total_count": len(artifacts),
                    "artifacts": [
                        {"name": "fd-evidence-" + name, "id": ident, "expired": False}
                        for ident, name in artifacts
                    ],
                },
            )
        if path.endswith("/jobs"):
            jobs = [{"id": 51, "name": "fd-history:py312:unit", "conclusion": "success"}]
            if "/12/attempts/1/" in path:
                jobs.append(
                    {"id": 52, "name": "fd-history:py312:integration", "conclusion": "failure"}
                )
            return httpx.Response(200, json={"total_count": len(jobs), "jobs": jobs})
        ident = int(path.split("/")[-2])
        downloads.append(ident)
        if downloads == [21, 22]:
            return httpx.Response(503)
        return httpx.Response(200, content=payloads[ident])

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        partial = import_actions(registry, client, **options, limit=1)
        assert not partial.is_complete and partial.scan_pending and partial.complete == 1
        assert partial.expected == 4 and partial.coverage == 0.25
        with pytest.raises(httpx.HTTPStatusError):
            import_actions(registry, client, **options)
        assert registry.coverage().scan_pending
        complete = import_actions(registry, client, **options)
        assert complete.is_complete and complete.runs == 2 and complete.complete == 4
        assert complete == import_actions(registry, client, **options)
        assert downloads == [21, 22, 22, 23, 24]
    assert {row["event"] for row in registry.jobs()} == {event}
    rows, _ = db.page(**SCOPE)
    assert len(rows) == 15 and len(attempts_from_events(rows)) == 5
    assert {row.invocation_id for row in rows} == {"i1"}
    assert {row.attempt for row in rows} == {1, 2}
    assert {row["shard"] for row in registry.jobs()} == {"integration", "unit"}
    with db.connection() as connection:
        ids = ci_run_ids(connection, **SCOPE)
        assert set(ids) == {row.run_id for row in rows}
        assert set(ids.values()) == {"github:7:12", "github:7:11"}
        assert ci_coverage(connection, workspace="other", repo="a/b").expected == 0
        connection.execute("DELETE FROM execution_events WHERE id=1")
        assert not ci_coverage(connection, **SCOPE).is_complete
    assert registry.coverage().partial == 1
    assert sum(job["status"] == "partial" for job in registry.jobs()) == 1


def test_legacy_cancelled_expired_and_unavailable(tmp_path: Path):
    registry = Registry(EvidenceStore(tmp_path / "ledger.db"), **SCOPE)

    def handler(request: httpx.Request):
        path = request.url.path
        if path.endswith("/runs"):
            return httpx.Response(
                200,
                json={
                    "total_count": 1,
                    "workflow_runs": [
                        {
                            "id": 12,
                            "workflow_id": 4,
                            "head_sha": SHA,
                            "event": "push",
                            "head_branch": "main",
                            "run_attempt": 2,
                            "conclusion": "cancelled",
                        }
                    ],
                },
            )
        if path.endswith("/artifacts"):
            return httpx.Response(
                200,
                json={
                    "total_count": 1,
                    "artifacts": [{"name": "fd-evidence-2-py312-unit", "id": 21, "expired": True}],
                },
            )
        assert path.endswith("/jobs")
        jobs = (
            []
            if "/attempts/1/" in path
            else [
                {"id": 51, "name": "fd-history:py312:unit", "conclusion": "success"},
                {"id": 52, "name": "fd-history:py312:integration", "conclusion": "cancelled"},
                {"id": 53, "name": "fd-history:py312:other", "conclusion": "failure"},
                {"id": 54, "name": "other-job", "conclusion": "success"},
            ]
        )
        return httpx.Response(200, json={"total_count": len(jobs), "jobs": jobs})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        gaps = import_actions(registry, client, **OPTIONS)
    assert gaps.expected == 4 and gaps.unavailable == 2 and gaps.cancelled == 2
    assert gaps.coverage == 0 and not gaps.is_complete and not gaps.scan_pending
    assert not registry.store.page(**SCOPE)[0]


def test_conflict_failures_and_no_experimental_history(tmp_path: Path, monkeypatch):
    registry = Registry(EvidenceStore(tmp_path / "ledger.db"), **SCOPE)
    job = Job(
        **SCOPE,
        workflow="123",
        workflow_run_id=12,
        run_attempt=1,
        job_id=51,
        job_name="fd-history:py312:unit",
        matrix="py312",
        shard="unit",
        revision=SHA,
    )
    with pytest.raises(ValueError, match="scope"):
        registry.expect(job.model_copy(update={"repo": "x/y"}))
    registry.expect(job)
    for payload in (
        archive(shard="integration"),
        archive(rows=events(provenance=context(experiment_id="early:test"))),
        archive(rows=events(provenance=context(treatment_axis="order", treatment_value="reverse"))),
        archive(rows=events() * 2),
        archive(sha256="0" * 64),
        archive(events=2),
    ):
        with pytest.raises(ValueError):
            receive(registry, job, 21, payload)
    monkeypatch.setattr(artifacts, "MAX_ARCHIVE", 2)
    with pytest.raises(ValueError, match="Oversized"):
        receive(registry, job, 21, archive())
    assert not registry.store.page(**SCOPE)[0]
    monkeypatch.undo()
    payload = archive(rows=events()[:2])
    receive(registry, job, 21, payload)
    receive(registry, job, 21, payload)
    assert registry.coverage().partial == 1 and not registry.coverage().is_complete
    with pytest.raises(ValueError, match="Conflicting"):
        receive(registry, job, 23, archive())
    assert len(registry.store.page(**SCOPE)[0]) == 2


def test_cli_export_status_and_provider_failures(tmp_path: Path, monkeypatch, capsys):
    path = tmp_path / "db"
    args = ["--db", str(path), "--repo", "a/b"]
    pack = [
        *args,
        "pack",
        "--output",
        str(tmp_path),
        "--revision",
        SHA,
        "--workflow-run-id",
        "12",
        "--run-attempt",
        "1",
        "--matrix",
        "py312",
        "--shard",
        "unit",
        "--pytest-exit",
        "0",
    ]
    assert history.main(pack) == 2
    store = EvidenceStore(path)
    store.ingest(
        [e.model_copy(update={"traceback": "sensitive text"}) for e in events()], workspace="local"
    )
    assert history.main(pack) == 0
    assert Manifest.model_validate_json((tmp_path / "manifest.json").read_bytes()).events == 3
    assert "sensitive text" not in (tmp_path / "events.jsonl").read_text()
    store.ingest(events(run="r2"), workspace="local")
    assert history.main(pack) == 2
    monkeypatch.setattr(artifacts, "MAX_EVENTS", 1)
    assert history.main([*pack, "--run-id", "r1"]) == 2
    capsys.readouterr()
    assert history.main([*args, "status"]) == 2
    assert not json.loads(capsys.readouterr().out)["coverage"]["is_complete"]
    github = [
        *args,
        "github",
        "--workflow",
        "early-history.yml",
        "--branch",
        "main",
        "--token-env",
        "FD_TEST_CI",
    ]
    monkeypatch.delenv("FD_TEST_CI", raising=False)
    assert history.main(github) == 2
    monkeypatch.setenv("FD_TEST_CI", "offline")

    def offline(*a, **kw):
        raise httpx.ReadTimeout("offline")

    monkeypatch.setattr(httpx.Client, "get", offline)
    assert history.main(github) == 2
    assert "Resume" in capsys.readouterr().err


@pytest.mark.parametrize("case", ["mismatch", "empty", "duplicate", "moving"])
def test_bad_inventory_stays_pending(case, tmp_path: Path):
    registry = Registry(EvidenceStore(tmp_path / "ledger.db"), **SCOPE)
    created = "2026-02-01..2026-02-02"

    def handler(request: httpx.Request):
        assert request.url.params["created"] == created
        entry = {
            "id": 1,
            "workflow_id": 2,
            "head_sha": SHA,
            "event": "push",
            "head_branch": "pr" if case == "mismatch" else "main",
            "run_attempt": 1,
            "conclusion": "skipped",
        }
        total = 3 if request.url.params["page"] == "2" and case == "moving" else 2
        return httpx.Response(
            200, json={"total_count": total, "workflow_runs": [] if case == "empty" else [entry]}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        for kwargs in (
            {"event": "pull_request"},
            {"created": "2026-02-02..2026-01-01"},
            {"limit": 0},
            {"created": created},
        ):
            with pytest.raises(ValueError):
                import_actions(registry, client, **OPTIONS, **kwargs)
    assert registry.coverage().scan_pending and not registry.coverage().is_complete


def test_attempt_two_alone_is_partial(tmp_path: Path):
    registry = Registry(EvidenceStore(tmp_path / "ledger.db"), **SCOPE)
    job = Job(
        **SCOPE,
        workflow="123",
        workflow_run_id=12,
        run_attempt=1,
        job_id=51,
        job_name="fd-history:py312:unit",
        matrix="py312",
        shard="unit",
        revision=SHA,
    )
    registry.expect(job)
    receive(registry, job, 1, archive(rows=events(attempt=2)))
    assert registry.coverage().partial == 1 and not registry.coverage().is_complete


def test_storage_limits_leave_the_pytest_history_recorder_intact(tmp_path: Path):
    """Exercise the same report hooks that run after a test but before fixture teardown."""
    path = tmp_path / "recording.db"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--flaky-trail",
            "--flaky-trail-db",
            str(path),
            "--flaky-trail-repo",
            SCOPE["repo"],
            "tests/integration/test_event_storage_limits.py",
            "tests/integration/test_openapi_responses.py",
        ],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    rows, cursor = EvidenceStore(path).page(**SCOPE)
    assert cursor is None
    recorded = attempts_from_events(rows)
    assert recorded and all(attempt.complete for attempt in recorded)
    assert {row.nodeid.split("::")[0] for row in rows} == {
        "tests/integration/test_event_storage_limits.py",
        "tests/integration/test_openapi_responses.py",
    }
