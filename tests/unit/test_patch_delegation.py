"""Use only local callbacks to check the mock dispatch that the AST rules model."""

from types import SimpleNamespace
from unittest.mock import DEFAULT, patch

import pytest

from flakydetector.application import AnalyzeService
from flakydetector.cli import main


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ("", True),
        (", return_value=None", False),
        (", return_value=DEFAULT", True),
        (", side_effect=None", True),
        (", side_effect=[DEFAULT]", True),
        (", side_effect=[None]", False),
        (", side_effect=lambda *a: DEFAULT", True),
        (", side_effect=lambda *a: 42", False),
        (", side_effect=TimeoutError()", False),
        (", side_effect=TimeoutError", False),
        (", side_effect=[DEFAULT], return_value=0", False),
        (", side_effect=requests.get, return_value=0", True),
        (", side_effect=unknown_handler", True),
        (", **options", True),
    ],
)
@pytest.mark.parametrize("decorator", [False, True])
def test_network_patch_dispatch(options, expected, decorator):
    call = "requests.get('https://example.invalid')"
    code = "import requests\nfrom unittest.mock import DEFAULT, patch as replace\n"
    if decorator:
        code += (
            f"@replace.object(requests, 'get', wraps=requests.get{options})\n"
            f"def test_request(mock_get):\n    {call}\n"
        )
    else:
        code += (
            f"def test_request():\n    with replace('requests.get', wraps=requests.get{options}):\n"
            f"        {call}\n"
        )
    report = AnalyzeService().analyze({"test_request.py": code})
    assert report.status == "ok"
    assert ("FD-NET-001" in {f.rule_id for f in report.findings}) is expected


@pytest.mark.parametrize(
    ("target", "method", "severity", "rule"),
    [("requests", "get", "high", "FD-NET-001"), ("time", "sleep", "medium", "FD-TIME-001")],
)
@pytest.mark.parametrize(("options", "exit_code"), [("", 0), (", wraps={target}.{method}", 1)])
def test_direct_patch_and_wrapping_spy_cli(
    tmp_path, capsys, target, method, severity, rule, options, exit_code
):
    path = tmp_path / "test_probe.py"
    path.write_text(
        f"import {target}\nfrom unittest.mock import patch\n"
        f"@patch('{target}.{method}'{options.format(target=target, method=method)})\n"
        f"def test_probe(spy):\n    {target}.{method}(value)\n"
    )
    assert main([str(path), "--fail-on", severity]) == exit_code
    output = capsys.readouterr().out
    assert "Status: ok" in output
    assert (rule in output) is bool(exit_code)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("with patch.object(time, 'sleep', wraps=time.sleep): time.sleep(1)", {"FD-TIME-001"}),
        ("with patch('time.sleep', wraps=time.sleep, return_value=None): time.sleep(1)", set()),
        ("with patch('time.sleep', side_effect=time.sleep): time.sleep(1)", {"FD-TIME-001"}),
        ("with patch('time.sleep', side_effect=lambda seconds: None): time.sleep(1)", set()),
        ("with patch('time.sleep', wraps=None): time.sleep(1)", set()),
        ("with patch('time.sleep', new=lambda seconds: None): time.sleep(1)", set()),
        ("mocker.patch.object(time, 'sleep', wraps=time.sleep); time.sleep(1)", {"FD-TIME-001"}),
        ("mocker.patch('time.sleep', wraps=time.sleep); time.sleep(1)", {"FD-TIME-001"}),
        (
            "with patch('asyncio.sleep', wraps=asyncio.sleep):\n        while flag: await asyncio.sleep(.1)",
            {"FD-POLL-001", "FD-ASYNC-001"},
        ),
        (
            "with patch('time.time', wraps=time.time):\n        while time.time()<deadline: pass",
            {"FD-TIME-002", "FD-TIME-003"},
        ),
    ],
)
def test_timing_and_polling_retain_delegating_calls(body, expected):
    source = (
        "import asyncio, time\nfrom unittest.mock import patch\n"
        f"async def test_clock():\n    {body}\n"
    )
    report = AnalyzeService().analyze({"test_clock.py": source})
    assert report.status == "ok"
    assert {f.rule_id for f in report.findings} == expected


def test_mock_dispatch_order_on_local_object():
    calls = []
    local = SimpleNamespace(get=lambda key: calls.append(key))
    for key, kwargs in [
        ("spy", {}),
        ("stub", {"return_value": None}),
        ("default", {"return_value": DEFAULT}),
        ("effect", {"side_effect": [None]}),
        ("fallback", {"side_effect": [DEFAULT]}),
        ("fallback_stub", {"side_effect": [DEFAULT], "return_value": 0}),
        ("direct", {"side_effect": local.get, "return_value": 0}),
    ]:
        with patch.object(local, "get", wraps=local.get, **kwargs):
            local.get(key)
    assert calls == ["spy", "default", "fallback", "direct"]


def test_keyword_targets_and_inner_patch_override():
    code = """import time
from unittest.mock import patch
original = time.sleep

@patch.object(target=time, attribute="sleep")
def test_wait(mock_sleep):
    time.sleep(1)
    with patch(target="time.sleep", wraps=original):
        time.sleep(2)
    time.sleep(3)
"""
    report = AnalyzeService().analyze({"test_clock.py": code})
    assert report.status == "ok"
    assert [(f.rule_id, f.location.line_start) for f in report.findings] == [("FD-TIME-001", 9)]
