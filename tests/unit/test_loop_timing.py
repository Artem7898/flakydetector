from textwrap import indent

import pytest

from flakydetector.application import AnalyzeService


def detect(body):
    code = (
        "import time, asyncio\nfrom time import time as now\nfrom unittest.mock import patch\nasync def test_x():\n"
        + indent(body, "    ")
    )
    analysis = AnalyzeService().analyze({"test_x.py": code})
    assert analysis.status == "ok"
    return {f.rule_id for f in analysis.findings}


@pytest.mark.parametrize(
    "body",
    [
        "await asyncio.sleep(delay=0)",
        "while ready: await asyncio.sleep(0)",
        "while False: time.sleep(1)",
        "while ready:\n    if False: time.sleep(1)",
        "with patch('time.sleep'):\n    while ready: time.sleep(1)",
        "with patch('asyncio.sleep'):\n    for i in rows: await asyncio.sleep(1)",
        "for x in rows: pass\nelse: time.sleep(1)",
    ],
)
def test_only_reachable_waits_in_loop_bodies_count_as_polling(body):
    ids = detect(body)
    assert "FD-POLL-001" not in ids
    if "else:" not in body:
        assert ids.isdisjoint({"FD-TIME-001", "FD-ASYNC-001"})


@pytest.mark.parametrize(
    "body",
    [
        "while ready: time.sleep(1)",
        "for i in rows: await asyncio.sleep(delay=1)",
        "async for i in rows: await asyncio.sleep(.2)",
        "if flag: monkeypatch.setattr('time.sleep', stub)\nwhile ready: time.sleep(1)",
    ],
)
def test_positive_loop_timing(body):
    assert "FD-POLL-001" in detect(body)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("while time.time() < deadline: pass", True),
        ("while now() - start <= timeout: pass", True),
        ("while running and time.time_ns() < deadline: pass", True),
        ("while time.monotonic() < deadline: pass", False),
        ("while ready: print(time.time())", False),
        ("while ready: pass\nelse: print(time.time())", False),
        ("with patch('time.time'):\n    while time.time() < deadline: pass", False),
    ],
)
def test_wall_clock_deadline(body, expected):
    assert ("FD-TIME-003" in detect(body)) is expected
