"""Run one required pytest compatibility job in an isolated virtual environment."""

from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS = {
    path.stem.removeprefix("pytest-"): path
    for path in sorted((ROOT / "scripts/runtime").glob("pytest-*.txt"))
}
TESTS = (
    "tests/integration/test_execution_evidence.py",
    "tests/integration/test_audit_provenance.py",
    "tests/integration/test_product_runtime.py",
)


def require_complete_report(path: Path) -> None:
    cases = ET.parse(path).findall(".//testcase")
    if not cases or any(case.find("skipped") is not None for case in cases):
        raise SystemExit("Runtime matrix requires a nonempty suite with no skips")


def run_job(python: str, pytest: str, freeze: Path, work: Path) -> None:
    env = os.environ.copy()
    for name in ("VIRTUAL_ENV", "PYTHONPATH", "PYTEST_DISABLE_PLUGIN_AUTOLOAD", "PYTEST_ADDOPTS"):
        env.pop(name, None)
    env["REQUIRE_RUNTIME_PLUGINS"] = "1"

    def run(*command: str | Path, output: Path | None = None) -> None:
        if output:
            with output.open("wb") as stream:
                subprocess.run(command, cwd=ROOT, env=env, stdout=stream, check=True)
        else:
            subprocess.run(command, cwd=ROOT, env=env, check=True)

    venv = work / "venv"
    exe = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    api = work / "api.txt"
    report = work / "report.xml"
    run("uv", "venv", "--python", python, venv)
    run("uv", "export", "--frozen", "--no-dev", "--extra", "api", "--no-emit-project", output=api)
    run(
        "uv",
        "pip",
        "sync",
        "--python",
        exe,
        "--require-hashes",
        api,
        ROOT / "scripts/runtime_requirements.txt",
        PINS[pytest],
    )
    run("uv", "pip", "install", "--python", exe, "--no-deps", "-e", ".")
    run("uv", "pip", "check", "--python", exe)
    run("uv", "pip", "freeze", "--python", exe, output=freeze)
    if f"pytest=={pytest}" not in freeze.read_text(encoding="utf-8").splitlines():
        raise SystemExit("Installed pytest does not match the requested matrix version")
    run(exe, "--version")
    run(
        exe,
        "-m",
        "pytest",
        "-q",
        "--junitxml",
        report,
        "--basetemp",
        work / "tmp",
        "-o",
        f"cache_dir={work / 'cache'}",
        *TESTS,
    )
    require_complete_report(report)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", required=True, choices=("3.12", "3.13"))
    parser.add_argument("--pytest", required=True, choices=PINS)
    parser.add_argument("--freeze", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="fd-runtime-") as tmp:
        run_job(args.python, args.pytest, args.freeze, Path(tmp))


if __name__ == "__main__":
    main()
