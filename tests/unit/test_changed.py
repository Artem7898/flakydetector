import json
import subprocess

import pytest

from flakydetector.changed import changed_tests
from flakydetector.cli import main


def git(path, *args):
    subprocess.run(
        [
            "git",
            "-C",
            path,
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.org",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "sub").mkdir()
    for name in ["test_other.py", "sub/test_путь 1.py"]:
        (tmp_path / name).write_text("def test_a(): pass\n")
    for name in ["conftest.py", "sub/conftest.py"]:
        (tmp_path / name).write_text("# fixture\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    return tmp_path


def test_changed_worktree_and_branch(repo, capsys):
    target = repo / "sub/test_путь 1.py"
    target.write_text("def test_a(): assert True\n")
    sources = {f.relative_to(repo).as_posix(): f.read_text() for f in repo.rglob("*.py")}
    selected = changed_tests(repo, "HEAD", sources)
    assert selected and selected.keys() == {"conftest.py", "sub/conftest.py", "sub/test_путь 1.py"}
    git(repo, "commit", "-qam", "topic")
    args = [str(repo), "--changed-only", "--base-ref", "HEAD~1", "--format", "json"]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["test_candidates"] == 1
    (repo / "test_new.py").write_text("def test_b(): pass\n")
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["test_candidates"] == 2


@pytest.mark.parametrize("shared", ["conftest.py", "pyproject.toml", None])
def test_full_fallback(repo, shared, capsys):
    if shared:
        (repo / shared).write_text("# new\n")
    assert main([str(repo), "--changed-only"]) == 0
    result = capsys.readouterr()
    assert "full scope" in result.err and "candidates: 2" in result.out


def test_invalid_partial_scope(repo):
    args = [str(repo), "--changed-only"]
    assert main([*args, "--base-ref", "missing"]) == 2
    assert main([str(repo), "--base-ref", "HEAD"]) == 2
    assert (
        main(
            [
                *args,
                "--write-baseline",
                str(repo / "baseline"),
                "--revision",
                "a",
                "--accepted-by",
                "x",
            ]
        )
        == 2
    )
    assert main([str(repo / "sub"), "--changed-only"]) == 2
    assert main([str(repo / "test_other.py"), "--changed-only"]) == 2


@pytest.mark.parametrize("isolated", [False, True])
def test_changed_scope_propagates_to_reports_and_cannot_pass_a_full_gate(repo, capsys, isolated):
    from flakydetector.models.domain import AnalysisResponse
    from flakydetector.reporting.baseline import compare, create_baseline
    from flakydetector.runtime.cli import main as evidence

    base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    (repo / "sub/test_путь 1.py").write_text("def test_a(): assert True\n")
    args = [str(repo), "--changed-only", *(["--isolated"] if isolated else [])]
    assert main([*args, "--format", "json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "ok" and report["files_selected"] == report["files_parsed"] == 1
    assert report["scan_scope"] == {
        "requested_mode": "changed_only",
        "effective_mode": "changed_only",
        "base_commit": base,
        "merge_base": base,
        "files_available": 2,
    }
    assert main([*args, "--format", "sarif"]) == 0
    run = json.loads(capsys.readouterr().out)["runs"][0]
    assert run["invocations"][0]["executionSuccessful"]
    assert not run["properties"]["scopeComplete"]
    assert run["properties"]["scanScope"] == report["scan_scope"]
    partial = AnalysisResponse.model_validate(report)
    acceptance = {"revision": base, "scope": ".", "accepted_by": "reviewer"}
    with pytest.raises(ValueError, match="scope"):
        create_baseline(partial, **acceptance)

    assert main([str(repo), "--format", "json"]) == 0
    full = json.loads(capsys.readouterr().out)
    assert full["scan_scope"]["effective_mode"] == "full"
    baseline = create_baseline(AnalysisResponse.model_validate(full), **acceptance)
    with pytest.raises(ValueError, match="scope"):
        compare(partial, baseline, expected_revision=base, scope=".")

    policy = repo / "policy.json"
    policy.write_text('{"minimum_analysis_coverage": 1.0}')
    target = repo / "report.json"
    command = [
        "--db",
        str(repo / "events.db"),
        "--repo",
        "demo/tests",
        "report",
        "--policy",
        str(policy),
        "--analysis",
        str(target),
    ]
    target.write_text(json.dumps(report))
    assert evidence(command) == 2
    gate = json.loads(capsys.readouterr().out)["quality_gate"]
    assert "analysis_scope" in gate["unavailable"]
    assert gate["analysis_coverage"] == 0.5
    target.write_text(json.dumps(full))
    assert evidence(command) == 0
    assert json.loads(capsys.readouterr().out)["quality_gate"]["analysis_coverage"] == 1
    for invalid in [
        {k: v for k, v in report.items() if k != "scan_scope"},
        {**report, "scan_scope": full["scan_scope"]},
        {**report, "files_parsed": 2},
    ]:
        target.write_text(json.dumps(invalid))
        assert evidence(command) == 2
        capsys.readouterr()


@pytest.mark.parametrize("fmt", ["text", "markdown", "html", "junit"])
def test_changed_scope_is_visible_to_reviewers(repo, capsys, fmt):
    (repo / "test_other.py").write_text("def test_changed(): pass\n")
    assert main([str(repo), "--changed-only", "--format", fmt]) == 0
    assert "changed_only" in capsys.readouterr().out


def test_full_fallback_records_both_modes_and_resolved_base(repo, capsys):
    (repo / "conftest.py").write_text("# shared\n")
    assert main([str(repo), "--changed-only", "--format", "sarif"]) == 0
    props = json.loads(capsys.readouterr().out)["runs"][0]["properties"]
    scope = props["scanScope"]
    assert props["scopeComplete"] and scope["files_available"] == 2
    assert scope["requested_mode"] == "changed_only" and scope["effective_mode"] == "full"
    assert scope["base_commit"] == scope["merge_base"] and scope["base_commit"]


def test_scope_keeps_ref_commit_separate_from_the_merge_base(repo, capsys):
    git(repo, "branch", "comparison")
    git(repo, "checkout", "-q", "comparison")
    (repo / "test_other.py").write_text("def test_on_base(): pass\n")
    git(repo, "commit", "-qam", "base advance")
    git(repo, "checkout", "-q", "-")
    (repo / "sub/test_путь 1.py").write_text("def test_changed(): pass\n")
    git(repo, "commit", "-qam", "topic advance")
    summary = repo / "summary.md"
    assert (
        main(
            [
                str(repo),
                "--changed-only",
                "--base-ref",
                "comparison",
                "--summary",
                str(summary),
                "--format",
                "json",
            ]
        )
        == 0
    )
    scope = json.loads(capsys.readouterr().out)["scan_scope"]
    assert scope["base_commit"] != scope["merge_base"]
    assert (
        scope["merge_base"]
        == subprocess.check_output(["git", "rev-parse", "HEAD~1"], cwd=repo, text=True).strip()
    )
    assert "Selected 1 of 2 target files" in summary.read_text()
