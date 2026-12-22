"""Directory discovery contracts shared by the AST adapter and CLI input."""

import subprocess
import sys
from pathlib import Path

import pytest

from flakydetector.analyzer.ast_analyzer import ASTAnalyzer
from flakydetector.input import directory_bundle
from flakydetector.utils.config import Settings


def test_default_selection_and_explicit_glob(tmp_path):
    accepted = {"test_x.py", "nested/y_test.py", "nested/conftest.py"}
    for name in [*accepted, "x.py", "nested/example.txt", "dist/test_ignore.py"]:
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("def test_x(): pass")
    (tmp_path / "test_link.py").symlink_to("test_x.py")
    analyzer = ASTAnalyzer()

    def names(**kwargs):
        return {
            Path(p).relative_to(tmp_path).as_posix()
            for p in analyzer.analyze_directory(tmp_path, **kwargs)
        }

    assert names() == set(directory_bundle(tmp_path, Settings()).sources) == accepted
    assert names(pattern="**/test_*.py") == {"test_x.py"}
    assert names(pattern="**/*.py") == accepted | {"x.py"}
    assert names(exclude=set()) == accepted | {"dist/test_ignore.py"}
    with pytest.raises(ValueError, match="Not a directory"):
        analyzer.analyze_directory(tmp_path / "x.py")


def test_file_and_tree_limits_report_diagnostics(tmp_path):
    analyzer = ASTAnalyzer(max_file_size=30, max_nodes=4)
    path = tmp_path / "test_large.py"
    for content in [b"\xff", b"x" * 31]:
        path.write_bytes(content)
        assert analyzer.analyze_file(path).diagnostics[0].code == "read_error"
    assert analyzer.analyze_source("x=23", "x.py").diagnostics[0].code == "ast_too_large"
    assert analyzer.analyze_source("x" * 31, "x.py").diagnostics[0].code == "file_too_large"


def test_cold_recorder_import_does_not_load_ast_visitor():
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "import sys, flakydetector.pytest_flaky_trail.plugin; "
            "print('flakydetector.analyzer.ast_analyzer' in sys.modules)",
        ],
        text=True,
        capture_output=True,
        check=True,
        timeout=30,
    )
    assert result.stdout.strip() == "False"
