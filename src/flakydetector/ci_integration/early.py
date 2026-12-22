"""Advisory repeats of changed tests. Both checkouts must be trusted to execute."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Literal
from uuid import uuid4

from pydantic import TypeAdapter

from flakydetector.changed import changed_selection
from flakydetector.models.domain import ValueModel
from flakydetector.runtime.monitors import attempts_from_events
from flakydetector.runtime.store import EvidenceStore


class Pilot(ValueModel):
    status: Literal["observed", "no_changes", "insufficient_evidence"] = "insufficient_evidence"
    reason: str
    experiment_id: str
    selected: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    available: int = 0
    completed: int = 0
    first_outcomes: dict[str, list[str]]
    runtime_skip_safe: Literal[False] = False


def _pytest(root: Path, args: list[str], deadline: float, **variables: str) -> int:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--rootdir=.",
            "-q",
            "-p",
            "no:cacheprovider",
            "--maxfail=0",
            *args,
        ],
        cwd=root,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **variables},
        timeout=remaining,
        check=False,
    ).returncode


def _collect(root: Path, target: Path, deadline: float) -> dict[str, list[str]] | None:
    code = _pytest(
        root,
        ["--collect-only", "-p", "flakydetector.ci_integration.collect"],
        deadline,
        FD_COLLECTION_FILE=str(target),
    )
    if code not in {0, 5} or not target.exists():
        return None
    entries = TypeAdapter(list[tuple[str, list[str]]]).validate_json(target.read_bytes())
    by_nodeid = dict(entries)
    return by_nodeid if len(by_nodeid) == len(entries) else None


def run_pilot(
    base: Path, head: Path, repo: str, *, repeats: int, seconds: int, maximum: int
) -> Pilot:
    if not 2 <= repeats <= 5 or not 1 <= maximum <= 100 or not 1 <= seconds <= 900:
        raise ValueError("Expected 2–5 executions, 1–100 tests and 1–900 seconds")
    experiment = "early:" + uuid4().hex
    deadline = monotonic() + seconds
    observations: dict[str, list[str]] = {}
    result = Pilot(experiment_id=experiment, reason="collection_failed", first_outcomes={})
    try:
        with TemporaryDirectory(prefix="fd-early-") as work:
            root = Path(work)
            current = _collect(head, root / "head.json", deadline)
            if current is None:
                return result
            original = _collect(base, root / "base.json", deadline)
            broad = original is None
            removed = sorted(set(original or ()) - set(current))
            paths = {node.split("::", 1)[0]: "" for node in current}
            try:
                revision = subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=base, text=True, timeout=10
                ).strip()
                subset, _ = changed_selection(head, revision, paths)
            except (ValueError, subprocess.SubprocessError):
                subset = None
            added = set(current) - set(original or ())
            previous = original or {}
            fixture_changes = {
                node for node in current if node in previous and current[node] != previous[node]
            }
            # Changed files include all their collected parameter variants. Shared
            # fixtures, deleted files and unknown dependencies widen the selection.
            broad |= subset is None
            changed = set(subset or {})
            selected = sorted(
                (
                    node
                    for node in current
                    if broad
                    or node in added
                    or node in fixture_changes
                    or node.split("::", 1)[0] in changed
                ),
                key=lambda node: (node not in added, node not in fixture_changes, node),
            )
            truncated = len(selected) > maximum
            selected = selected[:maximum]
            observations = {node: [] for node in selected}
            result = result.model_copy(
                update={
                    "selected": tuple(selected),
                    "available": len(current),
                    "removed": tuple(removed),
                    "first_outcomes": observations,
                    "reason": "budget_exhausted",
                }
            )
            if not selected:
                return result.model_copy(
                    update={
                        "status": "insufficient_evidence" if broad else "no_changes",
                        "reason": "empty_selection",
                    }
                )
            # No regular-history connection or CI importer is used for experiments.
            path = root / "pilot.db"
            db = EvidenceStore(path)
            for i in range(repeats):
                run_id = f"{experiment}:{i}"
                code = _pytest(
                    head,
                    [
                        "--flaky-trail",
                        # A separate existing path can change pytest config discovery.
                        f"--flaky-trail-db={path}",
                        "--flaky-trail-repo",
                        repo,
                        "--flaky-trail-experiment",
                        experiment,
                        "--",
                        *selected,
                    ],
                    deadline,
                    FLAKY_RUN_ID=run_id,
                )
                rows, cursor = db.page(workspace="local", repo=repo, run_id=run_id, limit=10000)
                attempts = attempts_from_events(rows)
                outcomes = {a.nodeid: a.outcome for a in attempts if a.attempt == 1 and a.complete}
                if (
                    code not in {0, 1}
                    or cursor is not None
                    or set(outcomes) != set(selected)
                    or any(row.phase == "session" for row in rows)
                    or any(not a.complete for a in attempts)
                ):
                    return result.model_copy(update={"reason": "incomplete_execution"})
                for node, outcome in outcomes.items():
                    observations[node].append(outcome)
                result = result.model_copy(update={"completed": i + 1})
            if truncated or monotonic() > deadline:
                return result
            if broad:
                return result.model_copy(update={"reason": "conservative_expansion"})
            return result.model_copy(
                update={"status": "observed", "reason": "requested_repeats_finished"}
            )
    except (TimeoutError, subprocess.TimeoutExpired):
        return result.model_copy(update={"reason": "budget_exhausted"})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trusted-ci", action="store_true", required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seconds", type=int, default=300)
    parser.add_argument("--max-tests", type=int, default=20)
    args = parser.parse_args(argv)
    if os.environ.get("CI") != "true":
        parser.error("Use a disposable CI job with trusted checkouts")
    result = run_pilot(
        args.base.resolve(),
        Path.cwd(),
        args.repo,
        repeats=args.repeats,
        seconds=args.seconds,
        maximum=args.max_tests,
    )
    args.output.write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")
    varied = sum(len(set(values)) > 1 for values in result.first_outcomes.values())
    summary = (
        f"### Advisory repeats — {result.status}\n\n"
        f"Selected {len(result.selected)} of {result.available} tests. "
        f"Removed {len(result.removed)} node IDs. Completed {result.completed}/{args.repeats} rounds. "
        f"Different first outcomes for {varied} tests. Reason `{result.reason}`. "
        "Full regression remains required.\n"
    )
    print(summary)
    if filename := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(filename).open("a", encoding="utf-8") as stream:
            stream.write(summary)
    return 2 if result.status == "insufficient_evidence" else 0


if __name__ == "__main__":
    raise SystemExit(main())
