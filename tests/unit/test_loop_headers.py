"""Loop expressions are analyzed as source, without running the test code."""

from textwrap import indent

import pytest

from flakydetector.application import AnalyzeService
from flakydetector.reporting.baseline import policy_exit


def analyze(body, *, asynchronous=False):
    source = (
        "import asyncio, httpx\n"
        "from unittest.mock import patch\n"
        + ("async " if asynchronous else "")
        + "def test_request():\n"
        + indent(body, "    ")
        + "\n"
    )
    report = AnalyzeService().analyze({"test_request.py": source})
    assert report.status == "ok"
    return report


@pytest.mark.parametrize(
    ("client", "header"),
    [
        ("Client", "while c.get('/').is_success"),
        ("Client", "for n in c.get('/').json()"),
        ("AsyncClient", "while (await c.get('/')).is_success"),
        ("AsyncClient", "for n in (await c.get('/')).json()"),
        ("AsyncClient", "async for n in (await c.get('/')).aiter_lines()"),
    ],
)
@pytest.mark.parametrize("mocked", [False, True])
def test_loop_input_respects_the_client_transport(client, header, mocked):
    options = "transport=httpx.MockTransport(handler)" if mocked else ""
    report = analyze(
        f"c=httpx.{client}({options})\n{header}: break", asynchronous=client == "AsyncClient"
    )
    assert policy_exit(report, fail_on="high") == int(not mocked)
    assert [f.rule_id for f in report.findings] == ([] if mocked else ["FD-NET-002"])


@pytest.mark.parametrize(
    "body",
    [
        "if False:\n    while c.get('/'): break",
        "while False: c.get('/')",
        "return\nfor row in c.get('/').json(): pass",
        "while False and c.get('/'): break",
        "while not (True or c.get('/')): break",
        "for row in list(c.get('/').json() if False else []): pass",
        "while True or c.get('/'): break",
        "for row in c.get('/').json() if False else []: pass",
        "for i in rows:\n    break\n    while c.get('/'): pass",
        "for i in rows:\n    continue\n    for row in c.get('/').json(): pass",
    ],
)
def test_unreachable_calls_in_loops_are_silent(body):
    assert not analyze("c=httpx.Client()\n" + body).findings


def test_patch_applies_only_at_the_loop_lookup_site():
    report = analyze(
        "c=httpx.Client()\n"
        "original=c.get\n"
        "with patch('httpx.Client.get'):\n"
        "    while c.get('/'): break\n"
        "    for row in original('/').json(): pass\n"
        "for row in c.get('/').json(): pass"
    )
    assert [(f.rule_id, f.location.line_start) for f in report.findings] == [
        ("FD-NET-002", 8),
        ("FD-NET-002", 9),
    ]


def test_nested_loop_headers_body_and_else_have_one_finding_per_call():
    report = analyze(
        "c = httpx.Client()\n"
        "while enabled and c.get('/ready').is_success:\n"
        "    for row in c.get('/rows').json():\n"
        "        c.post('/row', json=row)\n"
        "else:\n"
        "    c.get('/idle')"
    )
    assert sorted(f.location.line_start for f in report.findings) == [5, 6, 7, 9]
    assert len(report.results[0].patterns) == 4


@pytest.mark.parametrize(
    ("condition", "pending"),
    [
        ("await task", False),
        ("False or await task", False),
        ("check and await task", True),
        ("not (check and await task)", True),
        ("check and ready and await task", True),
        ("(await task) if check else False", True),
    ],
)
def test_only_guaranteed_await_in_a_loop_condition_discharges_the_task(condition, pending):
    report = analyze(
        f"task=asyncio.create_task(work())\nwhile {condition}: break", asynchronous=True
    )
    assert ("FD-ASYNC-003" in {f.rule_id for f in report.findings}) is pending
