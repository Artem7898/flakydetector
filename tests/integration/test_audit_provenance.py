"""F03/F06/F12: real isolated pytest sessions and storage/export contracts."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
from contextlib import closing

import pytest

from flakydetector.dataset.records import export_records
from flakydetector.pytest_flaky_trail.plugin import Recorder
from flakydetector.pytest_flaky_trail.storage import TrailStorage
from flakydetector.utils.provenance import source_fingerprint
from tests.integration.test_execution_evidence import run_pytest

WARNING_TEST = (
    'import warnings\ndef test_warning():\n    warnings.warn("audit", DeprecationWarning)\n'
)


@pytest.mark.parametrize("mode", ["cli", "setup.cfg", "tox.ini", "pytest.ini"])
def test_f03_different_warning_policies_never_form_observed_flaky(tmp_path, mode):
    (tmp_path / "test_case.py").write_text(WARNING_TEST)
    for policy in ["ignore", "ignore", "error", "error"]:
        extra = []
        if mode == "cli":
            extra = ["-o", f"filterwarnings={policy}"]
        else:
            section = "tool:pytest" if mode == "setup.cfg" else "pytest"
            (tmp_path / mode).write_text(f"[{section}]\nfilterwarnings = {policy}\n")
        run_pytest(tmp_path, *extra)
    with closing(sqlite3.connect(tmp_path / "trails.db")) as conn:
        groups = conn.execute(
            "SELECT environment_hash,COUNT(DISTINCT outcome),COUNT(*) FROM test_trails GROUP BY environment_hash"
        ).fetchall()
        assert len(groups) == 2 and all(row[1:] == (1, 2) for row in groups)
        contexts = conn.execute("SELECT snapshot_json FROM execution_contexts").fetchall()
        assert len(contexts) == 4
        assert all(
            json.loads(row[0])["collection_order"] == ["test_case.py::test_warning"]
            for row in contexts
        )
    records = list(export_records(tmp_path / "trails.db", tmp_path, min_runs=2))
    assert {record.observation for record in records} == {"observed_pass", "observed_fail"}
    assert all(record.label == 0 and record.provenance_version == 4 for record in records)


def test_f03_migrated_old_hashes_remain_inconclusive(tmp_path):
    (tmp_path / "test_case.py").write_text("def test_case(): pass\n")
    storage = TrailStorage(tmp_path / "trails.db")
    for outcome in ["passed", "failed"]:
        run = storage.start_run(repo_name="legacy")
        storage.save_trail(
            run,
            "test_case.py::test_case",
            outcome,
            0,
            None,
            source_hash=source_fingerprint(tmp_path),
            environment_hash="old-env",
        )
    (record,) = export_records(storage.db_path, tmp_path, min_runs=2)
    assert record.observation == "inconclusive" and record.label is None
    assert record.provenance_version == 0


def test_f06_empty_xfail_reasons_and_teardown_real_pytest(tmp_path):
    (tmp_path / "test_case.py").write_text("""import pytest
@pytest.mark.xfail
def test_expected(): assert False
@pytest.mark.xfail
def test_unexpected(): pass
@pytest.mark.xfail(strict=True)
def test_unexpected_strict(): pass
@pytest.fixture
def setup_expected(): pytest.xfail()
def test_setup(setup_expected): pass
@pytest.fixture
def teardown_expected():
    yield
    pytest.xfail()
def test_teardown(teardown_expected): pass
""")
    run_pytest(tmp_path)
    with closing(sqlite3.connect(tmp_path / "trails.db")) as conn:
        values = dict(conn.execute("SELECT nodeid,outcome FROM test_trails"))
    assert values == {
        "test_case.py::test_expected": "xfailed",
        "test_case.py::test_unexpected": "xpassed",
        "test_case.py::test_unexpected_strict": "xpassed",
        "test_case.py::test_setup": "xfailed",
        "test_case.py::test_teardown": "xfailed",
    }
    assert all(
        r.label is None and r.ignored == 1
        for r in export_records(tmp_path / "trails.db", tmp_path, min_runs=2)
    )


@pytest.mark.parametrize(
    ("reason", "expected"),
    [("AssertionError: retry evidence", "failed"), ("[XPASS(strict)] unexpected", "xpassed")],
)
def test_f12_rewritten_rerun_report_keeps_longrepr(tmp_path, reason, expected):
    storage = TrailStorage(tmp_path / "trails.db")
    recorder = Recorder(
        storage=storage,
        run_id=storage.start_run(),
        source_hash="s",
        environment_hash="e",
        worker_id="main",
        provenance_version=3,
    )
    for phase in ["setup", "call", "teardown"]:
        report = pytest.TestReport(
            nodeid="test_case.py::test_retry",
            location=("test_case.py", 1, "test_retry"),
            keywords={},
            outcome="failed" if phase == "call" else "passed",
            longrepr=reason if phase == "call" else None,
            when=phase,
            duration=0.01,
        )
        if phase == "call":
            report.outcome = "rerun"  # The plugin's documented mutation before logreport.
        recorder.pytest_runtest_logreport(report)
    with storage.connection() as conn:
        outcome, trace = conn.execute("SELECT outcome,traceback FROM test_trails").fetchone()
        assert outcome == expected and reason in trace
        assert (
            conn.execute("SELECT outcome FROM phase_reports WHERE phase='call'").fetchone()[0]
            == "rerun"
        )


@pytest.mark.skipif(
    importlib.util.find_spec("pytest_rerunfailures") is None,
    reason="real retry integration requires pytest-rerunfailures",
)
def test_f12_real_retry_plugin_preserves_all_attempts_and_exported_tracebacks(tmp_path):
    (tmp_path / "test_case.py").write_text("""import pytest
COUNTER = 0
@pytest.mark.flaky(reruns=2)
def test_retry():
    global COUNTER
    COUNTER += 1
    assert COUNTER >= 3, "retained-failure"
""")
    run_pytest(tmp_path, "-p", "pytest_rerunfailures")
    with closing(sqlite3.connect(tmp_path / "trails.db")) as conn:
        rows = conn.execute(
            "SELECT attempt,outcome,traceback FROM test_trails ORDER BY attempt"
        ).fetchall()
    assert [row[1] for row in rows] == ["failed", "failed", "passed"]
    assert all("retained-failure" in row[2] for row in rows[:2])
    (record,) = export_records(tmp_path / "trails.db", tmp_path, min_runs=2)
    assert record.observation == "observed_flaky" and record.sample_tracebacks


def test_seeded_attempts_never_pool_into_a_reviewable_flaky_label(tmp_path):
    from flakydetector.dataset.benchmark import prepare_samples

    (tmp_path / "test_case.py").write_text("""import random
def test_case(pytestconfig):
    seed = int(pytestconfig.getoption("flaky_trail_seed_id"))
    assert random.Random(seed).random() > 0.5
""")
    for seed in (1, 2, 1, 2, 1):
        result = run_pytest(tmp_path, "--flaky-trail-seed-id", str(seed))
        assert result.returncode == int(seed == 1)
    rows = list(export_records(tmp_path / "trails.db", tmp_path))
    assert {(r.passed, r.failed) for r in rows} == {(2, 0), (0, 3)}
    assert len({r.environment_hash for r in rows}) == 2
    for row in rows:
        assert row.observation == "inconclusive" and row.label is None
        with pytest.raises(ValueError, match="reviewed label"):
            prepare_samples([row.model_copy(update={"reviewed": True, "review_notes": "checked"})])


def test_old_v3_records_cannot_be_promoted_by_review_alone(tmp_path):
    from flakydetector.dataset.benchmark import prepare_samples

    (tmp_path / "test_case.py").write_text("def test_case(): pass\n")
    ledger = TrailStorage(tmp_path / "trails.db")
    for outcome in ("passed", "failed", "passed", "failed", "passed"):
        ledger.save_trail(
            ledger.start_run(repo_name="legacy"),
            "test_case.py::test_case",
            outcome,
            0,
            None,
            source_hash=source_fingerprint(tmp_path),
            environment_hash="legacy-env",
            provenance_version=3,
        )
    (row,) = export_records(ledger.db_path, tmp_path)
    assert row.provenance_version == 3
    assert row.observation == "inconclusive" and row.label is None
    # Simulate a previously reviewed JSONL export with a matching snapshot.
    old = row.model_copy(
        update={
            "observation": "observed_flaky",
            "label": 1,
            "reviewed": True,
            "review_notes": "old review",
        }
    )
    assert old.snapshot_sha256 == old.snapshot_fingerprint()
    with pytest.raises(ValueError, match="provenance"):
        prepare_samples([old])
