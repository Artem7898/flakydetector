"""Run real gates against an extracted final ZIP; emit evidence beside (not inside) it.

No source checkout imports are used. Requires uv, Node/npm and optionally Docker.
A nonzero/blocked command fails the verification; it never becomes an invented pass.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from check_release import MANIFEST, read_release
from provenance import SOURCE, digest, packages


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--python", default="3.12")
    parser.add_argument("--without-docker", action="store_true")
    parser.add_argument("--retain-deliverables", action="store_true")
    args = parser.parse_args()
    if args.without_docker and args.retain_deliverables:
        parser.error("Delivery requires all checks, including the container")
    verified: dict[str, str] = {}
    archive = args.archive.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    files = read_release(archive)
    report: dict[str, object] = {
        "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "manifest_sha256": hashlib.sha256(files[MANIFEST]).hexdigest(),
        "checks": [],
    }
    checks: list[dict[str, object]] = []
    report["checks"] = checks
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PYTHONPATH", "VIRTUAL_ENV", "PYTEST_ADDOPTS"}
    }
    env["REQUIRE_RENDER_TESTS"] = "1"
    failed = False
    with tempfile.TemporaryDirectory(prefix="flaky-final-artifact-") as folder:
        root = Path(folder)
        for name, content in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        commands = [
            (
                "locked-install",
                [
                    "uv",
                    "sync",
                    "--locked",
                    "--python",
                    args.python,
                    "--extra",
                    "api",
                    "--extra",
                    "dev",
                    "--extra",
                    "ml",
                    "--extra",
                    "github",
                    "--extra",
                    "docs",
                ],
                root,
            ),
            ("ruff", ["uv", "run", "--frozen", "ruff", "check", "."], root),
            ("format", ["uv", "run", "--frozen", "ruff", "format", "--check", "."], root),
            ("pyright", ["uv", "run", "--frozen", "pyright", "--pythonversion", args.python], root),
            ("hooks-config", ["uv", "run", "--frozen", "pre-commit", "validate-config"], root),
            ("hooks-manifest", ["uv", "run", "--frozen", "pre-commit", "validate-manifest"], root),
            (
                "pytest",
                [
                    "uv",
                    "run",
                    "--frozen",
                    "python",
                    "-m",
                    "pytest",
                    "-q",
                    "--cov=flakydetector",
                    "--cov-report=term",
                    "--cov-report=json:" + str(output / "coverage.json"),
                ],
                root,
            ),
            (
                "coverage",
                [sys.executable, "scripts/check_coverage.py", str(output / "coverage.json")],
                root,
            ),
            (
                "documentation",
                [
                    "uv",
                    "run",
                    "--frozen",
                    "python",
                    "-m",
                    "sphinx",
                    "-n",
                    "-W",
                    "--keep-going",
                    "-b",
                    "html",
                    "docs",
                    "docs/_build/html",
                ],
                root,
            ),
            (
                "documentation-ru",
                [
                    "uv",
                    "run",
                    "--frozen",
                    "python",
                    "-m",
                    "sphinx",
                    "-n",
                    "-W",
                    "--keep-going",
                    "-b",
                    "html",
                    "docs/ru",
                    "docs/_build/html/ru",
                ],
                root,
            ),
            (
                "documentation-links",
                [
                    "uv",
                    "run",
                    "--frozen",
                    "python",
                    "scripts/check_docs_links.py",
                    "docs/_build/html",
                ],
                root,
            ),
            (
                "sarif-schema",
                ["uv", "run", "--frozen", "python", "scripts/validate_sarif.py"],
                root,
            ),
            ("build", ["uv", "build"], root),
            (
                "installed-wheel",
                ["uv", "run", "--frozen", "python", "scripts/installed_wheel_smoke.py"],
                root,
            ),
            ("frontend-install", ["npm", "ci", "--ignore-scripts"], root / "dashboard_frontend"),
            ("frontend-tests", ["npm", "test"], root / "dashboard_frontend"),
            ("frontend-build", ["npm", "run", "build"], root / "dashboard_frontend"),
        ]
        if not args.without_docker:
            commands.append(
                (
                    "container",
                    [
                        sys.executable,
                        str(root / "scripts/container_smoke.py"),
                        str(archive),
                        "--report",
                        str(output / "container.json"),
                    ],
                    root,
                ),
            )
        else:
            checks.append({"name": "container", "status": "not_run", "reason": "--without-docker"})
        for name, command, cwd in commands:
            print(f"\n=== {name}: {' '.join(command)} ===", flush=True)
            if shutil.which(command[0]) is None:
                checks.append(
                    {"name": name, "status": "blocked", "reason": f"{command[0]} unavailable"},
                )
                print(f"BLOCKED: {command[0]} unavailable", flush=True)
                failed = True
                continue
            try:
                process = subprocess.run(
                    command, cwd=cwd, env=env, text=True, capture_output=True, timeout=1200
                )
                (output / f"{name}.txt").write_text(process.stdout + process.stderr)
                print(process.stdout + process.stderr, end="", flush=True)
                print(f"\n=== {name}: exit {process.returncode} ===", flush=True)
                checks.append(
                    {
                        "name": name,
                        "status": "passed" if process.returncode == 0 else "failed",
                        "returncode": process.returncode,
                    },
                )
                failed |= process.returncode != 0
                if name == "build" and process.returncode == 0 and args.retain_deliverables:
                    # Freeze identities before the independent installed-wheel gate.
                    files_to_ship = packages(archive, root / "dist")
                    verified = {label: digest(path) for label, path in files_to_ship.items()}
            except subprocess.TimeoutExpired:
                checks.append({"name": name, "status": "failed", "reason": "timeout"})
                print(f"FAILED: {name} exceeded its timeout", flush=True)
                failed = True
        changed = [
            name
            for name, content in files.items()
            if not (root / name).is_file() or (root / name).read_bytes() != content
        ]
        checks.append(
            {
                "name": "source-integrity",
                "status": "failed" if changed else "passed",
                "changed": changed,
            },
        )
        failed |= bool(changed)
        if not failed and args.retain_deliverables:
            destination = output / "deliverables"
            destination.mkdir()
            for label, path in packages(archive, root / "dist").items():
                shutil.copyfile(path, destination / label)
                if digest(destination / label) != verified[label]:
                    raise ValueError("Deliverable changed during verification")
            if verified[SOURCE] != report["archive_sha256"]:
                raise ValueError("Source archive changed before build")
            report["verified_sha256"] = verified
    report["status"] = "failed" if failed else "partial" if args.without_docker else "passed"
    (output / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2), flush=True)
    if failed:
        failed_checks = ", ".join(
            str(check["name"]) for check in checks if check["status"] in {"blocked", "failed"}
        )
        print(
            f"Verification failed: {failed_checks}. See verification.json and check logs.",
            file=sys.stderr,
        )
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
