"""Use a temporary repository so the same tests run inside an extracted source ZIP."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/review_dependencies.py"


def run_review(root, base):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--base", base],
        cwd=root,
        text=True,
        capture_output=True,
        timeout=30,
    )


@pytest.mark.parametrize("base", ["main", "a" * 39, "a" * 41, "g" * 40, "a" * 40 + ":foo"])
def test_requires_full_commit_sha(tmp_path, base):
    result = run_review(tmp_path, base)
    assert result.returncode == 2 and not result.stdout
    assert "40-character" in result.stderr


def test_missing_commit_is_not_reported_as_an_empty_diff(tmp_path):
    result = run_review(tmp_path, "a" * 40)
    assert result.returncode == 2 and not result.stdout
    assert "Dependency comparison failed" in result.stderr


def test_compares_local_locks_including_duplicate_versions_and_license_changes(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True, timeout=20).strip()

    def locks(version, packages, npm):
        uv = [f'[[package]]\nname="app"\nversion="{version}"\nsource={{editable="."}}\n']
        uv.extend(f'[[package]]\nname="{name}"\nversion="{v}"\n' for name, v in packages)
        (tmp_path / "uv.lock").write_text("".join(uv))
        (tmp_path / "dashboard_frontend/package-lock.json").write_text(
            json.dumps({"packages": {"": {"version": version}, **npm}})
        )

    git("init", "-q")
    (tmp_path / "dashboard_frontend").mkdir()
    locks(
        "1",
        [("x", "1"), ("x", "2"), ("gone", "1")],
        {
            "node_modules/@scope/pkg": {"version": "3", "license": "MIT"},
            "node_modules/drop": {"version": "1"},
            "node_modules/foo/node_modules/@scope/pkg": {"version": "1", "license": "ISC"},
        },
    )
    git("add", ".")
    git("-c", "user.name=Test", "-c", "user.email=tests@example.invalid", "commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    control = run_review(tmp_path, base)
    assert control.returncode == 0
    empty = {"added": {}, "changed": {}, "removed": {}}
    assert json.loads(control.stdout) == {"base": base, "python": empty, "npm": empty}
    locks(
        "2",
        [("x", "2"), ("x", "3"), ("added", "7")],
        {
            "node_modules/@scope/pkg": {"version": "3", "license": "Apache-2.0"},
            "node_modules/added": {"version": "1"},
            "node_modules/foo/node_modules/@scope/pkg": {"version": "1", "license": "ISC"},
        },
    )
    result = run_review(tmp_path, base.upper())
    assert result.returncode == 0, result.stderr
    diff = json.loads(result.stdout)
    assert set(diff["python"]["changed"]) == {"x"}
    assert [p["version"] for p in diff["python"]["changed"]["x"]["before"]] == ["1", "2"]
    assert [p["version"] for p in diff["python"]["changed"]["x"]["after"]] == ["2", "3"]
    assert diff["python"]["removed"] == {"gone": [{"version": "1", "license": "unknown"}]}
    assert diff["python"]["added"] == {"added": [{"version": "7", "license": "unknown"}]}
    assert diff["npm"]["added"] == {"added": [{"version": "1", "license": "unknown"}]}
    assert set(diff["npm"]["removed"]) == {"drop"}
    assert set(diff["npm"]["changed"]) == {"@scope/pkg"}
    assert diff["npm"]["changed"]["@scope/pkg"]["before"][-1]["license"] == "MIT"
    assert diff["npm"]["changed"]["@scope/pkg"]["after"][-1]["license"] == "Apache-2.0"
    assert result.stdout == run_review(tmp_path, base).stdout
    (tmp_path / "uv.lock").write_text("bad lock")
    broken = run_review(tmp_path, base)
    assert broken.returncode == 2 and not broken.stdout
