"""A replacement suppresses the network finding only when it dominates a call."""

from textwrap import indent

import pytest

from flakydetector.analyzer.ast_analyzer import ASTAnalyzer


@pytest.mark.parametrize(
    ("body", "reported"),
    [
        ("with patch.object(requests, 'get'): requests.get(url)", False),
        ("with patch.object(requests, dynamic): requests.get(url)", True),
        ("with context: requests.get(url)", True),
        ("with patch('requests.get'):\n    from requests import get\n    get(url)", True),
        ("monkeypatch.setattr(requests, 'get', fake)\nrequests.get(url)", False),
        ("monkeypatch.setattr('requests.get', fake) if flag else None\nrequests.get(url)", True),
        ("monkeypatch.setattr('requests.get', fake) if True else None\nrequests.get(url)", False),
        ("mocker.patch('requests.get')\nrequests.get(url)", False),
        (
            "match state:\n    case 'enabled' if ok: mocker.patch('requests.get')\n    case _: pass\nrequests.get(url)",
            True,
        ),
        ("try: work()\nexcept* ValueError: mocker.patch('requests.get')\nrequests.get(url)", True),
        ("if flag: return\nelse: mocker.patch('requests.get')\nrequests.get(url)", False),
        ("if True: return\nrequests.get(url)", False),
        ("if flag: return\nelse: pass\nrequests.get(url)", True),
        ("mocker.patch('requests.get')\nmocker.stopall()\nrequests.get(url)", True),
        ("with patch('requests.get') as fake: pass\nrequests.get(url)", True),
        ("flag and mocker.patch('requests.get')\nrequests.get(url)", True),
    ],
)
def test_mock_reachability(body, reported):
    src = (
        "import requests\nfrom unittest.mock import patch\ndef test_req(monkeypatch, mocker):\n"
        + indent(body, "    ")
    )
    analysis = ASTAnalyzer().analyze_source(src, "test_req.py")
    assert analysis.ok
    assert (
        any(p.pattern_type == "network_call" and p.confidence >= 0.5 for p in analysis.patterns)
        is reported
    )


def test_module_setup_does_not_count_as_a_call_in_the_test():
    src = "import requests\nurl=make_url()\ndef test_x(): requests.get(url)"
    analysis = ASTAnalyzer().analyze_source(src, "test_x.py")
    assert analysis.ok
    assert [p.location.function_name for p in analysis.patterns] == ["test_x"]
