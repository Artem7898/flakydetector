"""Inventory verified deliverables or verify their GitHub attestations after download."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

from check_release import MANIFEST as SOURCE_MANIFEST
from check_release import read_release

REPOSITORY = "Artem7898/flakydetector"
WORKFLOW = ".github/workflows/flaky_detection.yml"
REF = "refs/heads/main"
SOURCE = "flakydetector-source.zip"
INVENTORIES = ("api.cdx.json", "dashboard.cdx.json")
MANIFEST = "delivery.json"
BUNDLE = "attestation.jsonl"


def digest(path: Path) -> str:
    if path.is_symlink() or not path.is_file() or not path.stat().st_size:
        raise ValueError(f"Missing or invalid file: {path.name}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def packages(archive: Path, dist: Path) -> dict[str, Path]:
    """Only ship the source ZIP and the exact pair emitted by uv build."""
    (wheel,) = dist.glob("flakydetector-*-py3-none-any.whl")
    (sdist,) = dist.glob("flakydetector-*.tar.gz")
    if not re.fullmatch(r"flakydetector-[\w.+]+\.tar\.gz", sdist.name) or (
        wheel.name != sdist.name.removesuffix(".tar.gz") + "-py3-none-any.whl"
    ):
        raise ValueError("Unmatched wheel and sdist")
    return {SOURCE: archive, wheel.name: wheel, sdist.name: sdist}


def inventory(
    directory: Path, sha: str, run_id: int, attempt: int, *, verify: bool
) -> dict[str, object]:
    if not re.fullmatch("[0-9a-f]{40}", sha) or min(run_id, attempt) < 1:
        raise ValueError("Expected the full commit SHA and positive build number and attempt")
    artifacts = packages(directory / SOURCE, directory)
    files = set(artifacts) | set(INVENTORIES)
    if verify:
        files.update({MANIFEST, BUNDLE})
    if files != {path.name for path in directory.iterdir()}:
        raise ValueError("Unexpected or missing deliverable, inventory or attestation")
    digests = {name: digest(path) for name, path in artifacts.items()}
    contents = read_release(artifacts[SOURCE])
    version = json.loads(contents[SOURCE_MANIFEST])["version"]
    if f"flakydetector-{version}.tar.gz" not in artifacts:
        raise ValueError("Built package versions differ from the source release")
    sboms = {name: digest(directory / name) for name in INVENTORIES}
    for name in sboms:
        if json.loads((directory / name).read_bytes()).get("bomFormat") != "CycloneDX":
            raise ValueError("Invalid CycloneDX inventory")
    return {
        "schema_version": 1,
        "repository": REPOSITORY,
        "workflow": WORKFLOW,
        "ref": REF,
        "commit": sha,
        "build": f"https://github.com/{REPOSITORY}/actions/runs/{run_id}/attempts/{attempt}",
        "sha256": digests,
        "sbom_sha256": sboms,
    }


def prepare(directory: Path, sha: str, run_id: int, attempt: int) -> None:
    data = inventory(directory, sha, run_id, attempt, verify=False)
    report = json.loads((directory.parent / "verification.json").read_bytes())
    if report["status"] != "passed" or report["verified_sha256"] != data["sha256"]:
        raise ValueError("Files do not match the completed verification")
    (directory / MANIFEST).write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")


def verify(directory: Path, sha: str, run_id: int, attempt: int) -> None:
    # Do not take the repository, workflow, commit or attempt from downloaded data.
    bundle = directory / BUNDLE
    digest(bundle)
    manifest = directory / MANIFEST
    digest(manifest)
    data = inventory(directory, sha, run_id, attempt, verify=True)
    if json.loads(manifest.read_bytes()) != data:
        raise ValueError("Unexpected build identity or digest")
    for path in sorted(directory.iterdir()):
        if path == bundle:
            continue
        subprocess.run(
            [
                "gh",
                "attestation",
                "verify",
                str(path),
                "--bundle",
                str(bundle),
                "--repo",
                REPOSITORY,
                "--cert-identity",
                f"https://github.com/{REPOSITORY}/{WORKFLOW}@{REF}",
                "--cert-oidc-issuer",
                "https://token.actions.githubusercontent.com",
                "--source-digest",
                sha,
                "--source-ref",
                REF,
                "--predicate-type",
                "https://slsa.dev/provenance/v1",
                "--deny-self-hosted-runners",
            ],
            check=True,
            timeout=120,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["prepare", "verify"])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--attempt", type=int, required=True)
    args = parser.parse_args()
    operation = prepare if args.operation == "prepare" else verify
    operation(args.directory, args.sha, args.run_id, args.attempt)


if __name__ == "__main__":
    main()
