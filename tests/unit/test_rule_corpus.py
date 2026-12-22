import hashlib
from pathlib import Path

from flakydetector.intelligence.corpus import CorpusCase, evaluate_corpus
from flakydetector.reporting.catalog import RULES


def audit_controls():
    path = Path(__file__).parents[1] / "corpus" / "audit_controls.jsonl"
    return [CorpusCase.model_validate_json(line) for line in path.read_text().splitlines()]


def test_every_builtin_rule_has_paired_audit_controls():
    cases = audit_controls()
    report = evaluate_corpus(cases, independent=False)
    assert report["independent_review_attested"] is False
    assert report["analysis_coverage"] == 1.0
    assert set(report["by_rule"]) == {r.id for r in RULES.values()}
    mismatches = [row["case_id"] for row in report["results"] if row["expected"] != row["detected"]]
    assert not mismatches
    for score in report["by_rule"].values():
        assert (score["tp"], score["fp"], score["fn"], score["tn"]) == (2, 0, 0, 2)
        assert score["precision"] == score["recall"] == 1.0


def test_training_rows_excluded_and_denominators_explicit():
    pos, _, neg, _ = audit_controls()[:4]
    test_false_positive = pos.model_copy(update={"expected_static_risk": False})
    training = neg.model_copy(update={"split": "train"})
    score = evaluate_corpus([training, test_false_positive], independent=False)["by_rule"][
        pos.rule_id
    ]
    assert score["fp"] == 1 and score["tn"] == 0
    assert score["precision"] == 0 and score["recall"] is None
    score = evaluate_corpus(
        [neg.model_copy(update={"expected_static_risk": True})], independent=False
    )["by_rule"][neg.rule_id]
    assert score["fn"] == 1
    assert score["precision"] is None and score["recall"] == 0


def test_incomplete_case_withholds_accuracy_for_affected_rule():
    pos, _, neg, _ = audit_controls()[:4]
    broken = "def broken(:"
    partial = neg.model_copy(
        update={"source": broken, "source_hash": hashlib.sha256(broken.encode()).hexdigest()}
    )
    report = evaluate_corpus([pos, partial], independent=False)
    score = report["by_rule"][pos.rule_id]
    assert score["analysis_coverage"] == 0.5
    assert score["precision"] is score["recall"] is None
    assert report["precision"] is report["recall"] is None
