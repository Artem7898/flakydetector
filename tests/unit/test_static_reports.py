from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from flakydetector.cli import main


@pytest.mark.parametrize("fmt", ["markdown", "html", "junit"])
def test_static_report_escapes_paths_and_omits_source(tmp_path, fmt):
    archive = tmp_path / "tests.ZIP"
    with ZipFile(archive, "w") as f:
        f.writestr("test_<label>&.py", "import time\ndef test_x(): time.sleep(1) # private_marker")
    output = tmp_path / "report"
    args = [str(archive), "--format", fmt, "--output", str(output)]
    assert main([*args, "--fail-on", "medium"]) == 1
    contents = output.read_text()
    assert "FD-TIME-001" in contents and "private_marker" not in contents
    assert "&lt;label&gt;&amp;" in contents
    if fmt == "junit":
        assert ET.fromstring(contents).get("failures") == "1"
        assert main(args) == 0
        assert ET.parse(output).getroot().get("failures") == "0"
    assert main([*args, "--include-source", "--confirm-source"]) == 2


@pytest.mark.parametrize(
    ("code", "rc", "errors"), [("def test_x(): pass", 0, "0"), ("def bad(:", 2, "1")]
)
def test_junit_completeness(tmp_path, code, rc, errors):
    target = tmp_path / "test_x.py"
    target.write_text(code)
    output = tmp_path / "result.xml"
    assert main([str(target), "--format", "junit", "--output", str(output)]) == rc
    suite = ET.parse(output).getroot()
    assert suite.get("errors") == errors and suite.get("tests") == "1"
