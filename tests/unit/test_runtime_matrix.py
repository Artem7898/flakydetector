import pytest
from scripts.runtime_matrix import PINS, ROOT, require_complete_report


def test_runtime_pins_match_package_versions_and_share_the_plugin_lock():
    assert set(PINS) == {"9.0.3", "9.1.0", "9.2.0"}
    for version, pin in PINS.items():
        requirement = pin.read_text()
        assert requirement.split()[0] == f"pytest=={version}"
        assert "--hash=sha256:" in requirement
    shared = (ROOT / "scripts/runtime_requirements.txt").read_text()
    assert "pytest==" not in shared
    for plugin in ("pytest-asyncio", "pytest-rerunfailures", "pytest-xdist"):
        assert shared.count(f"{plugin}==") == 1


@pytest.mark.parametrize("cases", ["", "<testcase/><testcase><skipped/></testcase>"])
def test_runtime_matrix_rejects_empty_or_incomplete_success(tmp_path, cases):
    report = tmp_path / "report.xml"
    report.write_text(f"<testsuites><testsuite>{cases}</testsuite></testsuites>")
    with pytest.raises(SystemExit, match="no skips"):
        require_complete_report(report)


def test_runtime_matrix_accepts_complete_success(tmp_path):
    report = tmp_path / "report.xml"
    report.write_text("<testsuites><testsuite><testcase/></testsuite></testsuites>")
    require_complete_report(report)
