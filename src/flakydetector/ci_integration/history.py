"""Import trusted CI observations, inspect gaps, or package a pytest session."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from flakydetector.ci_integration.artifacts import Export, pack
from flakydetector.ci_integration.junit import import_junit
from flakydetector.ci_integration.registry import Registry
from flakydetector.runtime.store import EvidenceStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--workspace", default="local")
    sub = parser.add_subparsers(dest="command", required=True)
    producer = sub.add_parser("pack")
    producer.add_argument("--output", type=Path, required=True)
    producer.add_argument("--run-id")
    producer.add_argument("--revision", required=True)
    producer.add_argument("--workflow-run-id", type=int, required=True)
    producer.add_argument("--run-attempt", type=int, required=True)
    producer.add_argument("--matrix", required=True)
    producer.add_argument("--shard", required=True)
    producer.add_argument("--pytest-exit", type=int, required=True)
    github = sub.add_parser("github")
    github.add_argument("--workflow", required=True)
    github.add_argument("--branch", required=True)
    github.add_argument("--event", choices=["push", "workflow_dispatch"], default="push")
    github.add_argument("--created", default="", metavar="YYYY-MM-DD..YYYY-MM-DD")
    github.add_argument("--limit", type=int, default=50)
    github.add_argument("--token-env", default="GITHUB_TOKEN")
    sub.add_parser("status")
    junit = sub.add_parser("junit")
    junit.add_argument("file", type=Path)
    junit.add_argument("--provider", required=True)
    junit.add_argument("--report-id", required=True)
    args = parser.parse_args(argv)
    try:
        store = EvidenceStore(args.db)
        if args.command == "junit":
            report = import_junit(
                store,
                args.file,
                workspace=args.workspace,
                repo=args.repo,
                provider=args.provider,
                report_id=args.report_id,
            )
            print(report.model_dump_json())
            return 2 if report.partial else 0
        if args.command == "pack":
            if args.run_id is None:
                with store.connection() as db:
                    runs = db.execute(
                        """SELECT DISTINCT json_extract(payload, '$.run_id') FROM execution_events
                        WHERE workspace=? AND repo=? LIMIT 2""",
                        (args.workspace, args.repo),
                    ).fetchall()
                if len(runs) != 1:
                    raise ValueError(
                        "Use --run-id when the database does not contain exactly one run"
                    )
                args.run_id = runs[0][0]
            manifest = pack(
                store,
                Export(
                    workspace=args.workspace,
                    repo=args.repo,
                    revision=args.revision,
                    workflow_run_id=args.workflow_run_id,
                    run_attempt=args.run_attempt,
                    matrix=args.matrix,
                    shard=args.shard,
                    pytest_run_id=args.run_id,
                    pytest_exit=args.pytest_exit,
                ),
                args.output,
            )
            print(manifest.model_dump_json())
            return 0
        registry = Registry(store, args.workspace, args.repo)
        if args.command == "github":
            try:
                import httpx

                from flakydetector.ci_integration.github_history import import_actions
            except ImportError:
                print("Install the github extra to import Actions history.", file=sys.stderr)
                return 2
            token = os.environ.get(args.token_env, "")
            if not token:
                print("Expected a token in the selected environment variable.", file=sys.stderr)
                return 2
            try:
                with httpx.Client(
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28",
                    },
                    timeout=30,
                ) as client:
                    import_actions(
                        registry,
                        client,
                        workflow=args.workflow,
                        branch=args.branch,
                        event=args.event,
                        created=args.created,
                        limit=args.limit,
                    )
            except httpx.HTTPError as exc:
                print(
                    f"GitHub import interrupted ({type(exc).__name__}). Resume with the same command.",
                    file=sys.stderr,
                )
                return 2
        coverage = registry.coverage()
        print(json.dumps({"coverage": coverage.model_dump(), "jobs": registry.jobs()}))
        return 0 if coverage.is_complete else 2
    except (ValueError, OSError, sqlite3.Error, ParseError, BadZipFile) as exc:
        print(
            f"CI history operation failed ({type(exc).__name__}). Check input and job inventory.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
