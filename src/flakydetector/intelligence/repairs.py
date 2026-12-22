"""Review a local diff. Only trusted CI may run a separately committed revision."""

from __future__ import annotations

import argparse
import ast
import difflib
import hashlib
import os
import subprocess
import sys
import tempfile
from collections import defaultdict
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Annotated, Literal, Self
from uuid import uuid4

from pydantic import AwareDatetime, Field, model_validator

from flakydetector.analyzer.syntax import imports, resolve
from flakydetector.intelligence.evaluation import Hash, Identity, Sha, read_rows
from flakydetector.llm import AdvisoryRecord
from flakydetector.models.domain import ValueModel
from flakydetector.reporting.findings import digest
from flakydetector.runtime.models import ExecutionEvent
from flakydetector.runtime.monitors import attempts_from_events
from flakydetector.runtime.store import EvidenceStore
from flakydetector.security.privacy import safe_path

type Seed = Annotated[int, Field(ge=0, le=4294967295)]
type Arm = Literal["base", "patched"]


class Proposal(ValueModel):
    status: Literal["proposed"] = "proposed"
    workspace: Identity
    repo: Identity
    nodeid: str
    base: Sha
    original_file: Hash
    patched_file: Hash
    patch_sha256: Hash
    advisory_id: Identity
    evidence_ids: tuple[Identity, ...] = Field(min_length=1)
    event_ids: tuple[Identity, ...] = Field(min_length=1)

    @property
    def path(self) -> str:
        return safe_path(self.nodeid.partition("::")[0])


class Plan(ValueModel):
    proposal: Proposal
    patched: Sha
    reviewer: Identity
    seeds: tuple[Seed, ...] = Field(min_length=5, max_length=100)
    image: Identity
    environment: Identity
    timeout_seconds: int = Field(default=300, ge=1, le=3600)
    minimum_improvement: float = Field(default=0.2, gt=0, le=1)

    @model_validator(mode="after")
    def validate_pair(self) -> Self:
        if self.proposal.base == self.patched or len(set(self.seeds)) != len(self.seeds):
            raise ValueError("Require distinct commits and distinct paired seeds")
        return self

    @property
    def identity(self) -> str:
        return digest(self.model_dump(mode="json"))


class Trial(ValueModel):
    plan_id: Hash
    arm: Arm
    revision: Sha
    seed: Seed
    run_id: Identity
    context: Hash
    tests: int = Field(ge=1)
    outcome: Literal["passed", "failed", "error"]
    regression_passed: bool
    evidence_ids: tuple[Identity, ...] = Field(min_length=1)
    # Older stored trials predate recording the suite's time interval.
    started_at: AwareDatetime | None = None
    ended_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def validate_interval(self) -> Self:
        if (self.started_at is None) != (self.ended_at is None) or (
            self.started_at is not None
            and self.ended_at is not None
            and self.started_at > self.ended_at
        ):
            raise ValueError("Require a complete, ordered trial interval")
        return self


class Comparison(ValueModel):
    plan: Plan
    trials: tuple[Trial, ...]
    recurrence: Trial | None = None

    @model_validator(mode="after")
    def validate_trials(self) -> Self:
        rows = list(self.trials)
        if self.recurrence is not None:
            if self.recurrence.arm != "patched" or self.recurrence.outcome == "passed":
                raise ValueError("Recurrence must be a failed run of the reviewed patch")
            rows.append(self.recurrence)
        if len({r.run_id for r in rows}) != len(rows) or len(
            {(r.seed, r.arm) for r in self.trials}
        ) != len(self.trials):
            raise ValueError("Duplicate trial or run")
        for row in rows:
            if (
                row.plan_id != self.plan.identity
                or row.seed not in self.plan.seeds
                or row.revision
                != (self.plan.proposal.base if row.arm == "base" else self.plan.patched)
            ):
                raise ValueError("Trial does not match the approved matrix")
        if self.recurrence is not None:
            self._validate_recurrence(self.recurrence)
        return self

    def _validate_recurrence(self, later: Trial) -> None:
        if self._matrix_status() != "verified":
            raise ValueError("Recurrence requires a verified original matrix")
        original = next(t for t in self.trials if t.seed == later.seed and t.arm == "patched")
        if (
            later.context != original.context
            or later.tests != original.tests
            or not later.regression_passed
            or set(later.evidence_ids).intersection(e for t in self.trials for e in t.evidence_ids)
        ):
            raise ValueError("Recurrence requires independent evidence under the same conditions")
        ends = [t.ended_at for t in self.trials if t.ended_at is not None]
        if (
            len(ends) != len(self.trials)
            or later.started_at is None
            or later.started_at < max(ends)
        ):
            raise ValueError("Recurrence must follow the original matrix")

    def _matrix_status(self) -> Literal["insufficient_evidence", "rejected", "verified"]:
        pairs = {(t.seed, t.arm): t for t in self.trials}
        if len(pairs) != 2 * len(self.plan.seeds):
            return "insufficient_evidence"
        failures = 0
        for seed in self.plan.seeds:
            base, patched = pairs[seed, "base"], pairs[seed, "patched"]
            if (
                base.context != patched.context
                or base.tests != patched.tests
                or not base.regression_passed
            ):
                return "insufficient_evidence"
            if patched.outcome != "passed" or not patched.regression_passed:
                return "rejected"
            failures += base.outcome != "passed"
        # With no regressions, five discordant pairs give a one-sided sign-test p <= 1/32.
        if failures < 5:
            return "insufficient_evidence"
        return (
            "verified"
            if failures / len(self.plan.seeds) >= self.plan.minimum_improvement
            else "rejected"
        )

    @property
    def status(self) -> Literal["insufficient_evidence", "rejected", "verified", "reopened"]:
        if self.recurrence is not None:
            return "reopened"
        return self._matrix_status()


class Receipt(ValueModel):
    status: Literal["verified", "reopened", "insufficient_evidence", "rejected"]
    comparison: Comparison

    @model_validator(mode="after")
    def derived_status(self) -> Self:
        if self.status != self.comparison.status:
            raise ValueError("Recorded status disagrees with the paired evidence")
        return self


def _written_names(target: ast.expr) -> Iterator[str]:
    # A write to a member or item can also change the value seen by a check.
    if isinstance(target, ast.Name):
        yield target.id
    elif isinstance(target, (ast.Subscript, ast.Attribute, ast.Starred)):
        yield from _written_names(target.value)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for element in target.elts:
            yield from _written_names(element)


def _bindings(node: ast.stmt | ast.expr) -> Iterator[str]:
    if isinstance(node, (ast.Assign, ast.Delete)):
        for target in node.targets:
            yield from _written_names(target)
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
        yield from _written_names(node.target)
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        yield node.name
    elif isinstance(node, (ast.Import, ast.ImportFrom)):
        for alias in node.names:
            yield alias.asname or alias.name.split(".")[0]


def _protected(source: str, nodeid: str) -> tuple[str, list[str]]:
    module = ast.parse(source)
    body = module.body
    target: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | None = None
    for part in nodeid.split("[", 1)[0].split("::")[1:]:
        matches = [
            n
            for n in body
            if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and n.name == part
        ]
        if len(matches) != 1:
            raise ValueError("Test missing or ambiguous")
        target = matches[0]
        body = target.body
    if not isinstance(target, (ast.FunctionDef, ast.AsyncFunctionDef)):
        raise ValueError("Expected an exact test node ID")
    checks: list[ast.stmt | ast.expr] = []
    definitions: dict[str, list[ast.stmt | ast.expr]] = defaultdict(list)
    aliases = {**imports(module), **imports(target)}
    # Include simple aliases of an assertion method or a mutable input.
    for statement in target.body:
        if isinstance(statement, ast.Assign) and isinstance(
            statement.value, (ast.Name, ast.Attribute)
        ):
            for lhs in statement.targets:
                if isinstance(lhs, ast.Name):
                    aliases.setdefault(lhs.id, resolve(statement.value, aliases))
    for n in ast.walk(target):
        if not isinstance(n, (ast.stmt, ast.expr)) or n is target:
            continue
        for bound in _bindings(n):
            definitions[bound].append(n)
            # A write through an alias may affect the original.
            if bound in aliases:
                definitions[aliases[bound].partition(".")[0]].append(n)
        if isinstance(n, ast.Call):
            name = resolve(n.func, aliases).split(".")[-1]
            if name in {
                "skip",
                "skipif",
                "xfail",
                "skipTest",
                "retry",
                "rerun",
                "flaky",
                "suppress",
                "expectedFailure",
            }:
                raise ValueError("Skip, suppression or retry needs manual remediation")
            if name.startswith("assert") or name in {"fail", "raises", "warns"}:
                checks.append(n)
        if isinstance(
            n,
            (
                ast.Assert,
                ast.Raise,
                ast.Return,
                ast.Try,
                ast.TryStar,
                ast.If,
                ast.For,
                ast.AsyncFor,
                ast.While,
                ast.With,
                ast.AsyncWith,
                ast.Match,
            ),
        ):
            checks.append(n)

    # Follow local definitions transitively, including rebinding and aliases.
    # Protect every potential writer, even when a precise reaching definition
    # cannot be determined statically. Unrelated setup can still change.
    protected = set(checks)
    # Include the values that determine whether a guarded check runs at all.
    pending = checks.copy()
    while pending:
        for use in ast.walk(pending.pop()):
            if isinstance(use, ast.Name) and isinstance(use.ctx, ast.Load):
                for writer in definitions.pop(use.id, ()):
                    if writer not in protected:
                        protected.add(writer)
                        pending.append(writer)
    ordered = sorted((node.lineno, node.col_offset, ast.dump(node)) for node in protected)
    target.body = []
    return ast.dump(module), [dump for _, _, dump in ordered]


def checked_diff(before: str, after: str, nodeid: str) -> str:
    if before == after or not before.endswith("\n") or not after.endswith("\n"):
        raise ValueError("Expected distinct newline-terminated Python files")
    if _protected(before, nodeid) != _protected(after, nodeid):
        raise ValueError("Change outside the test, modified check or control flow")
    path = safe_path(nodeid.partition("::")[0])
    return "".join(
        difflib.unified_diff(
            before.splitlines(True),
            after.splitlines(True),
            fromfile="a/" + path,
            tofile="b/" + path,
        )
    )


def sha(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


def propose(
    advice: AdvisoryRecord, before: str, events: Sequence[ExecutionEvent]
) -> tuple[Proposal, str]:
    if advice.status != "ok" or not advice.analysis or not advice.analysis.fixed_code:
        raise ValueError("An explicit complete-file suggestion is required")
    failures = [
        a
        for a in attempts_from_events(events)
        if a.nodeid == advice.nodeid
        and a.repo == advice.repo
        and a.provenance.source_hash == advice.source_hash
        and a.provenance.environment_hash == advice.environment_hash
        and a.source_file_hash == sha(before)
        and a.comparison_status == "compatible"
        and a.outcome in {"failed", "error"}
    ]
    if not failures or len({(a.workspace, a.provenance.revision) for a in failures}) != 1:
        raise ValueError("Expected matching failure evidence for one clean revision")
    after = advice.analysis.fixed_code
    patch = checked_diff(before, after, advice.nodeid)
    return Proposal(
        workspace=failures[0].workspace,
        repo=advice.repo,
        nodeid=advice.nodeid,
        base=failures[0].provenance.revision,
        original_file=sha(before),
        patched_file=sha(after),
        patch_sha256=sha(patch),
        advisory_id=advice.identity,
        evidence_ids=advice.analysis.evidence_ids,
        event_ids=tuple(e for a in failures for e in a.event_ids),
    ), patch


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, timeout=30).decode()


def check_checkout(root: Path, plan: Plan, arm: Arm) -> str:
    p = plan.proposal
    revision = p.base if arm == "base" else plan.patched
    if _git(root, "rev-parse", "HEAD").strip() != revision or _git(root, "status", "--porcelain"):
        raise ValueError("Require a clean checkout of the approved revision")
    if _git(root, "diff", "--name-only", "-z", p.base, plan.patched, "--") != p.path + "\0":
        raise ValueError("Only the selected test file may change")
    before = _git(root, "show", p.base + ":" + p.path)
    after = _git(root, "show", plan.patched + ":" + p.path)
    if (
        sha(before) != p.original_file
        or sha(after) != p.patched_file
        or sha(checked_diff(before, after, p.nodeid)) != p.patch_sha256
    ):
        raise ValueError("Committed changes do not match the reviewed diff")
    return revision


def summarize(
    plan: Plan, arm: Arm, seed: int, run_id: str, events: Sequence[ExecutionEvent], code: int
) -> Trial:
    p = plan.proposal
    revision = p.base if arm == "base" else plan.patched
    attempts = attempts_from_events(events)
    target = [a for a in attempts if a.nodeid == p.nodeid]
    if (
        code not in (0, 1)
        or any(e.phase == "session" for e in events)
        or len(target) != 1
        or len({a.nodeid for a in attempts}) != len(attempts)
        or any(
            a.attempt != 1
            or a.outcome not in {"passed", "failed", "error"}
            or (a.workspace, a.repo, a.run_id) != (p.workspace, p.repo, run_id)
            or a.provenance != target[0].provenance
            for a in attempts
        )
    ):
        raise ValueError("Require one complete first attempt per test without skips or retries")
    t = target[0]
    context = t.provenance.components
    if (
        t.outcome not in ("passed", "failed", "error")
        or t.comparison_status != "compatible"
        or t.provenance.revision != revision
        or t.source_file_hash != (p.original_file if arm == "base" else p.patched_file)
        or context["seed"] != digest(str(seed))
        or context["image"] != plan.image
        or context["external_state"] != digest(plan.environment)
        or (code == 0) != all(a.outcome == "passed" for a in attempts)
    ):
        raise ValueError("Mismatched provenance or unexplained pytest exit")
    return Trial(
        plan_id=plan.identity,
        arm=arm,
        revision=revision,
        seed=seed,
        run_id=run_id,
        context=digest([context, t.provenance.environment_hash, [a.nodeid for a in attempts]]),
        tests=len(attempts),
        outcome=t.outcome,
        regression_passed=all(a.outcome == "passed" for a in attempts if a.nodeid != p.nodeid),
        evidence_ids=t.event_ids,
        started_at=min(a.started_at for a in attempts),
        ended_at=max(a.ended_at for a in attempts),
    )


def run_arm(
    plan: Plan, root: Path, arm: Arm, seed: int, *, trusted_ci: bool, approved: str
) -> Trial:
    if (
        not trusted_ci
        or os.getenv("CI", "").lower() != "true"
        or approved != plan.identity
        or seed not in plan.seeds
    ):
        raise ValueError("Only an explicitly approved matrix cell in trusted CI may run")
    revision = check_checkout(root, plan, arm)
    run_id = str(uuid4())
    p = plan.proposal
    with tempfile.TemporaryDirectory() as directory:
        db = EvidenceStore(Path(directory) / "paired.db")
        command = [
            sys.executable,
            "-m",
            "pytest",
            "--rootdir=.",
            "-p",
            "no:cacheprovider",
            "--flaky-trail",
            # A separate existing path can change pytest config discovery.
            f"--flaky-trail-db={db.path}",
            "--flaky-trail-workspace",
            p.workspace,
            "--flaky-trail-repo",
            p.repo,
            "--flaky-trail-revision",
            revision,
            "--flaky-trail-env",
            plan.environment,
            "--flaky-trail-image",
            plan.image,
            "--flaky-trail-seed-id",
            str(seed),
        ]
        code = subprocess.run(
            command,
            cwd=root,
            env={
                **os.environ,
                "PYTHONHASHSEED": str(seed),
                "FLAKY_RUN_ID": run_id,
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            timeout=plan.timeout_seconds,
            check=False,
        ).returncode
        rows, cursor = db.page(workspace=p.workspace, repo=p.repo, run_id=run_id, limit=10000)
        if cursor is not None:
            raise ValueError("Incomplete replay. Use a smaller, predeclared full regression suite")
        return summarize(plan, arm, seed, run_id, rows, code)


def load[T: ValueModel](path: Path, model: type[T]) -> T:
    return model.model_validate_json(path.read_bytes())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    parser.add_argument("--output", type=Path, required=True)
    proposal = sub.add_parser("propose")
    for arg in ("source", "advisory", "events", "diff"):
        proposal.add_argument("--" + arg, type=Path, required=True)
    review = sub.add_parser("review")
    review.add_argument("--proposal", type=Path, required=True)
    for arg in ("patched", "reviewer", "image", "environment", "approve-diff-sha256"):
        review.add_argument("--" + arg, required=True)
    review.add_argument("--seed", action="append", type=int, required=True)
    review.add_argument("--minimum-improvement", type=float, required=True)
    review.add_argument("--timeout-seconds", type=int, default=300)
    run = sub.add_parser("run")
    run.add_argument("--trusted-ci", action="store_true")
    run.add_argument("--approved-plan", required=True)
    run.add_argument("--root", type=Path, required=True)
    run.add_argument("--arm", choices=["base", "patched"], required=True)
    run.add_argument("--seed", type=int, required=True)
    verify = sub.add_parser("verify")
    for cmd in (run, verify):
        cmd.add_argument("--plan", type=Path, required=True)
    verify.add_argument("--trial", type=Path, action="append", required=True)
    verify.add_argument("--recurrence", type=Path)
    args = parser.parse_args()
    try:
        result: ValueModel
        if args.action == "propose":
            result, patch = propose(
                load(args.advisory, AdvisoryRecord),
                args.source.read_bytes().decode(),
                read_rows(args.events, ExecutionEvent),
            )
            with args.diff.open("x", encoding="utf-8") as out:
                out.write(patch)
        elif args.action == "review":
            p = load(args.proposal, Proposal)
            if args.approve_diff_sha256 != p.patch_sha256:
                raise ValueError("Approve the exact diff")
            result = Plan(
                proposal=p,
                patched=args.patched,
                reviewer=args.reviewer,
                image=args.image,
                environment=args.environment,
                seeds=tuple(args.seed),
                minimum_improvement=args.minimum_improvement,
                timeout_seconds=args.timeout_seconds,
            )
            print(result.identity)
        elif args.action == "run":
            result = run_arm(
                load(args.plan, Plan),
                args.root,
                args.arm,
                args.seed,
                trusted_ci=args.trusted_ci,
                approved=args.approved_plan,
            )
        else:
            comparison = Comparison(
                plan=load(args.plan, Plan),
                trials=tuple(load(t, Trial) for t in args.trial),
                recurrence=load(args.recurrence, Trial) if args.recurrence else None,
            )
            result = Receipt(comparison=comparison, status=comparison.status)
            print(result.status)
        with args.output.open("x", encoding="utf-8") as out:
            out.write(result.model_dump_json() + "\n")
        if isinstance(result, Receipt) and result.status != "verified":
            raise SystemExit(2 if result.status == "insufficient_evidence" else 1)
    except (ValueError, OSError, SyntaxError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
