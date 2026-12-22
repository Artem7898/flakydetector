"""CI job inventory and import checkpoints. No provider SDK is needed for reads."""

from __future__ import annotations

import sqlite3
from typing import Literal
from uuid import uuid4

from pydantic import Field

from flakydetector.models.domain import ValueModel
from flakydetector.reporting.findings import digest
from flakydetector.runtime.store import EvidenceStore

type Status = Literal["complete", "partial", "cancelled", "unavailable"]


class Job(ValueModel):
    workspace: str = Field(default="local", pattern="^[A-Za-z0-9_-]{1,100}$")
    repo: str = Field(min_length=1, max_length=256)
    workflow: str = Field(min_length=1)
    branch: str = ""
    event: str = ""
    workflow_run_id: int = Field(gt=0)
    run_attempt: int = Field(gt=0)
    job_id: int = Field(ge=0)
    job_name: str
    matrix: str
    shard: str
    revision: str = Field(pattern="^[a-f0-9]{40}$")

    @property
    def run_id(self) -> str:
        return "gha:" + digest(self.model_dump())


class Coverage(ValueModel):
    expected: int = 0
    received: int = 0
    complete: int = 0
    partial: int = 0
    cancelled: int = 0
    unavailable: int = 0
    coverage: float | None = None
    is_complete: bool = False
    runs: int = 0
    scan_pending: bool = False


def _exists(db: sqlite3.Connection) -> bool:
    return (
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ci_jobs'").fetchone()
        is not None
    )


# The run index also makes the retention check independent of the replay limit.
_STATUS = """
    SELECT workflow, workflow_run_id, run_attempt, job_name, matrix, shard, revision, run_id,
           provider, branch, event, job_id, artifact_id, original_run_id, status, event_count, (SELECT count(*) FROM execution_events e
              WHERE e.workspace=j.workspace AND e.repo=j.repo
                AND json_extract(e.payload,'$.run_id')=j.run_id) AS retained
    FROM ci_jobs j WHERE workspace=? AND repo=?
"""


def ci_coverage(db: sqlite3.Connection, *, workspace: str, repo: str) -> Coverage:
    if not _exists(db):
        return Coverage()
    args = (workspace, repo)
    pending = bool(
        db.execute(
            "SELECT 1 FROM ci_sync WHERE workspace=? AND repo=? AND token<>'' LIMIT 1", args
        ).fetchone()
    )
    expected = received = complete = cancelled = partial = 0
    runs: set[tuple[str, int]] = set()
    for row in db.execute(_STATUS, args):
        runs.add((row[0], row[1]))
        status, count, retained = tuple(row)[-3:]
        expected += 1
        received += retained > 0
        if status == "complete" and retained == count and count > 0:
            complete += 1
        elif status == "cancelled":
            cancelled += 1
        elif retained or status == "partial":
            partial += 1
    return Coverage(
        expected=expected,
        received=received,
        complete=complete,
        partial=partial,
        cancelled=cancelled,
        unavailable=expected - complete - cancelled - partial,
        coverage=received / expected if expected else None,
        runs=len(runs),
        scan_pending=pending,
        is_complete=bool(expected and complete == expected and not pending),
    )


def ci_run_ids(db: sqlite3.Connection, *, workspace: str, repo: str) -> dict[str, str]:
    if not _exists(db):
        return {}
    return {
        row[0]: f"github:{row[1]}:{row[2]}"
        for row in db.execute(
            "SELECT run_id,workflow,workflow_run_id FROM ci_jobs WHERE workspace=? AND repo=?",
            (workspace, repo),
        )
    }


class Registry:
    def __init__(self, store: EvidenceStore, workspace: str, repo: str) -> None:
        self.store = store
        self.scope = (workspace, repo)
        with store.connection() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS ci_sync(
                workspace TEXT, repo TEXT, workflow TEXT, token TEXT NOT NULL,
                PRIMARY KEY(workspace,repo,workflow));
            CREATE TABLE IF NOT EXISTS ci_jobs(
                workspace TEXT, repo TEXT, provider TEXT, workflow TEXT, workflow_run_id INTEGER,
                run_attempt INTEGER, job_id INTEGER, job_name TEXT, matrix TEXT, shard TEXT,
                revision TEXT, run_id TEXT UNIQUE, status TEXT, event_count INTEGER DEFAULT 0,
                artifact_id INTEGER, content_hash TEXT, original_run_id TEXT, branch TEXT, event TEXT,
                PRIMARY KEY(workspace,repo,provider,workflow,workflow_run_id,run_attempt,job_id));
            """)

    def begin(self, workflow: str) -> str:
        token = uuid4().hex
        with self.store.connection() as db:
            db.execute(
                "INSERT OR REPLACE INTO ci_sync VALUES(?,?,?,?)", (*self.scope, workflow, token)
            )
        return token

    def finish(self, workflow: str, token: str) -> None:
        with self.store.connection() as db:
            db.execute(
                "UPDATE ci_sync SET token='' WHERE workspace=? AND repo=? AND workflow=? AND token=?",
                (*self.scope, workflow, token),
            )

    def expect(self, job: Job, cancelled: bool = False) -> int | None:
        """Return the durable artifact checkpoint, if materialized before."""
        if (job.workspace, job.repo) != self.scope:
            raise ValueError("Job outside selected scope")
        with self.store.connection() as db:
            if job.job_id:
                db.execute(
                    """DELETE FROM ci_jobs WHERE workspace=? AND repo=? AND workflow=?
                    AND workflow_run_id=? AND run_attempt=? AND job_id=0""",
                    (*self.scope, job.workflow, job.workflow_run_id, job.run_attempt),
                )
            db.execute(
                """INSERT INTO ci_jobs(workspace,repo,provider,workflow,workflow_run_id,run_attempt,
                    job_id,job_name,matrix,shard,revision,run_id,status,branch,event)
                    VALUES(?,?,'github',?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(run_id) DO NOTHING""",
                (
                    *self.scope,
                    job.workflow,
                    job.workflow_run_id,
                    job.run_attempt,
                    job.job_id,
                    job.job_name,
                    job.matrix,
                    job.shard,
                    job.revision,
                    job.run_id,
                    "cancelled" if cancelled else "unavailable",
                    job.branch,
                    job.event,
                ),
            )
            row = db.execute(
                "SELECT artifact_id FROM ci_jobs WHERE run_id=?", (job.run_id,)
            ).fetchone()
        return int(row[0]) if row[0] is not None else None

    def reserve(self, job: Job, content_hash: str, count: int, original: str) -> None:
        # A crash before the final checkpoint can only leave a partial job.
        with self.store.connection() as db:
            update = db.execute(
                """UPDATE ci_jobs SET status='partial',event_count=?,content_hash=?,
                original_run_id=?,artifact_id=NULL WHERE run_id=? AND (content_hash IS NULL OR content_hash=?)""",
                (count, content_hash, original, job.run_id, content_hash),
            )
            if update.rowcount != 1:
                raise ValueError("Conflicting artifact for the same job")

    def seal(self, job: Job, artifact_id: int, status: Status) -> None:
        with self.store.connection() as db:
            db.execute(
                "UPDATE ci_jobs SET status=?,artifact_id=? WHERE run_id=?",
                (status, artifact_id, job.run_id),
            )

    def coverage(self) -> Coverage:
        with self.store.connection() as db:
            return ci_coverage(db, workspace=self.scope[0], repo=self.scope[1])

    def jobs(self) -> list[dict[str, object]]:
        with self.store.connection() as db:
            db.row_factory = sqlite3.Row
            jobs = [
                dict(row)
                for row in db.execute(
                    _STATUS + " ORDER BY workflow_run_id DESC,run_attempt,job_id", self.scope
                )
            ]
            for job in jobs:
                if job["status"] == "complete" and job["event_count"] != job["retained"]:
                    job["status"] = "partial" if job["retained"] else "unavailable"
            return jobs
