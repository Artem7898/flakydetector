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
