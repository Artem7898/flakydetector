"""Exercise release identity, refusal cases, and the contract with GitHub's verifier."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/flaky_detection.yml"
SHA = "c" * 40


@pytest.fixture
def provenance(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import provenance

    return provenance


@pytest.fixture(scope="module")
def archive(tmp_path_factory):
    path = tmp_path_factory.mktemp("source") / "flakydetector-source.zip"
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/build_release.py"), "--output", str(path)],
        cwd=ROOT,
        check=True,
    )
    return path


@pytest.fixture
def shipment(provenance, archive, tmp_path):
    shipment = tmp_path / "deliverables"
    shipment.mkdir()
    (shipment / archive.name).write_bytes(archive.read_bytes())
    version = json.loads(provenance.read_release(archive)[provenance.SOURCE_MANIFEST])["version"]
    (shipment / f"flakydetector-{version}.tar.gz").write_bytes(b"tested sdist")
    (shipment / f"flakydetector-{version}-py3-none-any.whl").write_bytes(b"tested wheel")
    checksums = {p.name: provenance.digest(p) for p in shipment.iterdir()}
    for name in provenance.INVENTORIES:
        (shipment / name).write_text(
            json.dumps({"bomFormat": "CycloneDX", "metadata": {"name": name}})
        )
    (tmp_path / "verification.json").write_text(
        json.dumps({"status": "passed", "verified_sha256": checksums})
    )
    return shipment


def test_only_trusted_main_can_attest_after_all_gates():
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    signing = jobs["attest"]
    assert set(signing["needs"]) == {"package", "verify-final-zip", "runtime-matrix"}
    assert "github.event_name == 'workflow_dispatch' && inputs.attest" in signing["if"]
    assert "github.repository == 'Artem7898/flakydetector'" in signing["if"]
    assert "github.ref == 'refs/heads/main'" in signing["if"]
    assert signing["permissions"] == {
        "contents": "read",
        "id-token": "write",
        "attestations": "write",
    }
    assert all(
        not job.get("permissions", {}).get("id-token")
        for name, job in jobs.items()
        if name != "attest"
    )
    assert jobs["verify-attestation"]["needs"] == "attest"
    assert "verify-attestation" in jobs["ci-gate"]["needs"]
    assert "--retain-deliverables" in str(jobs["verify-final-zip"])
    assert "scripts/provenance.py verify downloaded" in str(jobs["verify-attestation"])
    assert any(
        step.get("uses", "").startswith("actions/attest-build-provenance@")
        for step in signing["steps"]
    )
    assert all("checkout" not in step.get("uses", "") for step in signing["steps"])


def test_verifier_checks_all_six_subjects_and_exact_cert_identity(
    provenance, shipment, monkeypatch
):
    provenance.prepare(shipment, SHA, 42, 3)
    (shipment / provenance.BUNDLE).write_text("test fixture, not an attestation")
    commands = []

    def verify(cmd, *, check, timeout):
        assert check and timeout > 0
        commands.append(cmd)

    monkeypatch.setattr(provenance.subprocess, "run", verify)
    provenance.verify(shipment, SHA, 42, 3)
    assert len(commands) == 6
    assert {Path(cmd[3]).name for cmd in commands} == {p.name for p in shipment.iterdir()} - {
        provenance.BUNDLE
    }
    for cmd in commands:
        assert cmd[:3] == ["gh", "attestation", "verify"]
        assert cmd[cmd.index("--source-digest") + 1] == SHA
        assert cmd[cmd.index("--repo") + 1] == "Artem7898/flakydetector"
        assert cmd[cmd.index("--bundle") + 1] == str(shipment / provenance.BUNDLE)
        assert (
            cmd[cmd.index("--cert-oidc-issuer") + 1]
            == "https://token.actions.githubusercontent.com"
        )
        assert (
            cmd[cmd.index("--cert-identity") + 1]
            == "https://github.com/Artem7898/flakydetector/.github/workflows/flaky_detection.yml@refs/heads/main"
        )
        assert "--deny-self-hosted-runners" in cmd


@pytest.mark.parametrize(
    "change",
    [
        "source",
        "wheel",
        "sdist",
        "sbom",
        "sha",
        "attempt",
        "workflow",
        "unsigned",
        "extra",
        "missing",
    ],
)
def test_untrusted_delivery_refused_before_use(provenance, shipment, change, monkeypatch):
    provenance.prepare(shipment, SHA, 42, 3)
    (shipment / provenance.BUNDLE).write_text("test fixture")
    monkeypatch.setattr(
        provenance.subprocess, "run", lambda *a, **k: pytest.fail("must first check local digests")
    )
    if change in {"source", "wheel", "sdist", "sbom"}:
        pattern = {"source": "*.zip", "wheel": "*.whl", "sdist": "*.tar.gz", "sbom": "*.cdx.json"}[
            change
        ]
        with next(shipment.glob(pattern)).open("ab") as stream:
            stream.write(b" ")
    if change == "workflow":
        path = shipment / provenance.MANIFEST
        path.write_text(path.read_text().replace("flaky_detection.yml", "other.yml"))
    if change == "unsigned":
        (shipment / provenance.BUNDLE).unlink()
    if change == "extra":
        (shipment / "unexpected.zip").write_bytes(b"not in inventory")
    if change == "missing":
        (shipment / "api.cdx.json").unlink()
    with pytest.raises(ValueError):
        provenance.verify(
            shipment, "d" * 40 if change == "sha" else SHA, 42, 2 if change == "attempt" else 3
        )


def test_failed_identity_verification_is_fatal(provenance, shipment, monkeypatch):
    provenance.prepare(shipment, SHA, 42, 3)
    (shipment / provenance.BUNDLE).write_text("invalid signature")

    def refuse(cmd, **kwargs):
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(provenance.subprocess, "run", refuse)
    with pytest.raises(subprocess.CalledProcessError):
        provenance.verify(shipment, SHA, 42, 3)


def test_never_prepare_unverified_or_mutated_files(provenance, shipment):
    next(shipment.glob("*.whl")).write_bytes(b"replacement")
    with pytest.raises(ValueError, match="completed verification"):
        provenance.prepare(shipment, SHA, 42, 3)
    assert not (shipment / provenance.MANIFEST).exists()
    status = shipment.parent / "verification.json"
    status.write_text('{"status":"partial"}')
    with pytest.raises(ValueError, match="completed verification"):
        provenance.prepare(shipment, SHA, 42, 3)
    assert not (shipment / provenance.MANIFEST).exists()


def test_wrong_package_pair_and_partial_container_verification_cannot_ship(
    provenance, shipment, archive
):
    for pattern, name in [
        ("*.whl", "flakydetector-999.0-py3-none-any.whl"),
        ("*.tar.gz", "flakydetector-999.0.tar.gz"),
    ]:
        next(shipment.glob(pattern)).rename(shipment / name)
    with pytest.raises(ValueError, match="versions differ"):
        provenance.prepare(shipment, SHA, 42, 3)
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/verify_release.py"),
            str(archive),
            "--output",
            str(shipment.parent / "partial"),
            "--without-docker",
            "--retain-deliverables",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2 and "Delivery requires all checks" in result.stderr
