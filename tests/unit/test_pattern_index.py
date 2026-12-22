from flakydetector.application import AnalyzeService


def test_index_preserves_class_and_fixture_ownership_and_order():
    files = {
        "z/test_f.py": """import pytest, time
@pytest.fixture
def inner(one):
    time.sleep(1)

class TestA:
    def test_x(self, inner):
        def nested():
            time.time()
class TestB:
    def test_x(self):
        pass
def helper():
    time.sleep(2)
""",
        "conftest.py": "import pytest, time\n@pytest.fixture\ndef one(): time.sleep(3)",
        "test_other.py": "import time\ndef test_x(): time.time()",
    }
    service = AnalyzeService()
    report = service.analyze(files)
    results = {r.test_name: r for r in report.results}
    assert [p.location.function_name for p in results["TestA::test_x"].patterns] == [
        "test_x.nested",
        "one",
        "inner",
    ]
    assert not results["TestB::test_x"].patterns
    assert [p.location.function_name for p in results["<unattributed helpers>"].patterns] == [
        "helper"
    ]
    assert len(report.findings) == 5
    assert report.findings == service.analyze(dict(reversed(files.items()))).findings
