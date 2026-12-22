"""Use the CI inventory and real ledger. No test is skipped or marked successful."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from flakydetector.ci_integration.registry import Job, Registry
from flakydetector.governance.automatic import AutoPolicy, read_policy, recommend, revoke, waivable
from flakydetector.governance.quarantine import QuarantineStore
from flakydetector.runtime.aggregate import refresh
from flakydetector.runtime.monitors import attempts_from_events
from flakydetector.runtime.store import EvidenceStore
from tests.integration.test_evidence_commands import command
from tests.unit.test_product_core import HASH, context, events

SCOPE = {"workspace": "local", "repo": "a/b"}
POLICY = AutoPolicy(
    **SCOPE,
    workflow="234",
    owner="QA",
    nodeid="test_x.py::test_x",
    source_hash=HASH,
    issue="QA-1",
    minimum_lower_bound=0.05,
    enabled=True,
    reviewed_by="product-owner",
    review_ref="checks-123",
)
NOW = datetime.now(UTC)


def history(
    tmp_path, failures=(1, 4, 7, 10, 13), *, kind="assertion", runs=20, paired=False, attempt=1
):
    store = EvidenceStore(tmp_path / "db")
    reg = Registry(store, **SCOPE)
    for i in range(1, 21):
        job = Job(
            **SCOPE,
            workflow=POLICY.workflow,
            branch="main",
            event="push",
            workflow_run_id=(i - 1) % runs + 1,
            run_attempt=attempt,
            job_id=i,
            job_name="ci",
            matrix="3.13",
            shard=str(i),
            revision=context().revision,
        )
        reg.expect(job)
        observed = events(
            "failed" if i in failures else "passed",
            run=job.run_id,
            kind=kind,
            when=NOW - timedelta(minutes=22 - i),
        )
        if paired:
            observed += events(
                "failed" if i in failures else "passed",
                run=job.run_id,
                node="second",
                invocation="i2",
                kind=kind,
                when=NOW - timedelta(minutes=22 - i),
            )
        reg.reserve(job, str(i), len(observed), str(i))
        store.ingest(observed, workspace="local")
        reg.seal(job, i, "complete")
    refresh(store, **SCOPE)
    return store


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"attempt": 2}, "no_ci_observations"),
        ({"runs": 10}, "insufficient_runs"),
        ({"failures": range(1, 21)}, "insufficient_mixed_outcomes"),
        ({"failures": [8]}, "insufficient_mixed_outcomes"),
        ({"failures": [1, 3, 8, 19, 20]}, "consecutive_failures"),
        ({"kind": "exception"}, "ineligible_outcome"),
    ],
)
def test_refuse_unsafe_decisions(tmp_path, kwargs, reason):
    store = history(tmp_path, **kwargs)
    assert recommend(store, POLICY, activate=True).reason == reason
    assert not QuarantineStore(store).list("local", "a/b")


def test_missing_stale_changed_or_unconfirmed_evidence(tmp_path):
    s = EvidenceStore(tmp_path / "db")
    assert recommend(s, POLICY).reason == "projection_unavailable"
    s = history(tmp_path)
    assert (
        recommend(s, POLICY.model_copy(update={"source_hash": "d" * 64})).reason
        == "incompatible_context"
    )
    assert (
        recommend(s, POLICY.model_copy(update={"minimum_lower_bound": 0.5})).reason
        == "below_threshold"
    )
    assert recommend(s, POLICY, now=NOW + timedelta(days=18)).reason == "no_ci_observations"
    assert recommend(s, POLICY, now=NOW - timedelta(days=1)).reason == "incompatible_context"
    s.ingest(events(run="unrelated"), workspace="local")
    assert recommend(s, POLICY).reason == "projection_behind"
    refresh(s, **SCOPE)
    assert (
        recommend(s, POLICY.model_copy(update={"branch": "elsewhere"})).reason
        == "no_ci_observations"
    )
    assert (
        recommend(s, POLICY.model_copy(update={"event": "workflow_dispatch"})).reason
        == "no_ci_observations"
    )
    reg = Registry(s, **SCOPE)
    token = reg.begin("x")
    assert recommend(s, POLICY).reason == "incomplete_ci"
    reg.finish("x", token)
    assert recommend(s, POLICY).recommended
    s.prune(workspace="local", older_than=NOW - timedelta(minutes=19))
    refresh(s, **SCOPE)
    assert recommend(s, POLICY, activate=True).reason == "incomplete_ci"


def test_confirm_once_recheck_waiver_scope_and_expiry(tmp_path):
    s = history(tmp_path)
    attempts = attempts_from_events(events("failed") + events(attempt=2))
    assert not waivable(s, POLICY, attempts, NOW)
    decision = recommend(s, POLICY)
    assert decision.recommended and decision.failures == 5 and decision.observations == 20
    assert len(decision.evidence_ids) == 60 and not decision.activated
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: recommend(s, POLICY, activate=True, now=NOW), range(2)))
    assert sorted(d.reason for d in results) == ["already_recorded", "eligible"]
    assert not QuarantineStore(s).list("local", "a/b")
    assert waivable(s, POLICY, attempts, NOW) == set(attempts[0].event_ids)
    for changes in ({"enabled": False}, {"minimum_lower_bound": 0.01}, {"owner": "changed"}):
        assert not waivable(s, POLICY.model_copy(update=changes), attempts, NOW)
    assert not waivable(s, POLICY, attempts, NOW + timedelta(hours=6))
    assert not waivable(s, POLICY, attempts[:1], NOW)
    for update in (
        {"worker": "different"},
        {"failure_kind": "exception"},
        {"provenance": context(dirty=True)},
        {"attempt": 3},
    ):
        assert not waivable(s, POLICY, (attempts[0].model_copy(update=update), attempts[1]), NOW)
    with pytest.raises(ValueError):
        revoke(s, "local", "a/b", POLICY.incident_id, "", "why")
    revoke(s, "local", "a/b", POLICY.incident_id, "qa", "regression")
    assert not waivable(s, POLICY, attempts, NOW)
    assert recommend(s, POLICY, activate=True).reason == "already_recorded"
    with pytest.raises(ValueError):
        revoke(s, "local", "a/b", POLICY.incident_id, "qa", "again")


@pytest.mark.parametrize(
    "changes",
    [
        {"reviewed_by": ""},
        {"minimum_runs": 60},
        {"ttl_hours": 25},
        {"nodeid": "*"},
        {"review_ref": "  "},
    ],
)
def test_invalid_policy(changes):
    with pytest.raises(ValueError):
        AutoPolicy.model_validate({**POLICY.model_dump(), **changes})


def test_cli_preview_incident_activation_and_trusted_run(tmp_path, capsys, monkeypatch):
    store = history(tmp_path)
    config = tmp_path / "policy.json"
    incident = tmp_path / "out.json"
    config.write_text(" " * 32001)
    with pytest.raises(ValueError):
        read_policy(config, "local", "a/b")
    config.write_text(POLICY.model_copy(update={"enabled": False}).model_dump_json())
    with pytest.raises(ValueError):
        read_policy(config, "local", "c/d")
    opts = ["--policy", str(config)]
    assert command(store.path, "recommend", *opts, "--incident", str(incident)) == 0
    assert json.loads(incident.read_text())["state"] == "recommended"
    assert POLICY.nodeid not in incident.read_text()
    assert command(store.path, "activate-auto", *opts) == 2
    config.write_text(POLICY.model_dump_json())
    assert command(store.path, "activate-auto", *opts) == 0

    def record(cmd, env, check):
        run = env["FLAKY_RUN_ID"]
        store.ingest(events("rerun", run=run) + events(run=run, attempt=2), workspace="local")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("flakydetector.runtime.cli.subprocess.run", record)
    run = ["run", "--env-id", "x", "--image", "y", "--seed-id", "z"]
    approved = [*run, "--auto-policy", str(config)]
    assert command(store.path, *approved) == 0
    assert "Applied recovered-assertion waiver" in capsys.readouterr().err
    assert command(store.path, *run) == 1
    assert (
        command(
            store.path,
            "revoke-auto",
            "--incident-id",
            POLICY.incident_id,
            "--actor",
            "qa",
            "--reason",
            "disable",
        )
        == 0
    )
    assert command(store.path, *approved) == 1


def test_limit_and_automatic_audit_are_separate_from_manual_quarantine(tmp_path, capsys):
    s = history(tmp_path, paired=True)
    second = POLICY.model_copy(update={"nodeid": "second"})
    args = ["audit-auto", "--incident-id", POLICY.incident_id]
    assert command(s.path, *args) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert recommend(s, POLICY, activate=True).activated
    assert recommend(s, second, activate=True).reason == "active_limit"
    revoke(s, "local", "a/b", POLICY.incident_id, "qa", "investigate")
    assert recommend(s, second, activate=True).activated
    assert command(s.path, *args) == 0
    history_log = json.loads(capsys.readouterr().out)
    assert [e["action"] for e in history_log] == ["activate", "revoke"]
    assert history_log[0]["details"]["review"] == "checks-123"
    assert history_log[1]["details"]["reason"] == "investigate"
    assert not QuarantineStore(s).list("local", "a/b")
