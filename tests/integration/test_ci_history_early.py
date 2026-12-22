"""Advisory repeats run against disposable Git fixtures only."""

import json
import subprocess
from pathlib import Path

import pytest

from flakydetector.ci_integration import early


def test_real_pytest_on_a_changed_test_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    base, head = tmp_path / "base", tmp_path / "head"
    base.mkdir()
    (base / "pytest.ini").write_text("[pytest]\nmarkers = configured: project setting\n")
    (base / "test_cases.py").write_text("def test_removed(): pass\n")
    (base / "test_unchanged.py").write_text("def test_same(): pass\n")
    subprocess.run(["git", "init", "-q"], cwd=base, check=True)
    subprocess.run(["git", "add", "."], cwd=base, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Tester",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "example",
        ],
        cwd=base,
        check=True,
    )
    subprocess.run(["git", "clone", "-q", str(base), str(head)], check=True)
    (head / "test_cases.py").write_text(
        "import pytest\n@pytest.mark.parametrize('x', [1, 2])\ndef test_x(x, pytestconfig):\n"
        "    assert any(m.startswith('configured:') for m in pytestconfig.getini('markers'))\n"
        "    assert x == 1\n"
    )
    monkeypatch.chdir(head)
    monkeypatch.delenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", raising=False)
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    monkeypatch.setenv("CI", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.txt"))
    report = tmp_path / "pilot.json"
    assert (
        early.main(
            [
                "--base",
                str(base),
                "--trusted-ci",
                "--repo",
                "a/b",
                "--output",
                str(report),
                "--repeats",
                "2",
            ]
        )
        == 0
    )
    result = json.loads(report.read_text())
    assert result["status"] == "observed" and not result["runtime_skip_safe"]
    assert result["first_outcomes"] == {
        "test_cases.py::test_x[1]": ["passed", "passed"],
        "test_cases.py::test_x[2]": ["failed", "failed"],
    }
    assert result["removed"] == ["test_cases.py::test_removed"]
    assert result["experiment_id"].startswith("early:")
    assert "Full regression" in (tmp_path / "summary.txt").read_text()
    assert not list(head.glob("*.db"))


def test_uncertain_collection_and_budgets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def run():
        return early.run_pilot(tmp_path, tmp_path, "a/b", repeats=2, seconds=1, maximum=1)

    with pytest.raises(ValueError):
        early.run_pilot(tmp_path, tmp_path, "a/b", repeats=9, seconds=2, maximum=20)
    with pytest.raises(TimeoutError):
        early._pytest(tmp_path, [], -1)
    monkeypatch.setattr(early, "_pytest", lambda *a, **kw: 2)
    assert run().reason == "collection_failed"
    monkeypatch.setattr(early, "_collect", lambda *a: {})
    assert run().reason == "empty_selection"
    monkeypatch.setattr(early, "_collect", lambda *a: {"test_A": [], "test_B": []})
    result = run()
    assert result.reason == "incomplete_execution" and result.selected == ("test_A",)

    def timeout(*a, **kw):
        raise TimeoutError

    monkeypatch.setattr(early, "_pytest", timeout)
    assert run().reason == "budget_exhausted"
    monkeypatch.delenv("CI", raising=False)
    with pytest.raises(SystemExit):
        early.main(
            ["--base", str(tmp_path), "--trusted-ci", "--repo", "a/b", "--output", "result.json"]
        )
