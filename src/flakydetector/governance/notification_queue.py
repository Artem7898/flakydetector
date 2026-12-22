"""Scoped incident state and durable outbox for explicitly reviewed deliveries."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections.abc import Generator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Literal, Protocol, Self

from pydantic import Field, field_validator, model_validator

from flakydetector.models.domain import ValueModel
from flakydetector.utils.database import connect_private_database


class Ownership(ValueModel):
    workspace: str = Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")
    repo: str = Field(pattern=r"^[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+$", max_length=256)
    owner: str = Field(min_length=1, max_length=200)

    @field_validator("owner")
    @classmethod
    def owner_name(cls, value: str) -> str:
        if not value.strip() or not value.isprintable():
            raise ValueError("A printable owner is required")
        return value.strip()


class Incident(Ownership):
    """Allowlist for quarantine recommendations. Never accept arbitrary message text."""

    incident_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    version: int = Field(strict=True, ge=1, le=2**63 - 1)
    state: Literal["recommended", "active", "resolved", "reopened"]
    observations: int = Field(strict=True, ge=0, le=2**63 - 1)
    failures: int = Field(strict=True, ge=0)
    run_id: int | None = Field(default=None, strict=True, gt=0, le=2**63 - 1)

    @model_validator(mode="after")
    def valid_counts(self) -> Self:
        if self.failures > self.observations:
            raise ValueError("Failures exceed observations")
        return self

    @property
    def key(self) -> str:
        scope = [self.workspace, self.repo, self.incident_id]
        return hashlib.sha256(json.dumps(scope).encode()).hexdigest()

    @property
    def summary(self) -> str:
        return f"FlakyDetector {self.state} [fd-{self.key}-v{self.version}]"

    @property
    def message(self) -> str:
        url = f"https://github.com/{self.repo}"
        if self.run_id is not None:
            url += f"/actions/runs/{self.run_id}"
        return f"{self.summary}\nFirst-attempt failures: {self.failures}/{self.observations}\n{url}"


class Route(Ownership):
    service: Literal["jira", "slack"]
    project: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{1,30}$")
    site: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,62}\.atlassian\.net$")
    issue_type: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,18}$")
    channel: str | None = Field(default=None, pattern=r"^[CG][A-Z0-9]{5,40}$")

    @model_validator(mode="after")
    def one_destination(self) -> Self:
        jira = (self.site, self.project, self.issue_type)
        if self.service == "slack":
            if any(jira) or not self.channel:
                raise ValueError("Expected just a Slack channel ID")
        elif not all(jira) or self.channel:
            raise ValueError("Expected just a Jira Cloud site, project and issue type ID")
        return self

    def preview(self, incident: Incident) -> dict[str, str]:
        if (self.workspace, self.repo, self.owner) != (
            incident.workspace,
            incident.repo,
            incident.owner,
        ):
            raise ValueError("Route does not match incident ownership")
        material = self.model_dump_json() + incident.model_dump_json()
        return {
            "service": self.service,
            "destination": self.channel or f"{self.site}/{self.project}/{self.issue_type}",
            "message": incident.message,
            "confirm": hashlib.sha256(material.encode()).hexdigest(),
        }


class Remote(Protocol):
    def write(self, incident: Incident, reference: str | None) -> str: ...
    def lookup(self, incident: Incident, reference: str | None) -> str | None: ...


class Rejected(Exception):
    """Provider explicitly declined the write. A fresh, explicit attempt is possible."""


class Uncertain(Exception):
    """No definitive acknowledgement. Never repeat the write on this basis."""


class Outbox:
    """SQLite transactions are short and never hold locks across HTTP calls."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS notification_incidents(
                key TEXT PRIMARY KEY, version INTEGER NOT NULL, event TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS notification_outbox(
                key TEXT NOT NULL, service TEXT NOT NULL, version INTEGER NOT NULL,
                route TEXT NOT NULL, event TEXT NOT NULL, created INTEGER NOT NULL,
                status TEXT NOT NULL, reference TEXT, attempt_at INTEGER,
                PRIMARY KEY(key,service,version))""")

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection]:
        with closing(connect_private_database(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def enqueue(self, incident: Incident, route: Route) -> str:
        route.preview(incident)
        key, event, version = incident.key, incident.model_dump_json(), incident.version
        with self.transaction() as db:
            latest = db.execute(
                "SELECT version,event FROM notification_incidents WHERE key=?", (key,)
            ).fetchone()
            if latest and (version < latest[0] or (version == latest[0] and event != latest[1])):
                raise ValueError("Stale or conflicting incident version")
            db.execute(
                """INSERT INTO notification_incidents VALUES(?,?,?)
                ON CONFLICT(key) DO UPDATE SET version=excluded.version,event=excluded.event""",
                (key, version, event),
            )
            scope = key, route.service
            previous = db.execute(
                """SELECT route,status,version FROM notification_outbox
                WHERE key=? AND service=? ORDER BY version DESC LIMIT 1""",
                scope,
            ).fetchone()
            # A destination change needs manual reconciliation, never a second issue.
            if previous and previous[0] != route.model_dump_json():
                raise ValueError("Destination changed")
            if previous and previous[2] == version:
                return previous[1]
            db.execute(
                """UPDATE notification_outbox SET status='superseded'
                WHERE key=? AND version<? AND status='queued'""",
                (key, version),
            )
            db.execute(
                """INSERT INTO notification_outbox
                VALUES(?,?,?,?,?,?,'queued',NULL,NULL)""",
                (*scope, version, route.model_dump_json(), event, int(time.time())),
            )
            return "queued"

    def deliver(
        self, incident: Incident, route: Route, remote: Remote, *, confirm_absent: bool = False
    ) -> str:
        route.preview(incident)
        scope = (incident.key, route.service)
        row = (*scope, incident.version, route.model_dump_json(), incident.model_dump_json())
        with self.transaction() as db:
            match = db.execute(
                """SELECT status,created,attempt_at FROM notification_outbox
                WHERE key=? AND service=? AND version=? AND route=? AND event=?""",
                row,
            ).fetchone()
            if not match:
                raise ValueError("Enqueue this exact incident and route first")
            status, created, attempted = match
            if status in {"sent", "superseded"}:
                return status
            if db.execute(
                """SELECT 1 FROM notification_outbox WHERE key=? AND service=?
                AND version<? AND status='uncertain'""",
                row[:3],
            ).fetchone():
                return "reconcile-earlier-version"
            last = db.execute(
                """SELECT reference FROM notification_outbox
                WHERE key=? AND service=? AND status='sent' ORDER BY version DESC LIMIT 1""",
                scope,
            ).fetchone()
            reference = last[0] if last else None
            if confirm_absent and (status != "uncertain" or time.time() - attempted < 300):
                raise ValueError("Review only long-pending uncertain deliveries")
            if status == "queued":
                if time.time() - created >= 86400:
                    return "expired"
                # A crash after this commit leaves only the read-only reconciliation path.
                db.execute(
                    """UPDATE notification_outbox SET status='uncertain',attempt_at=?
                    WHERE key=? AND service=? AND version=?""",
                    (int(time.time()), *row[:3]),
                )
        try:
            result = (
                remote.lookup(incident, reference)
                if status == "uncertain"
                else remote.write(incident, reference)
            )
        except (Uncertain, Rejected) as exc:
            if status == "uncertain" or isinstance(exc, Uncertain):
                return "uncertain"
            result = None
        if not result:
            if status == "uncertain" and not confirm_absent:
                return "uncertain"
            # A confirmed negative lookup may release the row but never send it.
            with self.transaction() as db:
                db.execute(
                    """UPDATE notification_outbox SET status=CASE
                    WHEN version=(SELECT version FROM notification_incidents WHERE key=?) THEN 'queued'
                    ELSE 'superseded' END WHERE key=? AND service=? AND version=? AND status='uncertain'""",
                    (incident.key, *row[:3]),
                )
            return "reviewed" if confirm_absent else "rejected"
        with self.transaction() as db:
            db.execute(
                """UPDATE notification_outbox SET status='sent',reference=?
                WHERE key=? AND service=? AND version=? AND status='uncertain'""",
                (result, *row[:3]),
            )
        return "sent"

    def history(self, route: Route) -> list[dict[str, object]]:
        with self.transaction() as db:
            db.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in db.execute(
                    """SELECT json_extract(event,'$.incident_id') incident_id,
                version,created,status,reference FROM notification_outbox WHERE route=? ORDER BY created,version""",
                    (route.model_dump_json(),),
                )
            ]
