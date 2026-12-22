import ast
import json
from dataclasses import replace

import pytest

from flakydetector.application import AnalyzeService
from flakydetector.reporting.baseline import compare, create_baseline, policy_exit
from flakydetector.reporting.sarif import to_sarif
from flakydetector.rules import CallRule

RULE = CallRule(
    id="CUSTOM-QUEUE",
    title="Shared queue",
    matches=lambda c: isinstance(c.func, ast.Name) and c.func.id == "drain",
)
FILES = {
    "test_a.py": """
raise AssertionError("never executed")
def helper(): drain()
class TestJobs:
    async def test_queue(self):
        def nested(): drain()
        x = 'é'; drain("private_value")
"""
}


def test_scoped_plugin_identity_projection_and_no_execution():
    plain = AnalyzeService().analyze(FILES)
    service = AnalyzeService(custom_rules=[RULE])
    report = service.analyze(FILES)
    assert plain.findings == () and report.request_fingerprint != plain.request_fingerprint
    assert report.tests_with_risk == 1 and policy_exit(report, fail_on="medium") == 1
    (finding,) = report.findings
    assert finding.test_nodeids == ("test_a.py::TestJobs::test_queue",)
    assert finding.location.column_start == 18
    assert finding.rule_id == RULE.id
    sarif = to_sarif(report)
    assert "private_value" not in json.dumps(sarif)
    assert "helpUri" not in sarif["runs"][0]["tool"]["driver"]["rules"][0]
    assert service.analyze({"test_b.py": "def test_b(:"}).status == "error"
    assert service.analyze({"test_b.py": "def test_b(): pass"}).findings == ()
    assert AnalyzeService().analyze(FILES).findings == ()
    with pytest.raises(ValueError, match="ML"):
        service.analyze(FILES, use_ml=True)


def test_local_rules_must_match_baseline_even_with_no_findings():
    sources = {"test_b.py": "def test_b(): pass"}
    baseline = create_baseline(
        AnalyzeService(custom_rules=[RULE]).analyze(sources),
        revision="abc1234",
        accepted_by="team",
        scope=".",
    )
    for rules in [[], [replace(RULE, version="1.1.0")]]:
        with pytest.raises(ValueError, match="migration"):
            compare(
                AnalyzeService(custom_rules=rules).analyze(sources),
                baseline,
                expected_revision="abc1234",
                scope=".",
            )
    with pytest.raises(ValueError, match="Duplicate"):
        AnalyzeService(custom_rules=[RULE, RULE])


@pytest.mark.parametrize(
    "changes", [{"id": "FD-NET-001"}, {"version": "current"}, {"title": "bad\nline"}]
)
def test_invalid_custom_metadata(changes):
    with pytest.raises(ValueError):
        replace(RULE, **changes)


def test_baseline_checks_version_of_each_custom_finding():
    service = AnalyzeService(custom_rules=[RULE])
    current = service.analyze(FILES)
    baseline = create_baseline(current, revision="abc1234", scope=".", accepted_by="reviewer")
    compared, _ = compare(current, baseline, expected_revision="abc1234", scope=".")
    assert compared.findings[0].baseline_state == "existing"
    expired = baseline.findings[0].model_copy(update={"rule_version": "0.9.0"})
    with pytest.raises(ValueError, match="migration"):
        compare(
            current,
            baseline.model_copy(update={"findings": (expired,)}),
            expected_revision="abc1234",
            scope=".",
        )
