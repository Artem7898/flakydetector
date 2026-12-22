"""Local evidence operations and explicit trusted pytest execution. API never calls run."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from flakydetector.governance.lifecycle import LifecycleStore
from flakydetector.governance.quarantine import QuarantineEntry, QuarantineStore, applies
from flakydetector.intelligence.metrics import change_points, reliability_metrics
from flakydetector.runtime.monitors import MonitorEngine, attempts_from_events
from flakydetector.runtime.store import EvidenceStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--workspace", default="local")
    parser.add_argument("--repo", required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    ingest = sub.add_parser("ingest")
    ingest.add_argument("file", type=Path)
    report = sub.add_parser("report")
    report.add_argument("--output", type=Path)
    report.add_argument("--run-id", help="Replay only this execution run")
    report.add_argument("--policy", type=Path)
    report.add_argument(
        "--analysis", type=Path, help="Trusted flakydetector --format json report for --policy"
    )
    export = sub.add_parser("export")
    export.add_argument("--output", type=Path, required=True)
    export.add_argument("--run-id", help="Export only this execution run")
    rollup = sub.add_parser("rollup", help="UTC daily event and call counts, including retries")
    rollup.add_argument("--limit", type=int, default=90, help="Days per page, 1 to 365")
    rollup.add_argument("--cursor", type=date.fromisoformat, help="Return days before YYYY-MM-DD")
    sub.add_parser(
        "disable-aggregate", help="Unsubscribe and discard derived costs for this repository"
    )
    worker = sub.add_parser("aggregate", help="Refresh the optional retry-cost projection")
    worker.add_argument("--batch", type=int, default=250)
    worker.add_argument("--watch", type=int, metavar="SECONDS", help="Keep polling after catch-up")
    costs = sub.add_parser("ranking", help="Retry time by test and invocation start date (UTC)")
    costs.add_argument("--limit", type=int, default=25)
    costs.add_argument("--since", type=date.fromisoformat)
    costs.add_argument("--before", type=date.fromisoformat)
    prune = sub.add_parser("prune")
    prune.add_argument("--retention-days", type=int, default=30)
    quarantine = sub.add_parser("quarantine")
    quarantine.add_argument("--nodeid", required=True)
    quarantine.add_argument("--source-hash", required=True)
    for key in ("owner", "issue", "reason", "approved-by"):
        quarantine.add_argument("--" + key, required=True)
    quarantine.add_argument("--ttl-days", type=int, default=7)
    suggest = sub.add_parser(
        "recommend", help="Evaluate a scoped CI quarantine policy without writing a waiver"
    )
    suggest.add_argument("--policy", required=True, type=Path)
    suggest.add_argument(
        "--incident", type=Path, help="Save a recommended incident for explicit delivery"
    )
    suggest.add_argument("--version", type=int, default=1)
    activate = sub.add_parser(
        "activate-auto", help="Evaluate and conditionally activate an approved, expiring policy"
    )
    activate.add_argument("--policy", required=True, type=Path)
    audit_auto = sub.add_parser("audit-auto", help="Inspect automatic decisions for one incident")
    audit_auto.add_argument("--incident-id", required=True)
    revoke_auto = sub.add_parser("revoke-auto")
    revoke_auto.add_argument("--incident-id", required=True)
    revoke_auto.add_argument("--actor", required=True)
    revoke_auto.add_argument("--reason", required=True)
    run = sub.add_parser("run")
    run.add_argument(
        "--auto-policy",
        type=Path,
        help="Allow a matching, reviewed automatic waiver on recovered failures",
    )
    run.add_argument("--env-id", required=True)
    run.add_argument("--image", required=True)
    run.add_argument("--seed-id", required=True)
    run.add_argument("pytest_args", nargs=argparse.REMAINDER)
    upload = sub.add_parser("upload")
    upload.add_argument("--url", required=True)
    upload.add_argument("--token-env", default="FLAKY_API_TOKEN")
    upload.add_argument("--allow-remote", action="store_true")
    upload.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args(argv)
    if args.command == "report" and args.analysis and not args.policy:
        parser.error("--analysis requires --policy")
    try:
        db = EvidenceStore(args.db.resolve())
        if args.command == "audit-auto":
            from flakydetector.governance.automatic import automatic_history

            print(json.dumps(automatic_history(db, args.workspace, args.repo, args.incident_id)))
            return 0
        if args.command == "revoke-auto":
            from flakydetector.governance.automatic import revoke

            revoke(db, args.workspace, args.repo, args.incident_id, args.actor, args.reason)
            print(json.dumps({"revoked": args.incident_id}))
            return 0
        if args.command in {"recommend", "activate-auto"}:
            from flakydetector.governance.automatic import read_policy, recommend
            from flakydetector.governance.notifications import Incident

            auto = read_policy(args.policy, args.workspace, args.repo)
            decision = recommend(db, auto, activate=args.command == "activate-auto")
            if args.command == "recommend" and args.incident and decision.recommended:
                incident = Incident(
                    workspace=auto.workspace,
                    repo=auto.repo,
                    owner=auto.owner,
                    incident_id=auto.incident_id,
                    version=args.version,
                    state="recommended",
                    observations=decision.observations,
                    failures=decision.failures,
                )
                with args.incident.open("x", encoding="utf-8") as output_file:
                    output_file.write(incident.model_dump_json() + "\n")
            print(decision.model_dump_json())
            return 0
        if args.command == "disable-aggregate":
            from flakydetector.runtime.aggregate import unsubscribe

            unsubscribe(db, workspace=args.workspace, repo=args.repo)
            return 0
        if args.command == "aggregate":
            from flakydetector.runtime.aggregate import refresh

            if args.watch is not None and not 1 <= args.watch <= 86400:
                raise ValueError("Invalid poll interval")
            while True:
                processed = 0
                while count := refresh(
                    db, workspace=args.workspace, repo=args.repo, batch=args.batch
                ):
                    processed += count
                print(json.dumps({"processed": processed}), flush=True)
                if args.watch is None:
                    return 0
                time.sleep(args.watch)
        if args.command == "ranking":
            from flakydetector.runtime.aggregate import ranking

            costs_report = ranking(
                db,
                workspace=args.workspace,
                repo=args.repo,
                limit=args.limit,
                since=args.since,
                before=args.before,
            )
            print(costs_report.model_dump_json())
            return 0 if costs_report.status == "current" else 2
        if args.command == "upload":
            from flakydetector.runtime.upload import upload_events

            result = upload_events(
                db,
                workspace=args.workspace,
                repo=args.repo,
                url=args.url,
                token=os.getenv(args.token_env, ""),
                allow_remote=args.allow_remote,
                batch_size=args.batch_size,
            )
            print(json.dumps(result))
            return 0
        if args.command == "ingest":
            added, duplicates = db.import_jsonl(args.file, workspace=args.workspace, repo=args.repo)
            print(json.dumps({"added": added, "duplicates": duplicates}))
            return 0
        if args.command == "rollup":
            summary = db.rollup(
                workspace=args.workspace, repo=args.repo, cursor=args.cursor, limit=args.limit
            )
            print(summary.model_dump_json())
            return 0
        if args.command == "prune":
            if args.retention_days < 1:
                raise ValueError("Retention must be positive")
            print(
                json.dumps(
                    {
                        "deleted": db.prune(
                            workspace=args.workspace,
                            repo=args.repo,
                            older_than=datetime.now(UTC) - timedelta(days=args.retention_days),
                        ),
                    },
                ),
            )
            return 0
        qs = QuarantineStore(db)
        if args.command == "quarantine":
            now = datetime.now(UTC)
            entry = QuarantineEntry(
                workspace=args.workspace,
                repo=args.repo,
                nodeid=args.nodeid,
                source_hash=args.source_hash,
                owner=args.owner,
                issue=args.issue,
                reason=args.reason,
                approved_by=args.approved_by,
                created_at=now,
                expires_at=now + timedelta(days=args.ttl_days),
            )
            qs.save(entry, actor=args.approved_by)
            print(entry.model_dump_json(indent=2))
            return 0
        auto_policy = None
        session = None
        pytest_code = None
        if args.command == "run":
            if args.auto_policy:
                from flakydetector.governance.automatic import read_policy

                auto_policy = read_policy(args.auto_policy, args.workspace, args.repo)
            session = str(uuid4())
            env = {**os.environ, "FLAKY_RUN_ID": session}
            # This explicit command runs TRUSTED local tests. It is not offered by HTTP.
            command = [
                sys.executable,
                "-m",
                "pytest",
                "--flaky-trail",
                # A separate existing path can change pytest config discovery.
                f"--flaky-trail-db={args.db.resolve()}",
                "--flaky-trail-repo",
                args.repo,
                "--flaky-trail-workspace",
                args.workspace,
                "--flaky-trail-env",
                args.env_id,
                "--flaky-trail-image",
                args.image,
                "--flaky-trail-seed-id",
                args.seed_id,
            ]
            extra = args.pytest_args[1:] if args.pytest_args[:1] == ["--"] else args.pytest_args
            pytest_code = subprocess.run([*command, *extra], env=env, check=False).returncode
        if args.command == "export":
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("w", encoding="utf-8") as stream:
                next_page = 0
                while True:
                    page, next_page = db.page(
                        workspace=args.workspace,
                        repo=args.repo,
                        cursor=next_page,
                        limit=1000,
                        run_id=args.run_id,
                    )
                    for event in page:
                        stream.write(
                            event.model_copy(update={"traceback": None}).model_dump_json() + "\n",
                        )
                    if next_page is None:
                        break
            return 0
        events, cursor = db.page(
            workspace=args.workspace,
            repo=args.repo,
            limit=10000,
            run_id=session if session is not None else args.run_id,
        )
        if cursor is not None:
            raise ValueError("Offline replay count or byte limit exceeded; use paged export")
        observations = MonitorEngine().evaluate(events)
        entries = qs.list(args.workspace, args.repo)
        result: dict[str, Any] = {
            "schema_version": "1",
            "observations": [o.model_dump(mode="json") for o in observations],
            "attempts": [a.model_dump(mode="json") for a in attempts_from_events(events)],
            "metrics": reliability_metrics(
                events,
                quarantine=entries,
                lifecycle=LifecycleStore(db).list(args.workspace, args.repo),
            ),
            "change_points": change_points(events),
        }
        exit_code = 0
        if args.command == "report" and args.policy:
            from flakydetector.governance.policy import ReliabilityPolicy, evaluate_gates

            if args.policy.stat().st_size > 100000:
                raise ValueError("Policy too large")
            analysis = None
            if args.analysis is not None:
                from flakydetector.models.domain import AnalysisResponse

                if args.analysis.stat().st_size > 32_000_000:
                    raise ValueError("Analysis report too large")
                analysis = AnalysisResponse.model_validate_json(args.analysis.read_bytes())
                if (
                    analysis.workspace != args.workspace
                    or analysis.schema_version != "3.0.0"
                    or not {"schema_version", "findings"}.issubset(analysis.model_fields_set)
                ):
                    raise ValueError("Incompatible analysis report")
            gate = evaluate_gates(
                ReliabilityPolicy.model_validate_json(args.policy.read_text()),
                result["metrics"],
                analysis,
            )
            result["quality_gate"] = gate
            exit_code = cast(int, gate["exit_code"])
        output = json.dumps(result, indent=2)
        if args.command == "report" and args.output:
            args.output.write_text(output + "\n")
        else:
            print(output)
        if args.command == "run":
            if (
                pytest_code not in {0, 1}
                or not events
                or any(e.phase == "session" and e.outcome == "error" for e in events)
            ):
                return 2
            now = datetime.now(UTC)
            if any(e.revoked_at is None and e.expires_at <= now for e in entries):
                return 1
            attempts = attempts_from_events(events)
            if any(not a.complete for a in attempts):
                return 2
            # Strict XPASS fails pytest even though its observation remains
            # xpassed. It cannot be waived as a flaky failure or lost to teardown.
            if any(e.failure_kind == "strict_xpass" for e in events):
                return 1
            # A later successful retry does not waive an earlier failure.
            waived: set[str] = set()
            if auto_policy is not None:
                from flakydetector.governance.automatic import waivable

                waived = waivable(db, auto_policy, attempts, now)
                if waived:
                    print(
                        f"Applied recovered-assertion waiver {auto_policy.incident_id}",
                        file=sys.stderr,
                    )
            for attempt in attempts:
                if attempt.outcome not in {"failed", "error"}:
                    continue
                if not waived.issuperset(attempt.event_ids) and not applies(
                    entries,
                    workspace=args.workspace,
                    repo=args.repo,
                    nodeid=attempt.nodeid,
                    source_hash=attempt.provenance.source_hash,
                    now=now,
                ):
                    return 1
                waived.update(attempt.event_ids)
            if pytest_code == 1:
                failed_reports = {e.event_id for e in events if e.outcome in {"failed", "error"}}
                if not failed_reports or not failed_reports.issubset(waived):
                    return 1
            return 0
        return exit_code
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"Evidence operation rejected ({type(exc).__name__})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
