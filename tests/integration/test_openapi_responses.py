"""Check the documented JSON types against observed API responses."""

import jsonschema
import pytest

from tests.integration.test_event_storage_limits import new_client
from tests.unit.test_product_core import events


@pytest.fixture
def api(tmp_path):
    with new_client(tmp_path / "history.db") as client:
        yield client, client.get("/api/openapi.json").json()


def validate_response(document, path, method, result, expected):
    assert result.status_code == expected
    responses = document["paths"]["/api/v1/" + path][method]["responses"]
    schema = responses[str(expected)]["content"]["application/json"]["schema"]
    assert "$ref" in schema
    validator = jsonschema.Draft202012Validator(
        {"components": document["components"], "allOf": [schema]}
    )
    validator.validate(result.json())


@pytest.mark.parametrize("payload", [{}, {"file_content": "def broken(:"}])
def test_analysis_validation_and_structured_errors_match_openapi(api, payload):
    client, spec = api
    response = client.post("/api/v1/analyze", json=payload)
    validate_response(spec, "analyze", "post", response, 422)
    assert isinstance(response.json()["detail"], dict if payload else str)


def test_replay_and_ingest_contracts_are_explicit(api, monkeypatch):
    from flakydetector.runtime import store

    client, spec = api
    rows = [e.model_dump(mode="json") for e in events()]
    response = client.post("/api/v1/events", json={"events": rows})
    validate_response(spec, "events", "post", response, 200)
    for path in ["events", "monitors", "rollup", "stats/{repo}"]:
        result = client.get("/api/v1/" + path.replace("{repo}", "a/b"), params={"repo": "a/b"})
        validate_response(spec, path, "get", result, 200)
    page = spec["components"]["schemas"]["EventPage"]
    assert set(page["required"]) == {"events", "next_cursor"}
    rows[0]["duration"] += 1
    conflict = client.post("/api/v1/events", json={"events": rows})
    validate_response(spec, "events", "post", conflict, 409)
    with monkeypatch.context() as patch:
        patch.setattr(store, "MAX_EVENT_BYTES", 50)
        too_big = client.post("/api/v1/events", json={"events": rows})
        validate_response(spec, "events", "post", too_big, 413)
        patch.setattr(store, "MAX_EVENT_PAGE_BYTES", 50)
        replay = client.get("/api/v1/monitors", params={"repo": "a/b"})
        validate_response(spec, "monitors", "get", replay, 413)
    disabled = client.get("/api/v1/features/importance")
    validate_response(spec, "features/importance", "get", disabled, 503)
    assert "200" not in spec["paths"]["/api/v1/features/importance"]["get"]["responses"]


def test_route_dependencies_do_not_load_the_app_factory():
    import subprocess
    import sys

    subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            """
import sys
from types import SimpleNamespace
from fastapi import HTTPException
from flakydetector.dashboard.routes import store
from flakydetector.utils.config import Settings

state = SimpleNamespace(context=SimpleNamespace(settings=Settings()))
try:
    store(SimpleNamespace(app=SimpleNamespace(state=state)))
except HTTPException as exc:
    assert exc.status_code == 503
else:
    raise AssertionError("Missing DB should be reported")
assert 'flakydetector.dashboard.main' not in sys.modules
""",
        ],
        check=True,
        timeout=10,
    )
