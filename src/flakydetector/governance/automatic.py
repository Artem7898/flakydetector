"""Local-only quarantine recommendations and explicitly opted-in, short-lived waivers.

A policy applies to exactly one test, source tree and trusted CI workflow. Keeping
the log separate from manual entries makes disabling the policy immediate.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, TypeAdapter, model_validator

from flakydetector.ci_integration.registry import ci_coverage
from flakydetector.models.domain import ValueModel
from flakydetector.reporting.findings import digest
from flakydetector.runtime.aggregate import context_key, progress
from flakydetector.runtime.models import Attempt
from flakydetector.runtime.monitors import invocation_key, wilson
from flakydetector.runtime.store import EvidenceStore
from flakydetector.security.privacy import redact


class AutoPolicy(ValueModel):
    schema_version: Literal["1"] = "1"
    workspace: str = Field(pattern="^[A-Za-z0-9_-]{1,100}$")
    repo: str = Field(min_length=1, max_length=256)
    workflow: str = Field(pattern=r"^[1-9][0-9]{0,19}$")
    branch: str = Field(default="main", min_length=1, max_length=255)
    event: Literal["push", "workflow_dispatch"] = "push"
    nodeid: str = Field(min_length=1, max_length=2000)
    source_hash: str = Field(pattern="^[a-f0-9]{64}$")
    owner: str = Field(min_length=1, max_length=200)
    issue: str = Field(min_length=1, max_length=500)
    minimum_runs: int = Field(default=20, ge=10, le=200)
    window: int = Field(default=50, ge=10, le=200)
    minimum_lower_bound: float = Field(ge=0, lt=1, allow_inf_nan=False)
    lookback_days: int = Field(default=14, ge=1, le=90)
    enabled: bool = False
    reviewed_by: str = Field(default="", max_length=200)
    review_ref: str = Field(default="", max_length=500)
    ttl_hours: int = Field(default=6, ge=1, le=24)
    max_active: int = Field(default=1, ge=1, le=10)

    @model_validator(mode="after")
    def validate_policy(self) -> Self:
        if self.minimum_runs > self.window or "*" in self.nodeid or "?" in self.nodeid:
            raise ValueError("Require exact selector and attainable sample size")
        required = [self.owner, self.issue, self.workflow, self.nodeid, self.repo]
        if self.enabled:
            required.extend([self.reviewed_by, self.review_ref])
        if any(not value.strip() or not value.isprintable() for value in required):
            raise ValueError("Incomplete review or ownership")
        return self

    @property
    def incident_id(self) -> str:
        return digest([self.workspace, self.repo, self.nodeid, self.source_hash])


def read_policy(path: Path, workspace: str, repo: str) -> AutoPolicy:
    if path.stat().st_size > 32_000:
        raise ValueError("Policy too large")
    p = AutoPolicy.model_validate_json(path.read_bytes(), strict=True)
    if (p.workspace, p.repo) != (workspace, repo):
        raise ValueError("Mismatched policy scope")
    return p


class Recommendation(ValueModel):
    incident_id: str
    policy_hash: str
    context: str | None = None
    reason: str
    observations: int = 0
    failures: int = 0
    lower_bound: float | None = None
    evidence_ids: tuple[str, ...] = ()
    recommended: bool = False
    activated: bool = False
    expires_at: datetime | None = None


def _inspect(
    db: sqlite3.Connection, p: AutoPolicy, now: datetime, session: str | None = None
) -> Recommendation:
    scope = (p.workspace, p.repo)
    empty = Recommendation(
        incident_id=p.incident_id,
        policy_hash=digest(p.model_dump()),
        reason="projection_unavailable",
    )
    updated, pending = progress(db, scope)
    if not updated:
        return empty
    if pending and (
        session is None
        or db.execute(
            "SELECT 1 FROM cost_pending WHERE workspace=? AND repo=? AND run_id<>? LIMIT 1",
            (*scope, session),
        ).fetchone()
    ):
        return empty.model_copy(update={"reason": "projection_behind"})
    if not ci_coverage(db, workspace=p.workspace, repo=p.repo).is_complete:
        return empty.model_copy(update={"reason": "incomplete_ci"})
    # Local uploads, repeated attempts, and repeated jobs in one workflow cannot
    # increase the number of independent observations. Use a deterministic first.
    rows = db.execute(
        """
        WITH sample AS (
            SELECT c.context,c.first,c.eligible,c.first_ids,c.started,c.source_hash,j.workflow_run_id,
               row_number() OVER (PARTITION BY j.workflow_run_id
                 ORDER BY j.run_attempt,c.started,j.job_id,c.worker,c.invocation_id) AS position
            FROM cost_calls c JOIN ci_jobs j USING(workspace,repo,run_id)
            WHERE c.workspace=? AND c.repo=? AND c.nodeid=? AND j.workflow=? AND j.branch=? AND j.event=?
                AND c.started>=? AND j.status='complete' AND j.run_attempt=1
        )
        SELECT context,first,eligible,first_ids,started,source_hash FROM sample
        WHERE position=1 ORDER BY started DESC,workflow_run_id DESC LIMIT ?
        """,
        (
            *scope,
            p.nodeid,
            p.workflow,
            p.branch,
            p.event,
            (now - timedelta(days=p.lookback_days)).isoformat(),
            p.window,
        ),
    ).fetchall()
    if not rows:
        return empty.model_copy(update={"reason": "no_ci_observations"})
    context = rows[0][0]
    if not context or rows[0][5] != p.source_hash or rows[0][4] > now.isoformat():
        return empty.model_copy(update={"reason": "incompatible_context"})
    group = [r for r in rows if r[0] == context]
    if any(not r[2] for r in group):
        return empty.model_copy(update={"reason": "ineligible_outcome"})
    total = len(group)
    failed = sum(r[1] for r in group)
    lower = wilson(failed, total)[0]
    reason = "eligible"
    if total < p.minimum_runs:
        reason = "insufficient_runs"
    elif min(failed, total - failed) < 2:
        reason = "insufficient_mixed_outcomes"
    elif all(r[1] for r in group[:2]):
        reason = "consecutive_failures"
    elif lower <= p.minimum_lower_bound:
        reason = "below_threshold"
    ids = TypeAdapter(list[str])
    return Recommendation(
        incident_id=p.incident_id,
        policy_hash=empty.policy_hash,
        reason=reason,
        observations=total,
        failures=failed,
        context=context,
        lower_bound=lower,
        evidence_ids=tuple(eid for r in group for eid in ids.validate_json(r[3])),
        recommended=reason == "eligible",
    )


def _log(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS auto_quarantine_log(
        workspace TEXT, repo TEXT, incident TEXT, action TEXT, at TEXT,
        actor TEXT, expires TEXT, payload TEXT, UNIQUE(workspace,repo,incident,action))""")


def recommend(
    store: EvidenceStore, p: AutoPolicy, *, activate: bool = False, now: datetime | None = None
) -> Recommendation:
    now = (now or datetime.now(UTC)).astimezone(UTC)
    if activate and not p.enabled:
        raise ValueError("Policy has no automation approval")
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE" if activate else "BEGIN")
        result = _inspect(db, p, now)
        if not activate or not result.recommended:
            return result
        _log(db)
        scope = (p.workspace, p.repo)
        if db.execute(
            "SELECT 1 FROM auto_quarantine_log WHERE workspace=? AND repo=? AND incident=?",
            (*scope, p.incident_id),
        ).fetchone():
            return result.model_copy(update={"reason": "already_recorded"})
        active = db.execute(
            """SELECT count(*) FROM auto_quarantine_log a
           WHERE workspace=? AND repo=? AND action='activate' AND expires>?
           AND NOT EXISTS(SELECT 1 FROM auto_quarantine_log r
           WHERE r.incident=a.incident AND r.action='revoke')""",
            (*scope, now.isoformat()),
        ).fetchone()[0]
        if active >= p.max_active:
            return result.model_copy(update={"reason": "active_limit"})
        expires = now + timedelta(hours=p.ttl_hours)
        entry = result.model_copy(update={"activated": True, "expires_at": expires})
        payload = json.dumps(
            {
                "decision": entry.model_dump(mode="json"),
                "owner": redact(p.owner),
                "issue": redact(p.issue),
                "review": redact(p.review_ref),
                "schema_version": p.schema_version,
            }
        )
        db.execute(
            "INSERT INTO auto_quarantine_log VALUES(?,?,?,'activate',?,?,?,?)",
            (
                *scope,
                p.incident_id,
                now.isoformat(),
                redact(p.reviewed_by),
                expires.isoformat(),
                payload,
            ),
        )
        return entry


def revoke(
    store: EvidenceStore, workspace: str, repo: str, incident: str, actor: str, reason: str
) -> None:
    if not actor.strip() or not reason.strip():
        raise ValueError("Actor and reason required")
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        _log(db)
        changed = db.execute(
            """INSERT OR IGNORE INTO auto_quarantine_log
           SELECT workspace,repo,incident,'revoke',?,?,NULL,? FROM auto_quarantine_log
           WHERE workspace=? AND repo=? AND incident=? AND action='activate'""",
            (
                datetime.now(UTC).isoformat(),
                redact(actor),
                json.dumps({"reason": redact(reason)}),
                workspace,
                repo,
                incident,
            ),
        )
        if changed.rowcount != 1:
            raise ValueError("No revocable automatic decision")


def automatic_history(
    store: EvidenceStore, workspace: str, repo: str, incident: str
) -> list[dict[str, object]]:
    """An incident has at most one activation and one revocation."""
    with store.connection() as db:
        db.execute("BEGIN")
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='auto_quarantine_log'"
        ).fetchone():
            return []
        return [
            {"action": action, "at": at, "actor": actor, "details": json.loads(payload)}
            for action, at, actor, payload in db.execute(
                """SELECT action,at,actor,payload FROM auto_quarantine_log
                  WHERE workspace=? AND repo=? AND incident=? ORDER BY rowid""",
                (workspace, repo, incident),
            )
        ]


def waivable(
    store: EvidenceStore, p: AutoPolicy, attempts: tuple[Attempt, ...], now: datetime
) -> set[str]:
    """Only waive assertion failures actually followed by a matching clean pass."""
    if not p.enabled or not attempts:
        return set()
    now = now.astimezone(UTC)
    with store.connection() as db:
        db.execute("BEGIN")
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='auto_quarantine_log'"
        ).fetchone():
            return set()
        records = db.execute(
            """SELECT action,payload FROM auto_quarantine_log
             WHERE workspace=? AND repo=? AND incident=? AND (action='revoke' OR (at<=? AND expires>?))""",
            (p.workspace, p.repo, p.incident_id, now.isoformat(), now.isoformat()),
        ).fetchall()
        if len(records) != 1 or records[0][0] != "activate":
            return set()
        saved = Recommendation.model_validate(json.loads(records[0][1])["decision"])
        current = _inspect(db, p, now, attempts[0].run_id)
        if (
            not current.recommended
            or saved.policy_hash != current.policy_hash
            or saved.context != current.context
        ):
            return set()
    selected = [a for a in attempts if a.nodeid == p.nodeid]
    if (
        not selected
        or any(
            a.workspace != p.workspace
            or a.repo != p.repo
            or invocation_key(a) != invocation_key(selected[0])
            or context_key(a.provenance) != current.context
            or not a.complete
            for a in selected
        )
        or [a.attempt for a in selected] != list(range(1, len(selected) + 1))
        or selected[-1].outcome != "passed"
        or any(a.outcome != "failed" or a.failure_kind != "assertion" for a in selected[:-1])
    ):
        return set()
    return {eid for a in selected[:-1] for eid in a.event_ids}
