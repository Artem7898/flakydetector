"""Exercise real queue transitions over a file database and in-process HTTP transports."""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx
import pytest

from flakydetector.governance.notification_http import Provider, Uncertain
from flakydetector.governance.notifications import Incident, Outbox, Route, main

SCOPE = {"workspace": "local", "repo": "demo/tests", "owner": "Team review"}
JIRA = Route(
    **SCOPE, service="jira", site="example.atlassian.net", project="OPS", issue_type="10001"
)
SLACK = Route(**SCOPE, service="slack", channel="C12345678")
ONE = Incident(
    **SCOPE, incident_id="f" * 64, version=1, state="recommended", observations=20, failures=3
)
TWO = ONE.model_copy(update={"version": 2, "state": "resolved", "run_id": 12345})
THREE = TWO.model_copy(update={"version": 3, "state": "reopened"})


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "test-slack")
    monkeypatch.setenv("SLACK_READ_TOKEN", "test-reader")
    monkeypatch.setenv("JIRA_EMAIL", "test@example.invalid")
    monkeypatch.setenv("JIRA_API_TOKEN", "test-jira")


@pytest.fixture
def queue(tmp_path):
    return Outbox(tmp_path / "outbox.db")


def peer(route, handler):
    return Provider(route, transport=httpx.MockTransport(handler))


def test_two_targets_keep_single_remote_reference_through_resolution_and_reopen(queue):
    calls = []

    def handle(request):
        payload = json.loads(request.content)
        calls.append((request.method, request.url.path))
        assert ONE.owner not in request.content.decode()
        if request.url.host == "slack.com":
            assert request.headers["Authorization"] == "Bearer test-slack"
            assert payload["channel"] == SLACK.channel
            assert payload["mrkdwn"] is payload["unfurl_links"] is False
            if len(calls) == 1:
                assert "thread_ts" not in payload
            else:
                assert payload["thread_ts"] == "1.002"
                assert "/actions/runs/12345" in payload["text"]
            return httpx.Response(
                200, json={"ok": True, "ts": "1.002" if len(calls) == 1 else "2.003"}
            )
        assert request.url.host == JIRA.site
        assert request.headers["Authorization"].startswith("Basic ")
        if request.method == "POST":
            assert payload["fields"]["labels"] == ["fd-" + ONE.key]
            assert payload["fields"]["project"] == {"key": "OPS"}
            assert payload["fields"]["issuetype"] == {"id": "10001"}
            return httpx.Response(201, json={"key": "OPS-4"})
        assert (
            "resolved" in payload["fields"]["summary"] or "reopened" in payload["fields"]["summary"]
        )
        return httpx.Response(204)

    for incident in (ONE, TWO, THREE):
        for route in (SLACK, JIRA):
            remote = peer(route, handle)
            assert queue.enqueue(incident, route) == "queued"
            assert queue.enqueue(incident, route) == "queued"
            assert queue.deliver(incident, route, remote) == "sent"
            reopened = Outbox(queue.path)
            assert reopened.enqueue(incident, route) == "sent"
            assert reopened.deliver(incident, route, remote) == "sent"
    assert calls == [
        ("POST", "/api/chat.postMessage"),
        ("POST", "/rest/api/3/issue"),
        ("POST", "/api/chat.postMessage"),
        ("PUT", "/rest/api/3/issue/OPS-4"),
        ("POST", "/api/chat.postMessage"),
        ("PUT", "/rest/api/3/issue/OPS-4"),
    ]
    assert [item["reference"] for item in queue.history(SLACK)] == ["1.002"] * 3
    assert [item["version"] for item in queue.history(JIRA)] == [1, 2, 3]


def test_scope_conflicts_and_atomic_rollback(queue):
    with pytest.raises(ValueError, match="Enqueue"):
        queue.deliver(ONE, SLACK, None)
    queue.enqueue(ONE, SLACK)
    with pytest.raises(ValueError, match="Destination changed"):
        queue.enqueue(TWO, SLACK.model_copy(update={"channel": "C12345679"}))
    # Conflict above must roll back the state change as well as the queue row.
    assert queue.enqueue(ONE, SLACK) == "queued"
    with pytest.raises(ValueError, match="conflicting"):
        queue.enqueue(ONE.model_copy(update={"failures": 2}), SLACK)
    queue.enqueue(TWO, JIRA)
    assert queue.deliver(ONE, SLACK, None) == "superseded"
    with pytest.raises(ValueError, match="Stale"):
        queue.enqueue(ONE, SLACK)
    with pytest.raises(ValueError, match="ownership"):
        queue.enqueue(TWO, SLACK.model_copy(update={"owner": "Elsewhere"}))
    with queue.transaction() as db:
        db.execute("""CREATE TRIGGER fail BEFORE INSERT ON notification_outbox
            BEGIN SELECT RAISE(ABORT,'test failure'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        queue.enqueue(THREE, JIRA)
    assert queue.enqueue(TWO, JIRA) == "queued"


@pytest.mark.parametrize("route", [JIRA, SLACK])
def test_timeouts_reconcile_initial_and_follow_up_without_writing_twice(queue, route):
    methods = []

    def handle(request):
        methods.append(request.method)
        if request.method != "GET":
            raise httpx.ReadTimeout("timeout after request")
        if route.service == "jira":
            if len(methods) == 2:
                assert request.url.path.endswith("search/jql")
                assert ONE.key in request.url.params["jql"]
                return httpx.Response(
                    200, json={"issues": [{"key": "OPS-8", "fields": {"summary": ONE.summary}}]}
                )
            assert request.url.path.endswith("issue/OPS-8")
            return httpx.Response(200, json={"key": "OPS-8", "fields": {"summary": TWO.summary}})
        assert request.headers["Authorization"] == "Bearer test-reader"
        if len(methods) == 2:
            assert request.url.path.endswith("conversations.history")
            return httpx.Response(
                200, json={"ok": True, "messages": [{"ts": "1.00", "text": ONE.message}]}
            )
        assert request.url.path.endswith("conversations.replies")
        assert request.url.params["ts"] == "1.00"
        return httpx.Response(
            200, json={"ok": True, "messages": [{"ts": "2.00", "text": TWO.message}]}
        )

    remote = peer(route, handle)
    queue.enqueue(ONE, route)
    assert queue.deliver(ONE, route, remote) == "uncertain"
    queue.enqueue(TWO, route)
    assert queue.deliver(TWO, route, remote) == "reconcile-earlier-version"
    assert queue.deliver(ONE, route, remote) == "sent"
    assert queue.deliver(TWO, route, remote) == "uncertain"
    assert queue.deliver(TWO, route, remote) == "sent"
    assert methods == ["POST", "GET", "PUT" if route == JIRA else "POST", "GET"]


def test_overlapping_workers_do_not_send_twice(queue):
    started, finish = Event(), Event()

    def handle(request):
        if request.method == "POST":
            started.set()
            assert finish.wait(4)
            return httpx.Response(201, json={"key": "OPS-22"})
        return httpx.Response(200, json={"issues": []})

    remote = peer(JIRA, handle)
    queue.enqueue(ONE, JIRA)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(queue.deliver, ONE, JIRA, remote)
        assert started.wait(4)
        assert Outbox(queue.path).deliver(ONE, JIRA, remote) == "uncertain"
        finish.set()
        assert pending.result() == "sent"


def test_ambiguous_outage_requires_explicit_review_and_fresh_confirmation(queue, monkeypatch):
    methods = []

    def handle(request):
        methods.append(request.method)
        if request.method == "POST":
            return httpx.Response(503)
        return httpx.Response(200, json={"ok": True, "messages": []})

    remote = peer(SLACK, handle)
    queue.enqueue(ONE, SLACK)
    assert queue.deliver(ONE, SLACK, remote) == "uncertain"
    with pytest.raises(ValueError, match="long-pending"):
        queue.deliver(ONE, SLACK, remote, confirm_absent=True)
    assert queue.deliver(ONE, SLACK, remote) == "uncertain"
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 310)
    assert queue.deliver(ONE, SLACK, remote, confirm_absent=True) == "reviewed"
    assert methods == ["POST", "GET", "GET"]
    assert queue.history(SLACK)[0]["status"] == "queued"
    monkeypatch.setattr(time, "time", lambda: now + 86401)
    assert queue.deliver(ONE, SLACK, remote) == "expired"
    assert methods == ["POST", "GET", "GET"]


@pytest.mark.parametrize(
    ("route", "code", "body", "expected"),
    [
        (JIRA, 429, {}, "rejected"),
        (SLACK, 200, {"ok": False}, "rejected"),
        (SLACK, 200, {"ok": True}, "uncertain"),
        (SLACK, 200, {}, "uncertain"),
        (JIRA, 201, {"key": "OTHER-1"}, "uncertain"),
        (JIRA, 200, {}, "uncertain"),
        (JIRA, 503, {}, "uncertain"),
    ],
)
def test_remote_errors_do_not_acknowledge_or_advance_pending_version(
    queue, route, code, body, expected
):
    remote = peer(route, lambda request: httpx.Response(code, json=body))
    queue.enqueue(ONE, route)
    assert queue.deliver(ONE, route, remote) == expected
    assert queue.history(route)[0]["reference"] is None
    assert queue.deliver(ONE, route, remote) == expected


@pytest.mark.parametrize(
    ("route", "reference", "body"),
    [
        (JIRA, "OPS-1", {"key": "OPS-2", "fields": {"summary": ONE.summary}}),
        (JIRA, None, {"issues": [{"key": "OPS-1", "fields": {"summary": "other"}}]}),
        (SLACK, None, {"ok": False}),
        (SLACK, None, {"ok": True, "messages": [{"ts": "1", "text": ONE.message}] * 2}),
    ],
)
def test_stale_or_ambiguous_remote_matches_block_writes(route, reference, body):
    remote = peer(route, lambda request: httpx.Response(200, json=body))
    with pytest.raises(Uncertain):
        remote.lookup(ONE, reference)


@pytest.mark.parametrize(
    "update",
    [
        {"source": "source"},
        {"traceback": "log"},
        {"failures": 21},
        {"version": True},
        {"run_id": -1},
        {"owner": "\t"},
        {"owner": "   "},
        {"state": "free text"},
    ],
)
def test_reject_non_allowlisted_incident_fields(update):
    with pytest.raises(ValueError):
        Incident.model_validate(ONE.model_dump() | update)


def test_routes_and_no_credentials(monkeypatch):
    for route, update in [
        (SLACK, {"channel": None}),
        (JIRA, {"channel": "C123456"}),
        (JIRA, {"site": "example.invalid"}),
    ]:
        with pytest.raises(ValueError):
            Route.model_validate(route.model_dump() | update)
    monkeypatch.delenv("SLACK_BOT_TOKEN")
    with pytest.raises(ValueError):
        Provider(SLACK)


def test_cli_preview_confirmation_enqueue_and_explicit_delivery(tmp_path, monkeypatch, capsys):
    event = tmp_path / "event.json"
    route = tmp_path / "route.json"
    db = tmp_path / "db"
    event.write_text(ONE.model_dump_json())
    route.write_text(SLACK.model_dump_json())

    def invoke(cmd, *args):
        monkeypatch.setattr(sys, "argv", ["notifications", cmd, "--route", str(route), *args])
        return main()

    incident = ["--incident", str(event)]
    queue = ["--db", str(db)]
    with pytest.raises(SystemExit):
        invoke("preview")
    assert invoke("preview", *incident) == 0
    preview = json.loads(capsys.readouterr().out)
    assert not db.exists()
    assert preview["message"] == ONE.message
    assert "test-slack" not in json.dumps(preview)
    with pytest.raises(SystemExit):
        invoke("enqueue", *incident)
    with pytest.raises(SystemExit):
        invoke("enqueue", *incident, *queue, "--confirm", "wrong")
    confirmed = [*incident, *queue, "--confirm", preview["confirm"]]
    assert not db.exists() and invoke("enqueue", *confirmed) == 0
    monkeypatch.setattr(
        "flakydetector.governance.notification_http.Provider",
        lambda route: peer(
            route, lambda request: httpx.Response(200, json={"ok": True, "ts": "1.001"})
        ),
    )
    assert invoke("deliver", *confirmed) == 0
    capsys.readouterr()
    assert invoke("history", *queue) == 0
    assert json.loads(capsys.readouterr().out)[0]["status"] == "sent"
    event.write_text('{"source": "not permitted"}')
    with pytest.raises(SystemExit):
        invoke("preview", *incident)
    assert "not permitted" not in capsys.readouterr().err
