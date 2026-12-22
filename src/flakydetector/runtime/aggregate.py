"""Optional, incremental SQLite projection. The event ledger is still authoritative."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, date, datetime
from typing import Literal

from flakydetector.ci_integration.registry import Coverage, ci_coverage
from flakydetector.models.domain import ValueModel
from flakydetector.reporting.findings import digest
from flakydetector.runtime.models import Attempt, ExecutionEvent, Provenance
from flakydetector.runtime.monitors import attempts_from_events, compatible
from flakydetector.runtime.store import MAX_EVENT_PAGE_BYTES, EvidenceStore

type Scope = tuple[str, str]
type Key = tuple[str, str, str, str, str, str]
_FIELDS = "workspace,repo,run_id,nodeid,worker,invocation_id"
_PAYLOAD_KEYS = ("run_id", "nodeid", "worker", "invocation_id")
_KEY_DEFINITION = """
    workspace TEXT NOT NULL, repo TEXT NOT NULL, run_id TEXT NOT NULL,
    nodeid TEXT NOT NULL, worker TEXT NOT NULL, invocation_id TEXT NOT NULL"""
_KEY_MATCH = "workspace=? AND repo=? AND run_id=? AND nodeid=? AND worker=? AND invocation_id=?"
_TERMINAL = {"passed", "failed", "error"}


class CostRow(ValueModel):
    nodeid: str
    runs: int
    invocations: int
    first_observed: int
    first_failures: int
    final_observed: int
    final_failures: int
    first_rate: float | None
    final_rate: float | None
    retries: int
    affected_runs: int
    retry_seconds: float | None
    incomplete: int
    window_failures: int | None
    window_size: int | None


class CostReport(ValueModel):
    schema_version: Literal["1"] = "1"
    status: Literal["disabled", "catching_up", "current"]
    updated_at: datetime | None
    pending: int
    coverage: Coverage
    rows: tuple[CostRow, ...]
    more: bool


def _key(prefix: str) -> str:
    # SQL identifiers and JSON paths are constants, never supplied by a caller.
    return f"{prefix}workspace,{prefix}repo," + ",".join(
        f"json_extract({prefix}payload,'$.{field}')" for field in _PAYLOAD_KEYS
    )


def _check_schema(db: sqlite3.Connection) -> None:
    row = db.execute("SELECT version FROM fd_evidence_schema WHERE component='costs'").fetchone()
    if row and row[0] != 1:
        raise ValueError("Unsupported aggregate format")


def _subscribe(db: sqlite3.Connection, scope: Scope) -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS cost_scopes(
        workspace TEXT, repo TEXT, updated_at TEXT, PRIMARY KEY(workspace,repo))""")
    _check_schema(db)
    if db.execute("SELECT 1 FROM cost_scopes WHERE workspace=? AND repo=?", scope).fetchone():
        return
    db.execute("INSERT OR IGNORE INTO fd_evidence_schema VALUES('costs',1)")
    db.execute(f"CREATE INDEX IF NOT EXISTS cost_lookup ON execution_events({_key('')})")
    db.execute(f"""CREATE TABLE IF NOT EXISTS cost_pending(
        {_KEY_DEFINITION}, UNIQUE({_FIELDS}))""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS cost_calls(
        {_KEY_DEFINITION}, started TEXT, first INTEGER, final INTEGER, retries INTEGER,
        seconds REAL, incomplete INTEGER, context TEXT, source_hash TEXT, first_ids TEXT,
        eligible INTEGER, PRIMARY KEY({_FIELDS}))""")
    db.execute(
        "CREATE INDEX IF NOT EXISTS cost_by_test ON cost_calls(workspace,repo,nodeid,started)"
    )
    # Both backfill and subscription are committed atomically. Deletions immediately
    # remove the derived row, even if the background worker is currently stopped.
    for operation, ref in (("INSERT", "NEW."), ("DELETE", "OLD.")):
        key = _key(ref)
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS cost_{operation} AFTER {operation} ON execution_events
            WHEN json_extract({ref}payload,'$.phase') != 'session' AND EXISTS(
                SELECT 1 FROM cost_scopes WHERE workspace={ref}workspace AND repo={ref}repo)
            BEGIN
                INSERT INTO cost_pending SELECT {key} ON CONFLICT DO NOTHING;
                DELETE FROM cost_calls WHERE ({_FIELDS})=({key});
            END""")
    db.execute("INSERT INTO cost_scopes VALUES(?,?,NULL)", scope)
    db.execute(
        f"""INSERT INTO cost_pending SELECT DISTINCT {_key("")} FROM execution_events
        WHERE workspace=? AND repo=? AND json_extract(payload,'$.phase') != 'session'""",
        scope,
    )


def context_key(p: Provenance) -> str | None:
    if p.experiment_id or p.treatment_axis != "none" or compatible(p, p) != "compatible":
        return None
    return digest(p.model_dump(mode="json"))


def _failed(a: Attempt | None) -> int | None:
    if a is None or a.outcome not in _TERMINAL:
        return None
    return int(a.outcome != "passed")


def _replace(db: sqlite3.Connection, key: Key) -> None:
    db.execute(f"DELETE FROM cost_pending WHERE {_KEY_MATCH}", key)
    rows = db.execute(
        f"""SELECT payload FROM execution_events
        WHERE ({_key("")})=(?,?,?,?,?,?) AND json_extract(payload,'$.phase')!='session'""",
        key,
    )
    events: list[ExecutionEvent] = []
    size = 0
    for (payload,) in rows:
        size += len(payload)
        # Bound a single corrupt invocation, not the repository. Never publish
        # partial statistics as a successful calculation.
        if size > MAX_EVENT_PAGE_BYTES:
            raise ValueError("Individual invocation exceeds the projection budget")
        event = ExecutionEvent.model_validate_json(payload)
        if event.provenance.experiment_id or event.provenance.treatment_axis != "none":
            return
        events.append(event)
    if not events:
        return
    ordered = sorted(attempts_from_events(events), key=lambda a: a.attempt)
    first = ordered[0] if ordered[0].attempt == 1 else None
    last = ordered[-1]
    retries = [a for a in ordered if a.attempt > 1]
    incomplete = last.attempt != len(ordered) or any(not a.complete for a in ordered)
    seconds = None if incomplete else sum(a.duration for a in retries)
    eligible = bool(
        first
        and not incomplete
        and first.outcome in _TERMINAL
        and all(a.outcome in _TERMINAL and a.provenance == first.provenance for a in ordered)
        and all(
            e.failure_kind != "strict_xpass"
            and (
                e.outcome not in {"failed", "error", "rerun"}
                or (e.phase == "call" and e.failure_kind == "assertion")
            )
            for e in events
        )
    )
    db.execute(
        """INSERT INTO cost_calls VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            *key,
            ordered[0].started_at.astimezone(UTC).isoformat(),
            _failed(first),
            _failed(last),
            len(retries),
            seconds,
            incomplete,
            context_key(first.provenance) if first else None,
            first.provenance.source_hash if first else None,
            json.dumps(first.event_ids) if first else None,
            eligible,
        ),
    )


def refresh(store: EvidenceStore, *, workspace: str, repo: str, batch: int = 250) -> int:
    """Commit one bounded batch. Interrupted or concurrent workers can resume."""
    if not 1 <= batch <= 1000:
        raise ValueError("Invalid batch size")
    scope = (workspace, repo)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        _subscribe(db, scope)
        keys = db.execute(
            f"""SELECT {_FIELDS} FROM cost_pending
            WHERE workspace=? AND repo=? ORDER BY rowid LIMIT ?""",
            (*scope, batch),
        ).fetchall()
        for key in keys:
            _replace(db, key)
        db.execute(
            """UPDATE cost_scopes SET updated_at=?
                      WHERE workspace=? AND repo=? AND (updated_at IS NULL OR ?)""",
            (datetime.now(UTC).isoformat(), *scope, bool(keys)),
        )
        return len(keys)


def unsubscribe(store: EvidenceStore, *, workspace: str, repo: str) -> None:
    """Stop projection maintenance for one scope without touching source data."""
    scope = (workspace, repo)
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='cost_scopes'").fetchone():
            for table in ("cost_scopes", "cost_calls", "cost_pending"):
                db.execute(f"DELETE FROM {table} WHERE workspace=? AND repo=?", scope)


def progress(db: sqlite3.Connection, scope: Scope) -> tuple[datetime | None, int]:
    _check_schema(db)
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='cost_scopes'"
    ).fetchone():
        row = db.execute(
            "SELECT updated_at FROM cost_scopes WHERE workspace=? AND repo=?", scope
        ).fetchone()
        if row:
            pending = db.execute(
                "SELECT count(*) FROM cost_pending WHERE workspace=? AND repo=?", scope
            ).fetchone()[0]
            return datetime.fromisoformat(row[0]), pending
    return None, 0


_PERIOD = """workspace=? AND repo=? AND started >= ? AND started < ?"""


def _window(
    db: sqlite3.Connection, params: tuple[str, ...], node: str
) -> tuple[int | None, int | None]:
    # Mirror MonitorEngine's newest qualifying group, with one observation per
    # invocation. A distinct-workflow sample is required separately for waivers.
    row = db.execute(
        f"""
        WITH latest AS (
          SELECT context,first,started,
            row_number() OVER (PARTITION BY context ORDER BY started DESC,run_id DESC,
                worker DESC,invocation_id DESC) AS position
          FROM cost_calls WHERE {_PERIOD} AND nodeid=? AND context IS NOT NULL AND first IS NOT NULL
        )
        SELECT sum(first),count(*) FROM latest WHERE position<=20
        GROUP BY context HAVING count(*)>=10 ORDER BY max(started) DESC,context LIMIT 1
        """,
        (*params, node),
    ).fetchone()
    return (row[0], row[1]) if row else (None, None)


def ranking(
    store: EvidenceStore,
    *,
    workspace: str,
    repo: str,
    since: date | None = None,
    before: date | None = None,
    limit: int = 25,
) -> CostReport:
    if not 1 <= limit <= 100 or (since and before and since >= before):
        raise ValueError("Invalid ranking range")
    scope = (workspace, repo)
    params = (*scope, since.isoformat() if since else "", before.isoformat() if before else "Z")
    with store.connection() as db:
        db.execute("BEGIN")
        updated, pending = progress(db, scope)
        coverage = ci_coverage(db, workspace=workspace, repo=repo)
        if updated is None or pending:
            return CostReport(
                status="disabled" if not updated else "catching_up",
                updated_at=updated,
                pending=pending,
                coverage=coverage,
                rows=(),
                more=False,
            )
        result = db.execute(
            f"""
            SELECT nodeid,count(DISTINCT run_id),count(*),count(first),coalesce(sum(first),0),
                count(final),coalesce(sum(final),0),sum(retries),
                count(DISTINCT run_id) FILTER (WHERE retries>0),
                CASE WHEN sum(incomplete)=0 THEN sum(seconds) END AS cost,sum(incomplete)
            FROM cost_calls WHERE {_PERIOD}
            GROUP BY nodeid ORDER BY cost DESC NULLS LAST,nodeid LIMIT ?
            """,
            (*params, limit + 1),
        ).fetchall()
        rows: list[CostRow] = []
        for node, runs, inv, n1, f1, n2, f2, retries, affected, cost, missing in result[:limit]:
            failures, size = _window(db, params, node)
            rows.append(
                CostRow(
                    nodeid=node,
                    runs=runs,
                    invocations=inv,
                    first_observed=n1,
                    first_failures=f1,
                    final_observed=n2,
                    final_failures=f2,
                    first_rate=f1 / n1 if n1 else None,
                    final_rate=f2 / n2 if n2 else None,
                    retries=retries,
                    affected_runs=affected,
                    retry_seconds=cost,
                    incomplete=missing,
                    window_failures=failures,
                    window_size=size,
                )
            )
        return CostReport(
            status="current",
            updated_at=updated,
            pending=0,
            coverage=coverage,
            rows=tuple(rows),
            more=len(result) > limit,
        )
