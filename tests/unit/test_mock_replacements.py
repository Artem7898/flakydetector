"""Exercise replacement and delegation with source text only."""

from textwrap import indent

import pytest

from flakydetector.application import AnalyzeService


def findings(body, *, before="", decorator=""):
    source = (
        "import httpx, time, requests\n"
        "from httpx import Client as Imported, MockTransport as Transport\n"
        "from unittest.mock import patch, Mock, MagicMock, AsyncMock, DEFAULT\n"
        "from requests import get as imported_get\n"
        "url = 'https://example.invalid'\n"
        "original = requests.get\n"
        f"{before}\n{decorator}\n"
        f"async def test_probe({'spy' if decorator else ''}):\n"
        f"{indent(body, '    ')}\n"
    )
    report = AnalyzeService().analyze({"test_replacement.py": source})
    assert report.status == "ok"
    return [f.rule_id for f in report.findings]


@pytest.mark.parametrize(
    ("kwargs", "risk"),
    [
        ("new=DEFAULT", False),
        ("new=DEFAULT, wraps=requests.get", True),
        ("new=MagicMock()", False),
        ("new=Mock(return_value=None)", False),
        ("new=MagicMock(wraps=requests.get)", True),
        ("new=MagicMock(side_effect=requests.get)", True),
        ("new=Mock(wraps=requests.get, return_value=None)", False),
        ("new_callable=MagicMock", False),
        ("new_callable=MagicMock, wraps=requests.get", True),
        ("new_callable=make_mock", True),
        ("side_effect=Mock(return_value=None)", False),
        ("side_effect=Mock(wraps=requests.get)", True),
        ("side_effect=lambda *a: (original(*a), None)", True),
        ("new=lambda *a: {'value': original(*a)}", True),
        ("side_effect=lambda *a: (42, None)", False),
    ],
)
def test_explicit_replacement_dispatch(kwargs, risk):
    assert findings(f"with patch.object(requests, 'get', {kwargs}): requests.get(url)") == (
        ["FD-NET-001"] if risk else []
    )


@pytest.mark.parametrize(
    ("body", "risk"),
    [
        ("with patch('httpx.Client'): httpx.Client().get(url)", False),
        ("with patch('httpx.Client.get'): httpx.Client().get(url)", False),
        ("with patch.object(httpx.Client, 'get'): Imported().get(url)", False),
        ("with patch('httpx.Client.get'): httpx.Client().post(url)", True),
        ("with patch('httpx.Client', wraps=httpx.Client): httpx.Client().get(url)", True),
        ("with patch('httpx.Client', return_value=MagicMock()): httpx.Client().get(url)", False),
        (
            "with patch('httpx.Client', return_value=Mock(wraps=httpx.Client())): httpx.Client().get(url)",
            True,
        ),
        ("with patch('httpx.Client', side_effect=[httpx.Client()]): httpx.Client().get(url)", True),
        ("with patch('httpx.Client', return_value=httpx.Client()): httpx.Client().get(url)", True),
        (
            "with patch('httpx.Client', return_value=httpx.Client(transport=Transport(handler))): httpx.Client().get(url)",
            False,
        ),
        ("with patch('httpx.Client.get', wraps=httpx.Client.get): httpx.Client().get(url)", True),
        ("with patch('httpx.Client'): Imported().get(url)", True),
        ("C = httpx.Client\nwith patch('httpx.Client'): C().get(url)", True),
        ("c=httpx.Client()\nwith patch('httpx.Client'): c.get(url)", True),
        ("c=httpx.Client()\nwith patch('httpx.Client.get'): c.get(url)", False),
        ("c=httpx.Client()\nget=c.get\nwith patch('httpx.Client.get'): get(url)", True),
        ("with patch('httpx.Client'): c=httpx.Client()\nc.get(url)", False),
        ("with patch('httpx.Client.get'): c=httpx.Client()\nc.get(url)", True),
        (
            "with patch('httpx.AsyncClient.get', new=AsyncMock()): await httpx.AsyncClient().get(url)",
            False,
        ),
        ("mocker.patch('httpx.Client.get')\nhttpx.Client().get(url)", False),
        ("mocker.patch('httpx.Client.get', return_value=httpx.Client().get(url))", True),
        ("mocker.patch('httpx.Client.get')\nmocker.stopall()\nhttpx.Client().get(url)", True),
    ],
)
def test_http_client_replacements_follow_lookup_site(body, risk):
    assert findings(body) == (["FD-NET-002"] if risk else [])


def test_decorator_controls_client_method_and_preserves_imported_alias():
    assert findings("httpx.Client().get(url)", decorator="@patch('httpx.Client.get')") == []
    assert findings("imported_get(url)", decorator="@patch('requests.get')") == ["FD-NET-001"]
    assert findings(
        "Saved().get(url)", before="Saved=httpx.Client", decorator="@patch('httpx.Client')"
    ) == ["FD-NET-002"]


def test_default_injects_the_decorated_mock_and_preserves_dispatch():
    assert findings("time.sleep(1)", decorator="@patch('time.sleep', new=DEFAULT)") == []
    assert findings(
        "time.sleep(1)", decorator="@patch('time.sleep', new=DEFAULT, wraps=time.sleep)"
    ) == ["FD-TIME-001"]


def test_call_used_to_build_the_patch_precedes_installation():
    assert findings(
        "with patch('requests.get', return_value=requests.get(url)): requests.get(url)"
    ) == ["FD-NET-001"]
