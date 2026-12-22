"""Workspace-scoped append-only events with idempotency, retention and bounded reads."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Generator, Iterable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

from flakydetector.runtime.models import DailyRollup, ExecutionEvent, RollupPage
from flakydetector.security.privacy import redact
from flakydetector.utils.database import connect_private_database, enable_wal

MAX_EVENT_BYTES = 256 * 1024
MAX_EVENT_PAGE_BYTES = 4_000_000
MAX_EVENT_CURSOR = 2**63 - 1


class EventConflict(ValueError):
    pass


class EventSizeLimit(ValueError):
    pass


def _encode_event(event: ExecutionEvent) -> str:
    # Keep ASCII encoding for stable hashes and byte counts across database versions.
    return json.dumps(event.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))


class EvidenceStore:
    def __init__(self, path: Path, *, retain_tracebacks: bool = True) -> None:
        self.path = path
        self.retain_tracebacks = retain_tracebacks
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            enable_wal(db)
            db.execute(
                "CREATE TABLE IF NOT EXISTS fd_evidence_schema (component TEXT PRIMARY KEY, version INTEGER NOT NULL)",
            )
            row = db.execute(
                "SELECT version FROM fd_evidence_schema WHERE component='events'"
            ).fetchone()
            if row and row[0] != 1:
                raise ValueError("Unsupported event store schema")
            db.execute("INSERT OR IGNORE INTO fd_evidence_schema VALUES('events',1)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS execution_events (\n                id INTEGER PRIMARY KEY AUTOINCREMENT, workspace TEXT NOT NULL, repo TEXT NOT NULL,\n                event_id TEXT NOT NULL, ended_at TEXT NOT NULL, payload TEXT NOT NULL,\n                UNIQUE(workspace,event_id))",
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS event_payload_hashes (workspace TEXT NOT NULL,event_id TEXT NOT NULL,digest TEXT NOT NULL,PRIMARY KEY(workspace,event_id))",
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS event_scope_time ON execution_events(workspace,repo,ended_at,id)",
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS event_scope_cursor ON execution_events(workspace,repo,id)",
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS event_scope_run ON execution_events(workspace, repo, json_extract(payload, '$.run_id'), id)",
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS event_scope_day ON execution_events(workspace, repo, substr(ended_at,1,10))",
            )

    @contextmanager
    def connection(self) -> Generator[sqlite3.Connection, None, None]:
        db = connect_private_database(self.path)
        try:
            with db:
                yield db
        finally:
            db.close()

    def ingest(self, events: Sequence[ExecutionEvent], *, workspace: str) -> tuple[int, int]:
        if len(events) > 2000:
            raise ValueError("Maximum 2000 events per upload")
        return self._append(events, workspace=workspace)

    def import_jsonl(self, path: Path, *, workspace: str, repo: str) -> tuple[int, int]:
        """Stream an offline export in one transaction, with bounded line reads."""

        def read_events() -> Iterator[ExecutionEvent]:
            with path.open("rb") as stream:
                while line := stream.readline(MAX_EVENT_BYTES + 3):
                    if len(line.rstrip(b"\r\n")) > MAX_EVENT_BYTES:
                        raise EventSizeLimit("JSONL line exceeds 256 KiB")
                    if not line.strip():
                        continue
                    event = ExecutionEvent.model_validate_json(line)
                    if event.repo != repo:
                        raise ValueError("Event repository does not match requested repository")
                    yield event

        if not path.is_file():
            raise ValueError("An offline export must be a regular file")
        return self._append(read_events(), workspace=workspace)

    def _append(self, events: Iterable[ExecutionEvent], *, workspace: str) -> tuple[int, int]:
        added = duplicates = 0
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            for event in events:
                if event.workspace != workspace:
                    raise ValueError("Event workspace does not match authorized scope")
                original_value = _encode_event(event)
                if len(original_value) > MAX_EVENT_BYTES:
                    raise EventSizeLimit("Event exceeds the 256 KiB serialized byte limit")
                sanitized = event.model_copy(
                    update={
                        "traceback": redact(event.traceback)
                        if event.traceback and self.retain_tracebacks
                        else None,
                    },
                )
                value = _encode_event(sanitized)
                if len(value) > MAX_EVENT_BYTES:
                    raise EventSizeLimit("Redacted event exceeds the 256 KiB serialized byte limit")
                original_hash = hashlib.sha256(original_value.encode()).hexdigest()
                original = db.execute(
                    "SELECT digest FROM event_payload_hashes WHERE workspace=? AND event_id=?",
                    (workspace, event.event_id),
                ).fetchone()
                existing = db.execute(
                    "SELECT payload = ? FROM execution_events WHERE workspace=? AND event_id=?",
                    (value, workspace, event.event_id),
                ).fetchone()
                if existing:
                    if not existing[0] or (original and original[0] != original_hash):
                        raise EventConflict("Event ID was reused with different content")
                    duplicates += 1
                else:
                    db.execute(
                        "INSERT INTO execution_events(workspace,repo,event_id,ended_at,payload) VALUES(?,?,?,?,?)",
                        (
                            workspace,
                            event.repo,
                            event.event_id,
                            event.ended_at.astimezone(UTC).isoformat(),
                            value,
                        ),
                    )
                    db.execute(
                        "INSERT INTO event_payload_hashes VALUES(?,?,?)",
                        (workspace, event.event_id, original_hash),
                    )
                    added += 1
        return (added, duplicates)

    def page(
        self,
        *,
        workspace: str,
        repo: str,
        cursor: int = 0,
        limit: int = 1000,
        run_id: str | None = None,
    ) -> tuple[list[ExecutionEvent], int | None]:
        if not 0 <= cursor <= MAX_EVENT_CURSOR or not 1 <= limit <= 10000:
            raise ValueError("Invalid event page")
        events: list[ExecutionEvent] = []
        page_bytes = 0
        last_cursor = cursor
        # Select the run before applying either limit, so old history cannot
        # invalidate a current test run. Both variants support indexed cursor scans.
        run_filter = "" if run_id is None else "AND json_extract(payload, '$.run_id')=?"
        run_params = () if run_id is None else (run_id,)
        with self.connection() as db:
            rows = db.execute(
                f"""
                SELECT id, length(CAST(payload AS BLOB)),
                    CASE WHEN length(CAST(payload AS BLOB)) <= ? THEN payload END
                FROM execution_events
                WHERE workspace=? AND repo=? AND id>? {run_filter}
                ORDER BY id LIMIT ?
                """,
                (MAX_EVENT_PAGE_BYTES, workspace, repo, cursor, *run_params, limit + 1),
            )
            for event_cursor, size, payload in rows:
                if events and (len(events) == limit or page_bytes + size > MAX_EVENT_PAGE_BYTES):
                    return events, last_cursor
                if payload is None:
                    raise EventSizeLimit(
                        "Stored event exceeds the 4 MB page byte limit; inspect the database offline"
                    )
                events.append(ExecutionEvent.model_validate_json(payload))
                page_bytes += size
                last_cursor = event_cursor
        return events, None

    def rollup(
        self, *, workspace: str, repo: str, cursor: date | None = None, limit: int = 90
    ) -> RollupPage:
        """Page by UTC day, newest first. Counts do not infer complete attempts."""
        if not 1 <= limit <= 365:
            raise ValueError("Rollup page size must be between 1 and 365 days")
        # Stored timestamps are normalized to UTC on ingestion. An exclusive
        # calendar cursor never splits a day, even across many raw event pages.
        before = cursor.isoformat() if cursor else date.max.isoformat() + "T"
        with self.connection() as db:
            rows = db.execute(
                """
                WITH scoped AS (
                    SELECT substr(ended_at,1,10) AS day,
                           json_extract(payload,'$.run_id') AS run_id,
                           CASE WHEN json_extract(payload,'$.phase') = 'call'
                                 AND NOT json_extract(payload,'$.expected')
                                THEN json_extract(payload,'$.outcome') END AS outcome
                    FROM execution_events
                    WHERE workspace=? AND repo=? AND substr(ended_at,1,10) < ?
                )
                SELECT day, count(*), count(DISTINCT run_id),
                       count(*) FILTER (WHERE outcome IN ('passed','failed','error','rerun')),
                       count(*) FILTER (WHERE outcome IN ('failed','error','rerun'))
                FROM scoped GROUP BY day ORDER BY day DESC LIMIT ?
                """,
                (workspace, repo, before, limit + 1),
            ).fetchall()
        daily = tuple(
            DailyRollup(
                date=date.fromisoformat(day),
                events=events,
                runs=runs,
                calls=calls,
                failed_calls=failed,
                failed_call_rate=failed / calls if calls else None,
            )
            for day, events, runs, calls, failed in rows[:limit]
        )
        return RollupPage(daily=daily, next_cursor=daily[-1].date if len(rows) > limit else None)

    def prune(
        self,
        *,
        workspace: str,
        older_than: datetime,
        repo: str | None = None,
        now: datetime | None = None,
    ) -> int:
        """Prune a repository. Omitting repo preserves the workspace-wide library API."""
        now = now or datetime.now(UTC)
        if older_than.tzinfo is None or older_than > now:
            raise ValueError("Invalid retention boundary")
        scope = (workspace, older_than.astimezone(UTC).isoformat(), repo, repo)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """
                DELETE FROM event_payload_hashes WHERE workspace=? AND event_id IN (
                    SELECT event_id FROM execution_events
                    WHERE workspace=? AND ended_at<? AND (? IS NULL OR repo=?)
                )
                """,
                (workspace, *scope),
            )
            cursor = db.execute(
                "DELETE FROM execution_events WHERE workspace=? AND ended_at<? AND (? IS NULL OR repo=?)",
                scope,
            )
            return cursor.rowcount
