"""A managed HTTP client must only inherit the transport of its own binding."""

from textwrap import indent

import pytest

from flakydetector.cli import main


@pytest.mark.parametrize(
    ("body", "expected"),
    [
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
