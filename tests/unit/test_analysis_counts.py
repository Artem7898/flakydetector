"""Count candidates once, preserving distinctions between types of evidence."""

from flakydetector.application import AnalyzeService


class PositiveModel:
    def predict_single(self, features):
        return True, 0.9


def test_model_only_affects_counts_without_adding_static_findings():
    response = AnalyzeService(classifier=PositiveModel()).analyze(
        {"test_x.py": "def test_x(): pass"}, use_ml=True
    )
    assert response.tests_with_risk == response.tests_with_model_risk == 1
    assert response.tests_with_static_risk == 0
    assert response.results[0].verdict == "risk_detected"
    assert not response.findings
    assert response.results[0].calibrated_probability is None


def test_overlapping_signals_do_not_double_count_and_inconclusive_is_separate():
    src = "import time\ndef test_x(): time.sleep(1)\ndef test_y(unknown): time.sleep(1)"
    response = AnalyzeService(classifier=PositiveModel()).analyze({"test_x.py": src}, use_ml=True)
    assert (
        response.tests_with_risk
        == response.tests_with_static_risk
        == response.tests_with_model_risk
        == 1
    )
    assert response.test_candidates == 2
    assert [r.verdict for r in response.results] == ["risk_detected", "inconclusive"]


def test_log_only_is_not_a_static_or_model_finding():
    response = AnalyzeService().analyze(
        {"test_x.py": "def test_x(): pass"},
        log_content="test_x.py::test_x FAILED - connection refused",
    )
    assert response.tests_with_risk == 1
    assert response.tests_with_static_risk == response.tests_with_model_risk == 0


def test_module_only_does_not_contribute_to_affected_candidates():
    response = AnalyzeService(classifier=PositiveModel()).analyze(
        {"test_x.py": "def helper(): pass"}, use_ml=True
    )
    assert (
        response.tests_with_risk
        == response.tests_with_model_risk
        == response.tests_with_static_risk
        == 0
    )
