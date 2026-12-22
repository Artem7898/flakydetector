"""Export and reload synthetic reviewed evidence without running a training job."""

from __future__ import annotations

import json

import pytest

from flakydetector.dataset.benchmark import prepare_samples
from flakydetector.dataset.records import DatasetRecord, export_records, write_dataset
from flakydetector.pytest_flaky_trail.storage import TrailStorage
from flakydetector.utils.provenance import source_fingerprint


def export_reviewed(root, attempts=5, minimum=5):
    (root / "test_a.py").write_text("def test_a(value): assert value\n")
    (root / "conftest.py").write_text("import pytest\n@pytest.fixture\ndef value(): return True\n")
    tree = source_fingerprint(root)
    store = TrailStorage(root / "runs.db")
    for i in range(attempts):
        store.save_trail(
            store.start_run(repo_name="sample/project"),
            "test_a.py::test_a",
            "failed" if i == 0 else "passed",
            0.1,
            None,
            source_hash=tree,
            environment_hash="b" * 64,
            provenance_version=4,
        )
    output = root / "snapshot.jsonl"
    write_dataset(export_records(store.db_path, root, min_runs=minimum), output)
    payload = json.loads(output.read_text())
    payload.update(reviewed=True, review_notes="Reviewed execution counts alone")
    assert payload["source_hash"] == tree
    assert payload["min_runs"] == minimum
    return payload


@pytest.mark.parametrize(
    "updates",
    [
        {"source_code": "def test_a(): pass"},
        {"context_sources": {}},
        {"nodeid": "test_a.py::test_a[changed]"},
        {"source_hash": "f" * 64},
        {"environment_hash": "f" * 64},
        {"min_runs": 3},
        {"snapshot_sha256": None},
    ],
)
def test_reloaded_benchmark_rejects_snapshot_drift(tmp_path, updates):
    payload = export_reviewed(tmp_path)
    with pytest.raises(ValueError, match="snapshot"):
        prepare_samples([DatasetRecord.model_validate({**payload, **updates})])


def test_positive_observation_needs_no_invented_root_cause(tmp_path):
    record = DatasetRecord.model_validate(export_reviewed(tmp_path))
    (sample,) = prepare_samples([record])
    assert sample.label == 1
    assert sample.root_causes == ()


def test_benchmark_enforces_its_own_exposure_and_the_export_minimum(tmp_path):
    payload = export_reviewed(tmp_path, attempts=2, minimum=2)
    record = DatasetRecord.model_validate(payload)
    with pytest.raises(ValueError, match="Too few"):
        prepare_samples([record])
    assert len(prepare_samples([record], min_runs=2)) == 1
    with pytest.raises(ValueError, match="At least two"):
        prepare_samples([record], min_runs=1)
    for update in (
        {"min_runs": 5},
        {"passed": 0, "runs_total": 1, "label": 0, "observation": "observed_fail"},
    ):
        short = DatasetRecord.model_validate({**payload, **update})
        with pytest.raises(ValueError, match="Too few"):
            prepare_samples([short], min_runs=2)
