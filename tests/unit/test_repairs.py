"""Synthetic traces and subprocess doubles. No suggested code is executed."""

import inspect
import json
import sys
from datetime import timedelta
from pathlib import Path
from textwrap import dedent
from types import SimpleNamespace

import pytest

from flakydetector.intelligence import repairs as fix
from flakydetector.intelligence import verified_rag as rag
from flakydetector.intelligence.evaluation import write_rows
from flakydetector.llm import AdvisoryRecord, Explanation
from flakydetector.reporting.findings import digest
from flakydetector.runtime.store import EvidenceStore
from tests.unit.test_product_core import NOW, context, events

BEFORE = "def test_x():\n    clock.sleep(1)\n    assert done()\n"
AFTER = BEFORE.replace("clock.sleep(1)", "wait_for_completion()")
NODE = "test_x.py::test_x"
NEW = "d" * 40
BASE = "c" * 40


def advisory():
    return AdvisoryRecord(
        identity="fixture",
        repo="a/b",
        nodeid=NODE,
        source_hash="a" * 64,
        environment_hash="b" * 64,
        model="unit-test",
        status="ok",
        analysis=Explanation(
            root_cause_hypothesis="timing",
            explanation="A fixed delay",
            fix_strategy="Wait explicitly",
            evidence_ids=("source",),
            fixed_code=AFTER,
        ),
    )


def initial():
    return [e.model_copy(update={"source_file_hash": fix.sha(BEFORE)}) for e in events("failed")]


def plan():
    p, _ = fix.propose(advisory(), BEFORE, initial())
    return fix.Plan(
        proposal=p,
        patched=NEW,
        seeds=(1, 2, 3, 4, 5),
        image="test-image",
        reviewer="owner",
        environment="test-env",
    )


def rows(p, arm, seed, run_id, failed, when=NOW):
    revision = BASE if arm == "base" else NEW
    file_hash = p.proposal.original_file if arm == "base" else p.proposal.patched_file
    provenance = context(
        revision=revision,
        components={
            **context().components,
            "seed": digest(str(seed)),
            "image": p.image,
            "external_state": digest(p.environment),
        },
    )
    return [
        e.model_copy(update={"source_file_hash": file_hash})
        for e in events(
            "failed" if failed else "passed", run=run_id, provenance=provenance, when=when
        )
        + events(
            node="test_y.py::test_y",
            run=run_id,
            invocation="other",
            provenance=provenance,
            when=when,
        )
    ]


def trial(p, arm, seed, failed=None, run_id=None, *, when=NOW):
    if failed is None:
        failed = arm == "base"
    rid = run_id or f"{arm}-{seed}"
    return fix.summarize(p, arm, seed, rid, rows(p, arm, seed, rid, failed, when), int(failed))


def recurrence(p):
    return trial(p, "patched", 1, True, "later", when=NOW + timedelta(days=1))


def complete(p):
    return [trial(p, arm, i) for i in p.seeds for arm in ("base", "patched")]


def checked(p, trials, recurrence=None):
    comparison = fix.Comparison(plan=p, trials=trials, recurrence=recurrence)
    return fix.Receipt(comparison=comparison, status=comparison.status)


@pytest.mark.parametrize(
    "after",
    [
        BEFORE,
        "pass\n",
        BEFORE.replace("assert done()", "pass"),
        BEFORE.replace("assert done()", "assert True"),
        BEFORE.replace("clock.sleep(1)", "pytest.skip('ignored')"),
        BEFORE.replace("clock.sleep(1)", "return"),
        "@pytest.mark.xfail\n" + BEFORE,
        "import arbitrary\n" + AFTER,
        BEFORE.replace("clock.sleep(1)", "for _ in range(5): work()"),
    ],
)
def test_no_weakening_or_retry(after):
    with pytest.raises(ValueError):
        fix.checked_diff(BEFORE, after, NODE)


@pytest.mark.parametrize(
    ("body", "replacement"),
    [
        ("result = read_value()\nassert result == 1", "1"),
        ("result: int = read_value()\nassert result == 1", "1"),
        ("raw = read_value()\nresult = normalize(raw)\nassert result == 1", "1"),
        ("result, other = read_value()\nself.assertEqual(result, 1)", "(1, 0)"),
        ("result = read_value()\nassert result == 1", "read_value()\nresult = 1"),
        ("result = read_value()\nassert result == 1", "read_value()\nresult += 1"),
        ("result = read_value()\nassert result == 1", "read_value()\n(result := 1)"),
        ("result = read_value()\nassert result.value == 1", "read_value()\nresult.value = 1"),
        ('result = read_value()\nassert result["v"] == 1', 'read_value()\nresult["v"] = 1'),
        ("result = read_value()\ncheck.assert_called_with(result)", "1"),
        ("result = read_value()\ncheck = self.assertEqual\ncheck(result, 1)", "1"),
        ("enabled = read_value()\nif enabled: assert ok()", "False"),
        ("values = read_value()\nfor item in values: assert item == 1", "[]"),
        (
            'result = read_value()\nassert result["v"] == 1',
            'read_value()\nalias = result\nalias["v"] = 1',
        ),
    ],
)
def test_checked_diff_protects_inputs_to_checks(body, replacement):
    def source(lines):
        return "def test_x(self):\n    " + lines.replace("\n", "\n    ") + "\n"

    with pytest.raises(ValueError, match="check"):
        fix.checked_diff(source(body), source(body.replace("read_value()", replacement)), NODE)


@pytest.mark.parametrize("rebind", ["read_value = lambda: 1", "def read_value(): return 1"])
def test_diff_prevents_shadowing_the_checked_callable(rebind):
    before = "def test_x():\n    delay()\n    assert read_value() == 1\n"
    with pytest.raises(ValueError):
        fix.checked_diff(before, before.replace("delay()", rebind), NODE)


def test_diff_keeps_assignment_order_relative_to_assertions():
    before = "def test_x(result):\n    result = read_value()\n    assert result == 1\n"
    after = "def test_x(result):\n    assert result == 1\n    result = read_value()\n"
    with pytest.raises(ValueError):
        fix.checked_diff(before, after, NODE)


def test_approved_synchronization_change_still_detects_an_adverse_value():
    # Exercise only a hand-written test fixture. Never execute submitted source.
    def test_x(read_value, wait_ready):
        timeout = 3
        wait_ready(timeout)
        result = read_value()
        assert result == 1

    after = dedent(inspect.getsource(test_x))
    before = after.replace("timeout = 3", "timeout = 1").replace(
        "wait_ready(timeout)", "sleep(timeout)"
    )
    assert "+    wait_ready(timeout)" in fix.checked_diff(before, after, NODE)
    test_x(lambda: 1, lambda _: None)
    with pytest.raises(AssertionError):
        test_x(lambda: 0, lambda _: None)


def test_change_is_bound_to_one_observed_source_and_exact_test():
    p, patch = fix.propose(advisory(), BEFORE, initial())
    assert "--- a/test_x.py" in patch and p.patch_sha256 == fix.sha(patch)
    assert p.base == BASE and p.event_ids == tuple(e.event_id for e in initial())
    assert "wait_for_completion" not in p.model_dump_json()
    with pytest.raises(ValueError, match="evidence"):
        fix.propose(advisory(), AFTER, initial())
    with pytest.raises(ValueError, match="suggestion"):
        fix.propose(advisory().model_copy(update={"analysis": None}), BEFORE, initial())
    with pytest.raises(ValueError, match="exact"):
        fix.checked_diff(BEFORE, AFTER, "test_x.py")
    with pytest.raises(ValueError, match="distinct"):
        fix.Plan.model_validate({**plan().model_dump(), "patched": BASE})


def test_paired_verdict_requires_reproduction_same_context_and_full_regression():
    p = plan()
    valid = complete(p)
    assert checked(p, valid).status == "verified"
    assert checked(p, valid[:-1]).status == "insufficient_evidence"
    assert checked(p, [trial(p, "base", 1, False), *valid[1:]]).status == "insufficient_evidence"
    assert checked(p, [*valid[:-1], trial(p, "patched", 5, True)]).status == "rejected"
    for field, value, expected in [
        ("regression_passed", False, "rejected"),
        ("tests", 1, "insufficient_evidence"),
        ("context", "d" * 64, "insufficient_evidence"),
    ]:
        assert (
            checked(p, [*valid[:-1], valid[-1].model_copy(update={field: value})]).status
            == expected
        )
    with pytest.raises(ValueError, match="Duplicate"):
        checked(p, [*valid, valid[0]])
    with pytest.raises(ValueError, match="approved matrix"):
        checked(p, [valid[0].model_copy(update={"plan_id": "a" * 64})])
    with pytest.raises(ValueError, match="Recurrence"):
        checked(p, valid, valid[1])
    with pytest.raises(ValueError, match="disagrees"):
        fix.Receipt(status="verified", comparison=fix.Comparison(plan=p, trials=()))
    row = recurrence(p)
    assert checked(p, valid, row).status == "reopened"


def test_recurrence_requires_verified_pairs_and_independent_comparable_evidence():
    p = plan()
    valid = complete(p)
    later = recurrence(p)
    for incomplete in ([], valid[:1], valid[:-1], [*valid[:-1], trial(p, "patched", 5, True)]):
        with pytest.raises(ValueError, match="verified"):
            checked(p, incomplete, later)
    for change in (
        {"context": valid[3].context},
        {"tests": later.tests + 1},
        {"regression_passed": False},
        {"evidence_ids": valid[1].evidence_ids},
    ):
        with pytest.raises(ValueError, match="Recurrence"):
            checked(p, valid, later.model_copy(update=change))
    with pytest.raises(ValueError, match="Recurrence"):
        checked(p, valid, trial(p, "patched", 1, True, "overlap"))
    # A fresh run ID cannot turn a stale result into a later failure.
    with pytest.raises(ValueError, match="Recurrence"):
        checked(p, valid, trial(p, "patched", 1, True, "old", when=NOW - timedelta(days=1)))


def test_index_rejects_substituted_matrix_and_invalid_receipts_without_writing(tmp_path):
    p = plan()
    valid = complete(p)
    card = rag.Card(
        receipt=checked(p, valid),
        symptom="Delayed processing",
        resolution="Wait explicitly",
        curator="human",
    )
    rag.rebuild(tmp_path, card.scope, [card], [])
    path = rag.index_path(tmp_path, card.scope)
    original = path.read_bytes()
    later = recurrence(p)
    different = [trial(p, "base", 1, run_id="other-base"), *valid[1:]]
    with pytest.raises(ValueError, match="original"):
        rag.rebuild(tmp_path, card.scope, [], [checked(p, different, later)])
    serialized = checked(p, valid, later).model_dump(mode="json")
    serialized["comparison"]["trials"] = serialized["comparison"]["trials"][:1]
    with pytest.raises(ValueError, match="verified"):
        fix.Receipt.model_validate(serialized)
    assert path.read_bytes() == original
    # Matrix order is immaterial. Replaying a valid revocation remains idempotent.
    update = checked(p, list(reversed(valid)), later)
    revoked = rag.rebuild(tmp_path, card.scope, [], [update])
    assert not revoked.cards and revoked.reopened == {p.identity}
    assert rag.rebuild(tmp_path, card.scope, [], [update]) == revoked


def test_timed_recurrence_preserves_legacy_receipts_and_rejects_partial_timing():
    p = plan()
    valid = complete(p)
    later = recurrence(p)
    assert later.started_at == NOW + timedelta(days=1)
    assert later.ended_at > later.started_at
    for times in ({"started_at": None}, {"ended_at": None}, {"ended_at": NOW}):
        with pytest.raises(ValueError, match="interval"):
            fix.Trial.model_validate({**later.model_dump(), **times})
    legacy = [
        fix.Trial.model_validate(t.model_dump(exclude={"started_at", "ended_at"})) for t in valid
    ]
    assert checked(p, legacy).status == "verified"
    with pytest.raises(ValueError, match="Recurrence"):
        checked(p, legacy, later)
    with pytest.raises(ValueError, match="Recurrence"):
        checked(p, [legacy[0], *valid[1:]], later)
    with pytest.raises(ValueError, match="Recurrence"):
        checked(p, valid, later.model_copy(update={"started_at": None, "ended_at": None}))


def test_incomplete_retry_and_unexplained_pytest_status_rejected():
    p = plan()
    valid = rows(p, "base", 1, "rid", True)
    with pytest.raises(ValueError, match="incomplete|complete"):
        fix.summarize(p, "base", 1, "rid", valid[:-1], 1)
    with pytest.raises(ValueError, match="retries"):
        fix.summarize(p, "base", 1, "rid", valid + events(attempt=2), 1)
    with pytest.raises(ValueError, match="pytest exit"):
        fix.summarize(p, "base", 1, "rid", valid, 0)
    with pytest.raises(ValueError, match="provenance"):
        fix.summarize(p, "base", 2, "rid", valid, 1)


def invoke(monkeypatch, entry, *args):
    monkeypatch.setattr(sys, "argv", ["test", *map(str, args)])
    entry()


def test_ci_approval_checkout_and_recorder(tmp_path, monkeypatch):
    p = plan()
    monkeypatch.delenv("CI", raising=False)

    def run(approved=p.identity):
        return fix.run_arm(p, tmp_path, "base", 1, trusted_ci=True, approved=approved)

    with pytest.raises(ValueError, match="trusted CI"):
        run()
    monkeypatch.setenv("CI", "true")
    with pytest.raises(ValueError, match="trusted CI"):
        run("wrong")
    outputs = {"rev-parse": BASE, "status": "dirty", "diff": "test_x.py\0", "show": ""}

    def git(root, *args):
        if args[0] == "show":
            return BEFORE if args[1].startswith(BASE) else AFTER
        return outputs[args[0]]

    monkeypatch.setattr(fix, "_git", git)
    with pytest.raises(ValueError, match="clean"):
        run()
    outputs["status"] = ""
    outputs["diff"] = "other.py\0"
    with pytest.raises(ValueError, match="selected test"):
        run()
    outputs["diff"] = "test_x.py\0"
    with pytest.raises(ValueError, match="reviewed diff"):
        fix.check_checkout(
            tmp_path,
            p.model_copy(
                update={"proposal": p.proposal.model_copy(update={"patch_sha256": "e" * 64})}
            ),
            "base",
        )

    def run_pytest(command, cwd, env, timeout, check):
        assert cwd == tmp_path and timeout == p.timeout_seconds and not check
        assert env["PYTHONHASHSEED"] == "1" and "--flaky-trail" in command
        (arg,) = [a for a in command if a.startswith("--flaky-trail-db=")]
        db = EvidenceStore(Path(arg.split("=", 1)[1]))
        db.ingest(rows(p, "base", 1, env["FLAKY_RUN_ID"], True), workspace=p.proposal.workspace)
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(fix.subprocess, "run", run_pytest)
    plan_file = tmp_path / "plan"
    plan_file.write_text(p.model_dump_json())
    out = tmp_path / "trial"
    invoke(
        monkeypatch,
        fix.main,
        "--output",
        out,
        "run",
        "--trusted-ci",
        "--plan",
        plan_file,
        "--approved-plan",
        p.identity,
        "--root",
        tmp_path,
        "--arm",
        "base",
        "--seed",
        "1",
    )
    actual = fix.load(out, fix.Trial)
    assert actual.outcome == "failed" and actual.tests == 2 and actual.regression_passed


def test_cli_propose_review_verify_curate_search_reopen(tmp_path, monkeypatch, capsys):
    source, advice, stream, patch, proposed, reviewed, result, card, queries = [
        tmp_path / f
        for f in (
            "source",
            "advice",
            "stream",
            "diff",
            "proposed",
            "reviewed",
            "result",
            "card",
            "queries",
        )
    ]
    source.write_text(BEFORE)
    advice.write_text(advisory().model_dump_json())
    write_rows(stream, initial())
    invoke(
        monkeypatch,
        fix.main,
        "--output",
        proposed,
        "propose",
        "--advisory",
        advice,
        "--source",
        source,
        "--events",
        stream,
        "--diff",
        patch,
    )
    p = plan()
    args = [
        "--output",
        reviewed,
        "review",
        "--proposal",
        proposed,
        "--patched",
        NEW,
        "--reviewer",
        p.reviewer,
        "--image",
        p.image,
        "--environment",
        p.environment,
        "--minimum-improvement",
        0.2,
        *(x for i in p.seeds for x in ("--seed", i)),
        "--approve-diff-sha256",
    ]
    with pytest.raises(SystemExit):
        invoke(monkeypatch, fix.main, *args, "wrong")
    invoke(monkeypatch, fix.main, *args, fix.sha(patch.read_text()))
    assert capsys.readouterr().out.strip() == p.identity
    trial_args = []
    for row in complete(p):
        path = tmp_path / row.run_id
        path.write_text(row.model_dump_json())
        trial_args.extend(["--trial", path])
    invoke(monkeypatch, fix.main, "--output", result, "verify", "--plan", reviewed, *trial_args)
    assert capsys.readouterr().out.strip() == "verified"
    invoke(
        monkeypatch,
        rag.main,
        "curate",
        "--receipt",
        result,
        "--symptom",
        "worker timeout",
        "--resolution",
        "wait for completion",
        "--curator",
        "human",
    )
    card.write_text(capsys.readouterr().out)
    scope = ["--root", tmp_path / "index", "--workspace", "local", "--repo", "a/b"]
    invoke(monkeypatch, rag.main, "build", *scope, "--card", card)
    assert json.loads(capsys.readouterr().out)["verified"] == 1
    invoke(monkeypatch, rag.main, "search", *scope, "--query", "timeout worker")
    result = json.loads(capsys.readouterr().out)
    assert result["results"][0]["id"] == p.identity
    invoke(monkeypatch, rag.main, "search", *scope, "--query", "timeout", "--context")
    assert json.loads(capsys.readouterr().out) == {
        "repair:" + p.identity: "worker timeout\nwait for completion"
    }
    heldout = rag.Query(
        split="test",
        scope=rag.Scope(workspace="local", repo="a/b"),
        text="timed out worker",
        relevant=[p.identity],
    )
    write_rows(queries, [heldout])
    invoke(monkeypatch, rag.main, "evaluate", *scope, "--queries", queries, "-k", 1)
    summary = json.loads(capsys.readouterr().out)
    assert summary["word_jaccard"]["recall_at_k"] == summary["char_tfidf"]["mrr_at_k"] == 1
    failure = tmp_path / "later"
    failure.write_text(recurrence(p).model_dump_json())
    reopened = tmp_path / "reopened"
    with pytest.raises(SystemExit) as exc:
        invoke(
            monkeypatch,
            fix.main,
            "--output",
            reopened,
            "verify",
            "--plan",
            reviewed,
            *trial_args,
            "--recurrence",
            failure,
        )
    assert exc.value.code == 1 and capsys.readouterr().out.strip() == "reopened"
    invoke(monkeypatch, rag.main, "build", *scope, "--reopened", reopened)
    assert json.loads(capsys.readouterr().out)["verified"] == 0
    invoke(monkeypatch, rag.main, "build", *scope, "--card", card)
    assert json.loads(capsys.readouterr().out)["verified"] == 0


def test_retrieval_refuses_foreign_unverified_and_leaking_queries(tmp_path):
    p = plan()
    card = rag.Card(
        receipt=checked(p, complete(p)),
        symptom="Delayed processing",
        resolution="Wait explicitly",
        curator="human",
    )
    with pytest.raises(ValueError, match="verified"):
        rag.Card(
            receipt=checked(p, []),
            symptom=card.symptom,
            resolution=card.resolution,
            curator="human",
        )
    collection = rag.rebuild(tmp_path, card.scope, [card], [])
    for field in ("workspace", "repo"):
        other = card.scope.model_copy(update={field: "foreign"})
        assert rag.read_index(tmp_path, other).cards == ()
        with pytest.raises(ValueError, match="mix"):
            rag.rebuild(tmp_path, other, [card], [])
        rag.index_path(tmp_path, other).write_text(collection.model_dump_json())
        with pytest.raises(ValueError, match="scope"):
            rag.read_index(tmp_path, other)
    with pytest.raises(ValueError, match="Duplicate"):
        rag.rebuild(tmp_path, card.scope, [card, card], [])
    with pytest.raises(ValueError, match="held-out"):
        rag.evaluate(
            collection,
            [
                rag.Query(
                    split="test", scope=card.scope, text=card.symptom, relevant=[card.identity]
                )
            ],
            1,
        )
    with pytest.raises(ValueError, match="words"):
        rag.rank(collection, "!!")
    with pytest.raises(ValueError, match="unchanged"):
        rag.rebuild(tmp_path, card.scope, [], [])
    assert rag.read_index(tmp_path, card.scope) == collection


def test_collection_order_change_invalidates_pair():
    p = plan()
    trials = complete(p)
    rows0 = rows(p, "patched", 5, "new-order", False)
    shifted = [
        e.model_copy(
            update={
                "provenance": e.provenance.model_copy(
                    update={
                        "components": {
                            **e.provenance.components,
                            "collection": digest(["second", "first"]),
                        }
                    }
                )
            }
        )
        for e in rows0
    ]
    changed = fix.summarize(p, "patched", 5, "new-order", shifted, 0)
    assert checked(p, [*trials[:-1], changed]).status == "insufficient_evidence"
