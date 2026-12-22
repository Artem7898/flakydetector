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
    for rule_id, score in report["by_rule"].items():
        positives = sum(case.expected_static_risk for case in cases if case.rule_id == rule_id)
        negatives = sum(not case.expected_static_risk for case in cases if case.rule_id == rule_id)
        assert min(positives, negatives) >= 2
        assert (score["tp"], score["fp"], score["fn"], score["tn"]) == (positives, 0, 0, negatives)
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


def test_published_catalog_and_measurements_match_the_evaluator():
    docs = Path(__file__).parents[2] / "docs"
    catalog = (docs / "RULES.md").read_text()
    for rule in RULES.values():
        assert f"### {rule.id}\n\n{rule.title} (v{rule.version})." in catalog
    page = (docs / "RULE_METRICS.md").read_text()
    report = evaluate_corpus(audit_controls(), independent=False)
    assert report["dataset_hash"] in page
    assert report["ruleset_version"] in page
    for rule_id, score in report["by_rule"].items():
        matrix = "/".join(str(score[key]) for key in ("tp", "fp", "fn", "tn"))
        row = next(line for line in page.splitlines() if line.startswith(f"| {rule_id} |"))
        assert row.endswith(f"| {matrix} | {score['precision']:.2f} | {score['recall']:.2f} |")
