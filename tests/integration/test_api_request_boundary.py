"""Browser preflight and bounded request-body admission."""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.responses import Response
from starlette.types import Message, Receive, Scope, Send

from flakydetector.dashboard.main import BodyLimitMiddleware, create_app
from flakydetector.utils.config import Settings

ORIGIN = "https://dashboard.example.test"
PREFLIGHT_HEADERS = {
    "Origin": ORIGIN,
    "Access-Control-Request-Method": "POST",
    "Access-Control-Request-Headers": "authorization, content-type",
}


def test_allowed_preflight_does_not_authorize_the_actual_request(tmp_path):
    token = "request-boundary-test-token-only"
    settings = Settings(
        profile="shared",
        allow_remote=True,
        api_token=token,
        cors_origins=(ORIGIN,),
        evidence_db=tmp_path / "events.db",
    )
    with TestClient(create_app(settings)) as client:
        preflight = client.options("/api/v1/events", headers=PREFLIGHT_HEADERS)
        assert preflight.status_code == 200
        assert preflight.headers["access-control-allow-origin"] == ORIGIN
        assert "Authorization" in preflight.headers["access-control-allow-headers"]
        assert preflight.headers["cache-control"] == "no-store"

        rejected = client.options(
            "/api/v1/events", headers={**PREFLIGHT_HEADERS, "Origin": "https://other.example.test"}
        )
        assert rejected.status_code == 400
        assert "access-control-allow-origin" not in rejected.headers
        assert client.options("/api/v1/events").status_code == 401

        headers = {"Origin": ORIGIN}
        assert (
            client.post("/api/v1/events", headers=headers, json={"events": []}).status_code == 401
        )
        accepted = client.post(
            "/api/v1/events",
            headers={**headers, "Authorization": f"Bearer {token}"},
            json={"events": []},
        )
        assert accepted.status_code == 200
        assert accepted.json() == {"added": 0, "duplicates": 0}


@pytest.mark.parametrize(
    ("base_url", "peer", "status"),
    [
        ("http://other.example.test", "127.0.0.1", 400),
        ("http://127.0.0.1", "192.0.2.4", 403),
    ],
)
def test_local_network_policy_applies_to_preflight(base_url, peer, status):
    with TestClient(create_app(), client=(peer, 1234), base_url=base_url) as client:
        response = client.options(
            "/api/v1/events",
            headers={**PREFLIGHT_HEADERS, "Origin": "http://127.0.0.1:3000"},
        )
    assert response.status_code == status
    assert "access-control-allow-origin" not in response.headers


async def request_status(middleware: BodyLimitMiddleware, method: str, receive: Receive) -> int:
    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    await middleware({"type": "http", "method": method}, receive, send)
    return next(message["status"] for message in sent if message["type"] == "http.response.start")


async def no_read() -> Message:
    pytest.fail("The request body should not be read")


def body_chunks(*chunks: bytes) -> Receive:
    remaining = iter(enumerate(chunks, start=1))

    async def receive() -> Message:
        index, chunk = next(remaining)
        return {"type": "http.request", "body": chunk, "more_body": index < len(chunks)}

    return receive


async def test_body_slot_covers_downstream_handling_and_leaves_health_available():
    started, release = asyncio.Event(), asyncio.Event()

    async def downstream(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["method"] == "POST":
            assert (await receive())["body"] == b"abcd"
            started.set()
            await release.wait()
        await Response(status_code=204)(scope, receive, send)

    middleware = BodyLimitMiddleware(downstream, max_bytes=4, max_in_flight=1)
    first = asyncio.create_task(request_status(middleware, "POST", body_chunks(b"ab", b"cd")))
    try:
        await asyncio.wait_for(started.wait(), 1)
        assert await request_status(middleware, "POST", no_read) == 503
        assert await request_status(middleware, "GET", no_read) == 204
    finally:
        release.set()
        assert await first == 204
    assert await request_status(middleware, "POST", body_chunks(b"abcd")) == 204


async def test_body_deadline_and_size_rejections_release_the_slot():
    async def downstream(scope: Scope, receive: Receive, send: Send) -> None:
        assert (await receive())["body"] == b"abcd"
        await Response(status_code=204)(scope, receive, send)

    async def stalled() -> Message:
        return await asyncio.Future()

    middleware = BodyLimitMiddleware(downstream, max_bytes=4, max_in_flight=1, timeout_seconds=0.02)
    assert await request_status(middleware, "POST", stalled) == 408
    assert await request_status(middleware, "POST", body_chunks(b"ab", b"cde")) == 413
    assert await request_status(middleware, "POST", body_chunks(b"abcd")) == 204
