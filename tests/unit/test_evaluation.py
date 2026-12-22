"""Protocol checks. All ballots and model outcomes in this test module are synthetic."""

import hashlib
import json
import sys
from datetime import date
from pathlib import Path

import pytest

from flakydetector.application import AnalyzeService
from flakydetector.classifier import calibration
from flakydetector.classifier.catboost_model import FlakyClassifier, ModelUnavailable
from flakydetector.classifier.probability import fit_mapping
from flakydetector.intelligence import evaluation as ev
from tests.unit.test_product_core import events

NODE = "test_x.py::test_x"
BASE = "c" * 40
FIRST_PARTY = Path(__file__).parents[1] / "corpus" / "first_party_unreviewed.jsonl"


def snap(body="time.sleep(1)", repo="a/b", split="test", name="test_x.py"):
    text = f"import time\ndef test_x(): {body}\n"
    day = date(2026, 10, 11) if split == "test" else date(2026, 10, 10)
    return ev.Snapshot(
        repository=repo,
        revision=BASE,
        source=text,
        path=name,
        source_sha256=hashlib.sha256(text.encode()).hexdigest(),
        permission="Synthetic",
        selection="Unit test only",
        split=split,
        start=day,
        end=day,
    )


def votes(case, rules=("FD-TIME-001",)):
    return [
        ev.Review(case_id=case.identity, reviewer=name, note="Synthetic fixture", rules=rules)
        for name in ("test-a", "test-b")
    ]


def test_real_files_are_unlabeled_and_pinned():
    cases = ev.read_rows(FIRST_PARTY, ev.Snapshot)
    assert len(cases) == 3
    ev.check_splits(cases)
    for case in cases:
        assert case.revision == "9be99f4c515c97c097b2373ba2ee7c2b4815f489"
        assert case.repository == "Artem7898/flakydetector" and case.permission.startswith("MIT")
        assert case.templates()
    with pytest.raises(ValueError, match="snapshot IDs"):
        ev.rule_report(cases, [])


def test_adjudication_and_clustered_counts_include_unrequested_false_positives():
    one = snap()
    two = snap("time.sleep(2);time.time()", repo="b/c")
    unresolved = snap("pass", repo="c/d")
    yes, no = votes(one)
    no = no.model_copy(update={"rules": frozenset()})
    third = yes.model_copy(update={"reviewer": "test-c"})
    for bad in (
        [yes, yes],
        [yes, no],
        [yes, yes.model_copy(update={"reviewer": "TEST-A"})],
        [yes, votes(one)[1], third],
    ):
        with pytest.raises(ValueError):
            ev.adjudicate([one], bad)
    result = ev.rule_report(
        [one, two, unresolved], [yes, no, third, *votes(two), *votes(unresolved, None)]
    )
    assert result["overall"]["tp"] == 2
    assert result["overall"]["fp"] == 1
    assert result["by_rule"]["FD-TIME-002"]["fp"] == 1
    assert result["by_repository"]["a/b"]["precision"] == 1
    assert result["cluster_95"]["recall"] == [1, 1]
    assert result["coverage"] == pytest.approx(2 / 3)
    assert result["excluded"] == {unresolved.identity: "unknown"}
    with pytest.raises(ValueError, match="reason"):
        ev.adjudicate([one], [yes.model_copy(update={"note": " "})])
    with pytest.raises(ValueError, match="Unknown"):
        votes(one, ["FD-FAKE"])
    with pytest.raises(ValueError, match="source hash"):
        ev.Snapshot.model_validate({**one.model_dump(), "source": "other"})


def test_unknown_incomplete_temporal_and_template_leakage():
    one = snap("pass", split="train")
    with pytest.raises(ValueError, match="crosses"):
        ev.check_splits([one, snap("pass", repo="different")])
    with pytest.raises(ValueError, match="crosses"):
        ev.check_splits(
            [snap("time.sleep(1)", split="train"), snap("time.sleep(99)", repo="other")]
        )
    with pytest.raises(ValueError, match="window"):
        ev.check_splits([one, snap(repo="other").model_copy(update={"start": one.start})])
    with pytest.raises(ValueError, match="unique"):
        ev.check_splits([one, one])
    with pytest.raises(ValueError, match="held-out"):
        ev.rule_report([one], votes(one))
    text = "def test_x(unknown_fixture): pass\n"
    case = snap().model_copy(
        update={"source": text, "source_sha256": hashlib.sha256(text.encode()).hexdigest()}
    )
    out = ev.rule_report([case], votes(case))
    assert out["coverage"] == 0 and out["overall"]["precision"] is None
    assert out["cluster_95"]["recall"] is None


def runtime(case, outcomes):
    return [
        e.model_copy(update={"source_file_hash": case.source_sha256})
        for i, outcome in enumerate(outcomes)
        for e in events(outcome, run=f"r{i}", invocation=f"i{i}")
    ]


def test_observe_only_terminal_first_attempts_of_distinct_comparable_runs():
    case = snap()
    rows = runtime(case, ["failed"] * 5)
    retry = events(attempt=2, run="r0", invocation="i0")
    result = ev.observe(case, NODE, rows + retry, votes(case))
    assert result.record.observation == "observed_fail" and result.record.runs_total == 5
    with pytest.raises(ValueError, match="five"):
        ev.observe(case, NODE, rows[3:] + retry, votes(case))
    with pytest.raises(ValueError, match="Unresolved"):
        ev.observe(case, NODE, rows, votes(case, None))
    with pytest.raises(ValueError, match="Incomparable"):
        ev.observe(case, NODE, rows + events(run="other"), votes(case))
    mismatched = [e.model_copy(update={"run_id": "r1"}) for e in rows[0:3]] + rows[3:]
    with pytest.raises(ValueError, match="identity"):
        ev.observe(case, NODE, mismatched, votes(case))


def invoke(monkeypatch, entry, *args):
    monkeypatch.setattr(sys, "argv", ["test", *map(str, args)])
    entry()


def test_export_ballots_manual_input_import_and_first_outcomes(tmp_path, monkeypatch):
    case = snap()
    (tmp_path / case.path).write_text(case.source)
    path = tmp_path / "cases.jsonl"
    invoke(
        monkeypatch,
        ev.main,
        "--output",
        path,
        "export",
        "--path",
        case.path,
        "--root",
        tmp_path,
        "--revision",
        BASE,
        "--repository",
        case.repository,
        "--selection",
        case.selection,
        "--permission",
        case.permission,
        "--start",
        case.start,
        "--end",
        case.end,
        "--split",
        "test",
    )
    assert ev.read_rows(path, ev.Snapshot) == [case]
    reviews = []
    for reviewer in ("test-a", "test-b"):
        file = tmp_path / reviewer
        invoke(
            monkeypatch,
            ev.main,
            "--output",
            file,
            "ballot",
            "--cases",
            path,
            "--reviewer",
            reviewer,
        )
        sheet = json.loads(file.read_text())
        assert sheet["rules"] is None and sheet["note"] == ""
        file.write_text(json.dumps({**sheet, "rules": ["FD-TIME-001"], "note": "synthetic"}))
        reviews.extend(["--review", file])
    report = tmp_path / "report"
    invoke(monkeypatch, ev.main, "--output", report, "score", "--cases", path, *reviews)
    assert json.loads(report.read_text())["overall"]["tp"] == 1
    stream = tmp_path / "events"
    ev.write_rows(stream, runtime(case, ["passed"] * 4 + ["failed"]))
    observed = tmp_path / "outcomes"
    invoke(
        monkeypatch,
        ev.main,
        "--output",
        observed,
        "observe",
        "--cases",
        path,
        *reviews,
        "--nodeid",
        NODE,
        "--events",
        stream,
    )
    assert ev.read_rows(observed, ev.Observation)[0].record.label == 1
    with pytest.raises(SystemExit):
        invoke(monkeypatch, ev.main, "--output", report, "score", "--cases", path, *reviews[:2])


def sample(repo, split, i, label):
    body = f"check.unique_{repo}_{i}()" + ("; time.sleep(1)" if label else "")
    case = snap(body, repo=repo, split=split, name=f"test_{i}.py")
    base = snap()
    synthetic = ev.observe(
        base, NODE, runtime(base, ["passed"] * 4 + ["failed" if label else "passed"]), votes(base)
    )
    record = synthetic.record.model_copy(
        update={"repo": repo, "source_code": case.source, "nodeid": case.path + "::test_x"}
    )
    record = record.model_copy(update={"snapshot_sha256": record.snapshot_fingerprint()})
    return ev.Observation(
        case=case, record=record, run_ids=synthetic.run_ids, reviewers=synthetic.reviewers
    )


def test_calibration_rejects_small_degenerate_and_disjoint_failures(tmp_path):
    for labels, scores in [
        ([0, 1], [0.1, 0.9]),
        ([0, 1] * 20, [0.5] * 40),
        ([0, 1] * 20, [0.1, 1.1] * 20),
    ]:
        with pytest.raises(ValueError):
            fit_mapping(labels, scores)
    mapping = fit_mapping([0, 1] * 20, [0.1, 0.9] * 20)
    with pytest.raises(ValueError):
        mapping.transform(-1)
    assert calibration.summarize([0, 0], [0.3, 0.2], 0.5)["average_precision"] is None
    with pytest.raises(ValueError, match="Both outcomes"):
        calibration.partitions([sample("one", "train", 0, 1)])
    file = tmp_path / "development"
    ev.write_rows(file, [sample("one", "test", 0, 1)])
    with pytest.raises(ValueError, match="holdout"):
        calibration.train(file, tmp_path / "candidate", 0.7)
    ev.write_rows(file, [sample("one", "train", i, i) for i in (0, 1)])
    with pytest.raises(ValueError, match="validation"):
        calibration.train(file, tmp_path / "candidate", 0.7)


def test_calibrated_model_is_inert_until_explicit_review(tmp_path, monkeypatch, capsys):
    # Artificially separable internal fixtures exercise serialization. No deployment artifacts leave tmp_path.
    study, holdout, candidate, report, output = [
        tmp_path / n for n in ("study", "holdout", "candidate.cbm", "report", "approved.cbm")
    ]
    ev.write_rows(
        study,
        [
            sample(split, split, i, i % 2)
            for split, n in (("train", 40), ("validation", 8), ("calibration", 200))
            for i in range(n)
        ],
    )
    ev.write_rows(
        holdout, [sample(repo, "test", i, i % 2) for repo in ("late1", "late2") for i in range(20)]
    )
    original = calibration.train

    def tiny(data, model, threshold):
        return original(data, model, threshold, iterations=12)

    monkeypatch.setattr(calibration, "train", tiny)
    invoke(
        monkeypatch,
        calibration.main,
        "train",
        "--candidate",
        candidate,
        "--study",
        study,
        "--threshold",
        0.5,
    )
    assert json.loads(capsys.readouterr().out)["calibrated"] is False
    with pytest.raises(ModelUnavailable):
        FlakyClassifier().load_model(candidate)
    with pytest.raises(ValueError, match="new candidate"):
        tiny(study, candidate, 0.5)
    with pytest.raises(ValueError, match="Wrong candidate"):
        calibration.assess(holdout, candidate, holdout)
    with pytest.raises(ValueError, match="later"):
        calibration.assess(study, candidate, study)
    invoke(
        monkeypatch,
        calibration.main,
        "evaluate",
        "--candidate",
        candidate,
        "--study",
        study,
        "--holdout",
        holdout,
        "--report",
        report,
    )
    result = json.loads(capsys.readouterr().out)
    assert result["eligible"]
    measured = json.loads(report.read_text())
    assert set(measured["overall"]) == {"calibrated", "raw", "constant", "rule", "tree"}
    assert len(measured["by_repository"]) == 2
    diagram = report.with_suffix(".svg").read_text()
    assert "<circle" in diagram and "late1" in diagram and "late2" in diagram
    rejected = calibration.Assessment.model_validate(measured)
    rejected.overall["calibrated"]["precision"] = 0.7
    assert not rejected.eligible
    ignored = tmp_path / "rejected"
    ignored.write_text(rejected.model_dump_json())
    with pytest.raises(ValueError, match="gate"):
        calibration.approve(candidate, ignored, output, calibration.checksum(ignored), "reviewer")
    with pytest.raises(ValueError, match="gate"):
        calibration.approve(candidate, report, output, "0" * 64, "reviewer")
    invoke(
        monkeypatch,
        calibration.main,
        "approve",
        "--candidate",
        candidate,
        "--report",
        report,
        "--approve-report-sha256",
        result["sha256"],
        "--reviewer",
        "test-reviewer",
        "--output",
        output,
    )
    loaded = FlakyClassifier()
    loaded.load_model(output)
    assert loaded.threshold == 0.5
    analysis = AnalyzeService(classifier=loaded).analyze({"test_x.py": snap().source}, use_ml=True)
    test = analysis.results[0]
    assert 0 < test.calibrated_probability < 1
    assert test.model_score != test.calibrated_probability
    with pytest.raises(ValueError, match="overwrite"):
        calibration.approve(candidate, report, output, result["sha256"], "test-reviewer")
    meta = calibration.sidecar(output)
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "threshold": 0.81}))
    with pytest.raises(ModelUnavailable, match="approval"):
        loaded.load_model(output)


def test_ci_observation_collapses_shards_and_excludes_reruns(tmp_path):
    from flakydetector.ci_integration.registry import Job, Registry
    from flakydetector.runtime.store import EvidenceStore

    db = tmp_path / "jobs.db"
    case = snap()
    registry = Registry(EvidenceStore(db), "local", case.repository)

    def group(run, job_id=1, attempt=1, outcome="passed"):
        job = Job(
            repo=case.repository,
            workflow="ci",
            workflow_run_id=run,
            run_attempt=attempt,
            job_id=job_id,
            job_name="suite",
            shard=str(job_id),
            matrix="unit",
            revision=BASE,
        )
        rows = [
            e.model_copy(update={"source_file_hash": case.source_sha256})
            for e in events(outcome, run=job.run_id)
        ]
        registry.expect(job)
        registry.reserve(job, job.run_id, len(rows), "pytest-session")
        registry.store.ingest(rows, workspace=job.workspace)
        registry.seal(job, job_id, "complete")
        return rows

    groups = [e for i in range(1, 5) for e in group(i)]
    rows = groups + group(1, 2) + group(2, 3, attempt=2, outcome="failed")
    with pytest.raises(ValueError, match="registry"):
        ev.observe(case, NODE, rows, votes(case))
    with pytest.raises(ValueError, match="five"):
        ev.observe(case, NODE, rows, votes(case), registry=db)
    rows += group(5)
    result = ev.observe(case, NODE, rows, votes(case), registry=db)
    assert result.record.ignored == 2 and result.record.passed == 5 and result.record.failed == 0
    assert set(result.run_ids) == {f"github:ci:{i}" for i in range(1, 6)}
    with pytest.raises(ValueError, match="Conflicting"):
        ev.observe(case, NODE, rows + group(5, 2, outcome="failed"), votes(case), registry=db)
    with pytest.raises(ValueError, match="Unregistered"):
        ev.observe(case, NODE, runtime(case, ["failed"]), votes(case), registry=db)


def test_export_checks_git_snapshot_and_preserves_syntax_failures(tmp_path, monkeypatch):
    case = snap("pass")
    broken = snap("if")
    assert broken.templates() == set()
    assert ev.rule_report([broken], votes(broken))["excluded"] == {broken.identity: "incomplete"}
    (tmp_path / ".git").mkdir()
    (tmp_path / case.path).write_text(case.source)
    output = tmp_path / "snapshot"
    args = (
        "--output",
        output,
        "export",
        "--root",
        tmp_path,
        "--path",
        case.path,
        "--repository",
        case.repository,
        "--revision",
        case.revision,
        "--selection",
        case.selection,
        "--permission",
        case.permission,
        "--start",
        case.start,
        "--end",
        case.end,
        "--split",
        "test",
    )
    monkeypatch.setattr(ev.subprocess, "check_output", lambda *args, **kwargs: b"wrong source")
    with pytest.raises(SystemExit):
        invoke(monkeypatch, ev.main, *args)
    assert not output.exists()
    monkeypatch.setattr(ev.subprocess, "check_output", lambda *args, **kwargs: case.source.encode())
    invoke(monkeypatch, ev.main, *args)
    assert ev.read_rows(output, ev.Snapshot) == [case]
