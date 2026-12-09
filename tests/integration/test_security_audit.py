"""Regression checks for the authentication and lifecycle boundaries."""

import hashlib
import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from flakydetector.dashboard.main import create_app
from flakydetector.utils.config import Settings

TOKENS = ("example-first-credential-tests-only", "example-second-credential-tests-only")


def test_source_grant_is_specific_to_authenticated_credential(tmp_path):
    credentials = tmp_path / "credentials.json"
    credentials.write_text(
        json.dumps(
            [
                {
                    "subject": "reviewer",
                    "sha256": hashlib.sha256(token.encode()).hexdigest(),
                    "workspaces": ["local"],
                    "scopes": ["analyze", "findings:read", "source:read", "export"],
                }
                for token in TOKENS
            ]
        )
    )
    settings = Settings(
        profile="shared", allow_remote=True, credentials_file=credentials, source_mode="redacted"
    )
    first, second = [{"Authorization": f"Bearer {token}"} for token in TOKENS]
    with TestClient(create_app(settings)) as client:
        analysis = client.post(
            "/api/v1/analyze?include_source=true",
            headers=first,
            json={"file_path": "test_sample.py", "file_content": "def test_sample():\n    pass\n"},
        )
        assert analysis.status_code == 200
        assert analysis.json()["source_grant"]
        payload = {"analysis": analysis.json(), "include_source": True, "confirm_source": True}
        assert client.post("/api/v1/export", headers=second, json=payload).status_code == 403
        assert client.post("/api/v1/export", headers=first, json=payload).status_code == 200


def test_operator_token_cannot_shadow_a_scoped_grant(tmp_path):
    token = TOKENS[0]
    credentials = tmp_path / "credentials.json"
    credentials.write_text(
        json.dumps(
            [
                {
                    "subject": "recorder",
                    "sha256": hashlib.sha256(token.encode()).hexdigest(),
                    "workspaces": ["local"],
                    "scopes": ["events:write"],
                }
            ]
        )
    )
    options = Settings(api_token=token, credentials_file=credentials)
    assert token not in repr(options)
    with pytest.raises(ValueError, match="must differ from every scoped credential"):
        create_app(options)


def test_lifecycle_writer_cannot_attest_independent_review(tmp_path):
    settings = Settings(evidence_db=tmp_path / "evidence.db")
    event = {
        "event_id": "review-1",
        "repo": "owner/project",
        "finding_id": "a" * 64,
        "kind": "review_true_positive",
        "at": datetime.now(UTC).isoformat(),
        "independent_review": True,
    }
    with TestClient(
        create_app(settings), client=("127.0.0.1", 1234), base_url="http://localhost"
    ) as client:
        accepted = client.post("/api/v1/lifecycle", json=event)
        assert accepted.status_code == 403
        event["independent_review"] = False
        recorded = client.post("/api/v1/lifecycle", json=event)
        assert recorded.status_code == 200
        assert recorded.json() == {"added": True}
