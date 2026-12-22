"""A managed HTTP client must only inherit the transport of its own binding."""

from textwrap import indent

import pytest

from flakydetector.application import AnalyzeService
from flakydetector.cli import main


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("httpx.Client().get(url)", 1),
        ("httpx.Client(transport=mock).get(url)", 0),
        ("httpx.Client(transport=httpx.MockTransport(handler)).post(url)", 0),
        ("make_client().get(url)", 0),
        ("httpx.Client().close()", 0),
        ("with httpx.Client() as c: c.get(url)", 1),
        (
            "with httpx.Client(transport=mock) as c: pass\nwith httpx.Client() as c: c.get(url)",
            1,
        ),
        (
            "with httpx.Client(transport=httpx.MockTransport(handler)) as c: pass\n"
            "with httpx.Client() as c: c.get(url)",
            1,
        ),
        ("with httpx.Client(transport=mock) as c: c.get(url)", 0),
        ("with httpx.Client(transport=httpx.MockTransport(handler)) as c: c.get(url)", 0),
        ("c=httpx.Client(); other=c; other.get(url)", 1),
        ("c=httpx.Client(transport=mock); other=c; other.get(url)", 0),
        ("alias=mock; c=httpx.Client(transport=alias); c.get(url)", 0),
        ("mock=object(); c=httpx.Client(transport=mock); c.get(url)", 1),
        ("c=httpx.Client(transport=mock); c=httpx.Client(); c.get(url)", 1),
        ("c=httpx.Client(); other=c; c=httpx.Client(transport=mock); other.get(url)", 1),
        ("c=httpx.Client(); c=object(); c.get(url)", 0),
    ],
)
def test_transport_follows_client_binding(tmp_path, capsys, body, expected):
    path = tmp_path / "test_client.py"
    path.write_text(
        "import httpx\n"
        "url='https://example.invalid'\n"
        "def handler(request): return httpx.Response(200)\n"
        "def test_client():\n"
        "    mock=httpx.MockTransport(handler)\n" + indent(body, "    ") + "\n"
    )
    assert main([str(path)]) == expected
    output = capsys.readouterr().out
    assert "Status: ok" in output
    assert ("FD-NET-002" in output) is bool(expected)


@pytest.mark.parametrize(("constructor", "prefix"), [("Client", ""), ("AsyncClient", "await ")])
@pytest.mark.parametrize(
    ("transport", "detected"),
    [
        ("", True),
        ("transport=mock", False),
        ("transport=httpx.MockTransport(handler)", False),
        ("transport=unknown", True),
    ],
)
def test_inline_constructor_matches_bound_client(constructor, prefix, transport, detected):
    make = f"ClientAlias({transport})"
    call = ".get('https://example.invalid', timeout=1.25)"
    results = []
    for setup, receiver in [("", make), (f"client = {make}\n    ", "client")]:
        source = (
            "import httpx\n"
            f"from httpx import {constructor} as ClientAlias\n"
            "async def test_request():\n"
            "    mock = httpx.MockTransport(handler)\n"
            f"    {setup}{prefix}{receiver}{call}\n"
        )
        report = AnalyzeService().analyze({"test_request.py": source})
        assert report.status == "ok"
        assert [f.rule_id for f in report.findings] == (["FD-NET-002"] if detected else [])
        results.append([p.metadata for p in report.results[0].patterns])
    expected = [
        {"network_call": f"httpx.{constructor}.get", "is_mocked": False, "timeout_seconds": 1.25}
    ]
    assert results[0] == results[1] == (expected if detected else [])
