"""A study may only consume a complete export of the selected CI registry snapshot."""

from datetime import timedelta

import pytest

from flakydetector.ci_integration.artifacts import receive
from flakydetector.ci_integration.registry import Job, Registry
from flakydetector.intelligence import evaluation as ev
from flakydetector.runtime.cli import main as evidence
from flakydetector.runtime.models import ExecutionEvent
from flakydetector.runtime.store import EvidenceStore
from tests.integration.test_ci_history import SCOPE, SHA, archive
from tests.unit.test_evaluation import NODE, snap, votes
from tests.unit.test_product_core import NOW, events


def add_job(registry, run):
    job = Job(
        **SCOPE,
        workflow="31",
        workflow_run_id=run,
        run_attempt=1,
        job_id=run,
        job_name="fd-history:py312:unit",
        matrix="py312",
        shard="unit",
        revision=SHA,
    )
    registry.expect(job)
    start = NOW + timedelta(minutes=run - 1)
    other = events(node="test_other.py::test_other", invocation="neighbor", when=start)
    target = events("failed" if run == 1 else "passed", when=start + timedelta(seconds=5))
    rows = other + [e.model_copy(update={"source_file_hash": snap().source_sha256}) for e in target]
    receive(registry, job, run, archive(run=run, rows=rows, pytest_exit=int(run == 1)))


@pytest.fixture
def study(tmp_path):
    registry = Registry(EvidenceStore(tmp_path / "ci.db"), **SCOPE)
    for run in range(1, 6):
        add_job(registry, run)
    assert registry.coverage().is_complete
    return registry


def export(registry):
    path = registry.store.path.with_suffix(".jsonl")
    assert (
        evidence(
            [
                "--db",
                str(registry.store.path),
                "--repo",
                SCOPE["repo"],
                "export",
                "--output",
                str(path),
            ]
        )
        == 0
    )
    return ev.read_rows(path, ExecutionEvent)


def observe(registry, rows):
    case = snap()
    return ev.observe(case, NODE, rows, votes(case), registry=registry.store.path)


def prune(registry, seconds):
    return registry.store.prune(
        **SCOPE, older_than=NOW + timedelta(seconds=seconds), now=NOW + timedelta(days=1)
    )


def test_complete_export_ignores_other_scopes_and_preserves_population(study):
    Registry(study.store, "other", SCOPE["repo"]).begin("pending")
    Registry(study.store, SCOPE["workspace"], "other/repo").begin("pending")
    observed = observe(study, export(study)[::-1])
    assert (observed.record.runs_total, observed.record.passed, observed.record.failed) == (5, 4, 1)
    assert observed.record.observation == "observed_flaky"


@pytest.mark.parametrize("which", ["neighbor", "stale", "pending"])
def test_incomplete_registry_refuses_a_label(study, which):
    rows = export(study)
    if which == "pending":
        study.begin("unfinished")
        assert study.coverage().scan_pending
    elif which == "stale":
        assert prune(study, 10) == 6
        assert study.coverage().unavailable == 1
    else:
        # Only setup of the adjacent test was lost. All target phases survive.
        assert prune(study, 1) == 1
        rows = export(study)
        assert study.coverage().partial == 1
        assert sum(e.nodeid == NODE for e in rows) == 15
    with pytest.raises(ValueError, match="Incomplete CI"):
        observe(study, rows)


@pytest.mark.parametrize(
    "which", ["replacement", "missing", "extra", "duplicate", "new_job", "outcome", "foreign_scope"]
)
def test_complete_registry_still_requires_matching_export(study, which):
    rows = export(study)
    if which == "replacement":
        rows[0] = rows[0].model_copy(update={"event_id": "same-count-different-id"})
    elif which == "missing":
        rows.pop(0)
    elif which == "extra":
        rows.append(rows[0].model_copy(update={"event_id": "extra"}))
    elif which == "duplicate":
        rows.append(rows[0])
    elif which == "new_job":
        add_job(study, 6)
    elif which == "foreign_scope":
        rows[0] = rows[0].model_copy(update={"workspace": "other"})
    else:
        assert rows[4].nodeid == NODE and rows[4].outcome == "failed"
        rows[4] = rows[4].model_copy(update={"outcome": "passed"})
    assert study.coverage().is_complete
    with pytest.raises(ValueError, match="export|Unregistered"):
        observe(study, rows)


def test_concurrent_retention_does_not_mix_snapshots(study, monkeypatch):
    rows = export(study)
    original = ev.ci_run_ids

    def after_read(db, **kwargs):
        result = original(db, **kwargs)
        assert prune(study, 1) == 1
        return result

    with monkeypatch.context() as patch:
        patch.setattr(ev, "ci_run_ids", after_read)
        assert observe(study, rows).record.runs_total == 5
    with pytest.raises(ValueError, match="Incomplete CI"):
        observe(study, rows)
