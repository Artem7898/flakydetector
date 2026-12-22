"""Blind source review and independently observed, first-attempt outcomes."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import random
import sqlite3
import subprocess
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from contextlib import closing
from datetime import UTC, date
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import Field, model_validator

from flakydetector.application import AnalyzeService
from flakydetector.ci_integration.registry import ci_coverage, ci_run_ids
from flakydetector.dataset.benchmark import NormalizeNames
from flakydetector.dataset.records import DatasetRecord
from flakydetector.models.domain import ValueModel
from flakydetector.reporting.catalog import RULES, RULESET_VERSION
from flakydetector.reporting.findings import digest
from flakydetector.runtime.models import Attempt, ExecutionEvent
from flakydetector.runtime.monitors import attempts_from_events, compatible
from flakydetector.security.privacy import safe_path
from flakydetector.utils.provenance import PROVENANCE_VERSION

type Split = Literal["train", "validation", "calibration", "test"]
type Identity = Annotated[str, Field(pattern=r"^\S{1,128}$")]
type Sha = Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]
type Hash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
RULE_IDS = frozenset(r.id for r in RULES.values())


def read_rows[T: ValueModel](path: Path, schema: type[T]) -> list[T]:
    with path.open(encoding="utf-8") as stream:
        return [schema.model_validate_json(line) for line in stream if line.strip()]


def write_rows(path: Path, rows: Iterable[ValueModel]) -> None:
    text = "".join(row.model_dump_json() + "\n" for row in rows)
    path.write_text(text, encoding="utf-8")


class Snapshot(ValueModel):
    repository: Identity
    revision: Sha
    permission: str = Field(min_length=3)
    selection: str = Field(min_length=8)
    start: date
    end: date
    split: Split
    path: str
    source: str = Field(max_length=1_000_000)
    source_sha256: Hash

    @model_validator(mode="after")
    def validate_snapshot(self) -> Self:
        if safe_path(self.path) != self.path or not self.path.endswith(".py"):
            raise ValueError("Expected a canonical Python source path")
        if (
            not self.permission.strip()
            or not self.selection.strip()
            or self.start > self.end
            or hashlib.sha256(self.source.encode()).hexdigest() != self.source_sha256
        ):
            raise ValueError("Invalid study period or source hash")
        return self

    @property
    def identity(self) -> str:
        return digest(self.model_dump(mode="json"))

    def templates(self) -> set[str]:
        try:
            module = ast.parse(self.source)
        except SyntaxError:
            return set()  # Retain in coverage as incomplete.
        return {
            digest(ast.dump(NormalizeNames().visit(n)))
            for n in ast.walk(module)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test")
        }


def check_splits(cases: Sequence[Snapshot]) -> None:
    if not cases or len({(c.repository, c.revision, c.path) for c in cases}) != len(cases):
        raise ValueError("Study needs unique snapshots")
    owners: dict[str, Split] = {}
    for case in cases:
        for key in {case.repository.casefold(), case.source_sha256, *case.templates()}:
            if owners.setdefault(key, case.split) != case.split:
                raise ValueError("Repository, source or normalized test crosses study splits")
    earlier = [c.end for c in cases if c.split != "test"]
    if earlier and any(c.split == "test" and c.start <= max(earlier) for c in cases):
        raise ValueError("Test window must follow the development windows")


class Review(ValueModel):
    case_id: Hash
    reviewer: Identity
    rules: frozenset[str] | None
    note: str

    @model_validator(mode="after")
    def validate_rules(self) -> Self:
        if self.rules is not None and not self.rules <= RULE_IDS:
            raise ValueError("Unknown static rule")
        return self


def adjudicate(cases: Sequence[Snapshot], reviews: Sequence[Review]) -> dict[str, Review]:
    """The first two ballots are blind. A third ballot resolves disagreement only."""
    votes: dict[str, list[Review]] = defaultdict(list)
    for vote in reviews:
        if not vote.note.strip():
            raise ValueError("A review needs a reason, including for unknown labels")
        votes[vote.case_id].append(vote)
    if set(votes) != {c.identity for c in cases}:
        raise ValueError("Review snapshot IDs differ")
    decisions: dict[str, Review] = {}
    for key, rows in votes.items():
        if len(rows) < 2 or len({v.reviewer.casefold() for v in rows}) != len(rows):
            raise ValueError("Distinct reviewers are required")
        if len(rows) != (2 if rows[0].rules == rows[1].rules else 3):
            raise ValueError("A third reviewer must adjudicate disagreements only")
        decisions[key] = rows[-1]
    return decisions


def matrix(tp: int, fp: int, fn: int, tn: int) -> dict[str, int | float | None]:
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
    }


def rule_report(cases: Sequence[Snapshot], votes: Sequence[Review]) -> dict[str, Any]:
    check_splits(cases)
    decisions = adjudicate(cases, votes)
    tests = [c for c in cases if c.split == "test"]
    if not tests:
        raise ValueError("No held-out cases")
    # Counts per repository are the sampling units in the cluster bootstrap.
    by_project: dict[str, Counter[str]] = defaultdict(Counter)
    by_rule: dict[str, Counter[str]] = defaultdict(Counter)
    excluded: dict[str, str] = {}
    for case in tests:
        expected = decisions[case.identity].rules
        response = AnalyzeService().analyze({case.path: case.source})
        if expected is None or response.status != "ok":
            excluded[case.identity] = "unknown" if expected is None else "incomplete"
            continue
        predicted = {f.rule_id for f in response.findings}
        for rule in RULE_IDS:
            outcome = ("t" if (rule in expected) == (rule in predicted) else "f") + (
                "p" if rule in predicted else "n"
            )
            by_project[case.repository][outcome] += 1
            by_rule[rule][outcome] += 1

    def summary(counts: Counter[str]) -> dict[str, int | float | None]:
        return matrix(counts["tp"], counts["fp"], counts["fn"], counts["tn"])

    projects = [by_project[name] for name in sorted(by_project)]
    intervals: dict[str, list[float] | None] = {}
    rng = random.Random(42)
    draws = (
        [summary(sum(rng.choices(projects, k=len(projects)), Counter[str]())) for _ in range(1000)]
        if len(projects) > 1
        else []
    )
    for field in ("precision", "recall"):
        values = sorted(float(v) for row in draws if (v := row[field]) is not None)
        intervals[field] = [values[24], values[974]] if len(values) == 1000 else None
    return {
        "ruleset_version": RULESET_VERSION,
        "unit": "file × rule",
        "heldout_files": len(tests),
        "coverage": 1 - len(excluded) / len(tests),
        "excluded": excluded,
        "overall": summary(sum(projects, Counter[str]())),
        "cluster_95": intervals,
        "by_rule": {key: summary(row) for key, row in sorted(by_rule.items())},
        "by_repository": {key: summary(row) for key, row in sorted(by_project.items())},
        "review_attestations": [r.model_dump(mode="json") for r in votes],
        "study_ids": [c.identity for c in cases],
    }


class Observation(ValueModel):
    case: Snapshot
    record: DatasetRecord
    run_ids: tuple[str, ...] = Field(min_length=5)
    reviewers: tuple[Identity, ...] = Field(min_length=2)

    @model_validator(mode="after")
    def matching(self) -> Self:
        r = self.record
        if (
            r.repo != self.case.repository
            or r.source_code != self.case.source
            or r.nodeid.partition("::")[0] != self.case.path
            or r.runs_total != len(set(self.run_ids))
            or r.runs_total != len(self.run_ids)
            or len({x.casefold() for x in self.reviewers}) != len(self.reviewers)
        ):
            raise ValueError("Study observation identity mismatch")
        return self


def _initial_ci_runs(
    registry: Path, events: Sequence[ExecutionEvent], *, workspace: str, repo: str
) -> dict[str, str]:
    """Verify the entire exported CI population before selecting first attempts."""
    exported = {event.event_id: event for event in events}
    if len(exported) != len(events):
        raise ValueError("Duplicate event in CI export")
    with closing(sqlite3.connect(registry.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        # A single SQLite read snapshot covers inventory, retention and event data.
        db.execute("BEGIN")
        mapping = ci_run_ids(db, workspace=workspace, repo=repo)
        if not mapping or any(
            e.workspace != workspace or e.repo != repo or e.run_id not in mapping for e in events
        ):
            raise ValueError("Unregistered CI jobs or mixed export scope")
        if not ci_coverage(db, workspace=workspace, repo=repo).is_complete:
            raise ValueError("Incomplete CI history. Check retained events and pending imports.")
        initial: dict[str, str] = {}
        rows = db.execute(
            """SELECT e.event_id, e.payload, j.run_attempt FROM ci_jobs j
               JOIN execution_events e ON e.workspace=j.workspace AND e.repo=j.repo
                 AND json_extract(e.payload,'$.run_id')=j.run_id
               WHERE j.workspace=? AND j.repo=?""",
            (workspace, repo),
        )
        for event_id, payload, attempt in rows:
            stored = ExecutionEvent.model_validate_json(payload)
            # The evidence CLI omits tracebacks. Match all other fields, including
            # adjacent tests, later attempts and shards, independently of row order.
            if exported.pop(event_id, None) != stored.model_copy(update={"traceback": None}):
                raise ValueError("CI export differs from registered events")
            if attempt == 1:
                initial[stored.run_id] = mapping[stored.run_id]
        if exported:
            raise ValueError("Unexpected events in CI export")
    return initial


def canonical_runs(
    attempts: list[Attempt], registry: Path | None, *, events: Sequence[ExecutionEvent] = ()
) -> dict[str, Attempt]:
    if not attempts:
        return {}
    if registry is None:
        if any(a.run_id.startswith("gha:") for a in attempts):
            raise ValueError("Imported CI events require --registry")
        if len({a.run_id for a in attempts}) != len(attempts):
            raise ValueError("Duplicate local run identity")
        return {a.run_id: a for a in attempts}
    initial = _initial_ci_runs(
        registry, events, workspace=attempts[0].workspace, repo=attempts[0].repo
    )
    selected: dict[str, Attempt] = {}
    for a in attempts:
        if a.run_id not in initial:
            continue
        key = initial[a.run_id]
        prior = selected.setdefault(key, a)
        if (
            prior.outcome != a.outcome
            or compatible(prior.provenance, a.provenance) != "compatible"
            or prior.source_file_hash != a.source_file_hash
        ):
            raise ValueError("Conflicting first outcomes in one workflow")
    return selected


def observe(
    case: Snapshot,
    nodeid: str,
    events: Sequence[ExecutionEvent],
    reviews: Sequence[Review],
    *,
    registry: Path | None = None,
) -> Observation:
    decision = adjudicate([case], reviews)[case.identity]
    if decision.rules is None:
        raise ValueError("Unresolved source review")
    executions = [a for a in attempts_from_events(events) if a.nodeid == nodeid]
    attempts = [
        a
        for a in executions
        if a.attempt == 1 and a.complete and a.outcome in {"passed", "failed", "error"}
    ]
    runs = canonical_runs(attempts, registry, events=events)
    if len(runs) < 5:
        raise ValueError("Need at least five distinct first outcomes")
    attempts = list(runs.values())
    first = attempts[0]
    p = first.provenance
    if any(
        a.workspace != first.workspace
        or a.repo != case.repository
        or a.provenance.revision != case.revision
        or a.source_file_hash != case.source_sha256
        or compatible(p, a.provenance) != "compatible"
        or not case.start <= a.started_at.astimezone(UTC).date() <= case.end
        for a in attempts
    ):
        raise ValueError("Incomparable test, source, period or environment")
    passed = sum(a.outcome == "passed" for a in attempts)
    failed = len(attempts) - passed
    record = DatasetRecord(
        repo=case.repository,
        nodeid=nodeid,
        source_hash=p.source_hash,
        environment_hash=p.environment_hash,
        provenance_version=PROVENANCE_VERSION,
        passed=passed,
        failed=failed,
        ignored=len(executions) - len(attempts),
        runs_total=len(attempts),
        reviewed=True,
        review_notes=decision.note,
        source_code=case.source,
        label=1 if passed and failed else 0,
        observation="observed_flaky"
        if passed and failed
        else "observed_fail"
        if failed
        else "observed_pass",
    )
    return Observation(
        case=case,
        record=record.model_copy(update={"snapshot_sha256": record.snapshot_fingerprint()}),
        run_ids=tuple(runs),
        reviewers=tuple(r.reviewer for r in reviews),
    )


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    export = sub.add_parser("export")
    export.add_argument("--root", type=Path, required=True)
    export.add_argument("--path", action="append", required=True)
    for name in ("repository", "revision", "permission", "selection", "start", "end", "split"):
        export.add_argument("--" + name, required=True)
    for action in ("ballot", "score", "observe"):
        parser = sub.add_parser(action)
        parser.add_argument("--cases", type=Path, required=True)
        if action == "ballot":
            parser.add_argument("--reviewer", required=True)
        else:
            parser.add_argument("--review", type=Path, action="append", required=True)
        if action == "observe":
            parser.add_argument("--nodeid", required=True)
            parser.add_argument("--events", type=Path, required=True)
            parser.add_argument("--registry", type=Path)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    try:
        if args.action == "export":
            snapshots: list[Snapshot] = []
            for name in args.path:
                safe_path(name)
                path = (args.root / name).resolve()
                if not path.is_relative_to(args.root.resolve()) or path.suffix != ".py":
                    raise ValueError("Expected a source file inside the study root")
                data = path.read_bytes()
                snapshot = Snapshot(
                    repository=args.repository,
                    revision=args.revision,
                    permission=args.permission,
                    selection=args.selection,
                    split=args.split,
                    path=name,
                    source=data.decode(),
                    source_sha256=hashlib.sha256(data).hexdigest(),
                    start=date.fromisoformat(args.start),
                    end=date.fromisoformat(args.end),
                )
                if (args.root / ".git").exists():
                    committed = subprocess.check_output(
                        ["git", "show", f"{snapshot.revision}:{snapshot.path}"],
                        cwd=args.root,
                        timeout=30,
                    )
                    if data != committed:
                        raise ValueError("Source differs from the recorded revision")
                snapshots.append(snapshot)
            check_splits(snapshots)
            write_rows(args.output, snapshots)
            return
        cases = read_rows(args.cases, Snapshot)
        check_splits(cases)
        if args.action == "ballot":
            write_rows(
                args.output,
                (
                    Review(case_id=c.identity, reviewer=args.reviewer, rules=None, note="")
                    for c in cases
                ),
            )
            return
        votes = [r for path in args.review for r in read_rows(path, Review)]
        if args.action == "score":
            args.output.write_text(json.dumps(rule_report(cases, votes), indent=2) + "\n")
        else:
            if len(cases) != 1:
                raise ValueError("Observe one file at a time")
            write_rows(
                args.output,
                [
                    observe(
                        cases[0],
                        args.nodeid,
                        read_rows(args.events, ExecutionEvent),
                        votes,
                        registry=args.registry,
                    )
                ],
            )
    except (OSError, ValueError, SyntaxError, sqlite3.Error, subprocess.SubprocessError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
