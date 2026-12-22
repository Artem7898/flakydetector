from textwrap import indent

import pytest

from flakydetector.application import AnalyzeService


def findings(body):
    source = (
        "import pytest\nfrom pytest import approx\nshared={'a','b'}\ndef test_order():\n"
        + indent(body, "    ")
    )
    response = AnalyzeService().analyze({"test_order.py": source})
    assert response.status == "ok"
    return {f.rule_id for f in response.findings}


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("s={1,2}; s=[1,2]\nfor i in s: pass", False),
        ("for i in {'a','b'}: pass", True),
        ("for i in set('ab'): pass", True),
        ("for i in shared: pass", True),
        ("shared=[1,2]\nfor i in shared: pass", False),
        ("for i in sorted(shared): pass", False),
        ("s:set={1,2}; other=s\nfor i in other: pass", True),
        ("s={1,2}; s |= {3}\nfor i in s: pass", True),
    ],
)
def test_iteration_after_rebinding(body, expected):
    assert ("FD-ORDER-001" in findings(body)) is expected


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("s={1,2}; assert list(s) == [1,2]", True),
        ("assert len(list({1,2})) == 2", False),
        ("assert sorted(list({1,2})) == [1,2]", False),
        ("assert list(shared)[0]=='a'", True),
        ("s={1,2}; s=[1,2]; assert list(s)==[1,2]", False),
        ("assert list({k for k in shared})[0]=='a'", True),
        ("assert list({1:2})[0]==1", False),
    ],
)
def test_order_sensitive_assertions(body, expected):
    assert ("FD-ORDER-002" in findings(body)) is expected


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("assert pytest.approx(value) == 0.1", False),
        ("assert 0.1 != approx(value)", False),
        ("assert 0.1 == value", True),
        ("assert approx(value) == 0.1 == other", True),
        ("assert 0.1 < value == other", False),
    ],
)
def test_exact_comparison_operands(body, expected):
    assert ("FD-PRECISION-001" in findings(body)) is expected
