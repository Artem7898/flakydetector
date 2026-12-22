"""JUnit results have a separate identity and no implicit retry semantics."""

import json
from pathlib import Path

import pytest

from flakydetector.ci_integration.history import main
from flakydetector.ci_integration.junit import import_junit, parse_junit
from flakydetector.ci_integration.registry import ci_coverage
from flakydetector.runtime.store import EvidenceStore


def test_gitlab_report_is_idempotent_and_outside_pytest(tmp_path: Path, capsys):
    path = tmp_path / "junit.xml"
    db = EvidenceStore(tmp_path / "events.db")
    path.write_text("""<?xml version="1.0" encoding="utf-8"?>
    <testsuites><testsuite name="pytest" tests="4">
       <testcase classname="test_math" file="tests/test_math.py" name="test_add[1]" time="1.2"/>
       <testcase classname="test_math" name="test_add[1]"><failure>assertion</failure></testcase>
       <testcase classname="test_lang" name="test_α"><skipped /></testcase>
       <testcase classname="test_lang" name="test_β"><error /></testcase>
    </testsuite></testsuites>""")
    args = [
        "--db",
        str(db.path),
        "--repo",
        "a/b",
        "junit",
        str(path),
        "--provider",
        "gitlab",
        "--report-id",
        "pipeline:job",
    ]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert [c["outcome"] for c in result["cases"]] == ["passed", "failed", "skipped", "error"]
    assert [c["ordinal"] for c in result["cases"]] == [0, 1, 2, 3]
    assert result["cases"][0]["seconds"] == 1.2 and result["cases"][0]["name"] == "test_add[1]"
    assert result["cases"][1]["seconds"] is None and "attempt" not in result["cases"][1]
    assert main(args) == 0
    path.write_text('<testsuite><testcase name="replacement"/></testsuite>')
    assert main(args) == 2
    with db.connection() as con:
        assert con.execute("SELECT count(*) FROM ci_junit_reports").fetchone()[0] == 1
        assert not ci_coverage(con, workspace="local", repo="a/b").is_complete
    assert db.page(workspace="local", repo="a/b") == ([], None)
    path.write_text(" " * 8_000_001)
    with pytest.raises(ValueError, match="8 MB"):
        import_junit(
            db, path, workspace="local", repo="a/b", provider="gitlab", report_id="pipeline:job"
        )


def test_surefire_xml_namespaces_nested_suites_and_partial_reports():
    xml = b"""<testsuites xmlns="urn:example" tests="1"><testsuite name="payments"><testsuite name="eu" tests="1">
    <testcase classname="AccountTest" name="balance(String)[1]"><flakyFailure>old failure</flakyFailure></testcase>
    </testsuite></testsuite></testsuites>"""
    result = parse_junit(xml, "surefire", "build:1")
    assert not result.partial
    assert result.cases[0].suite == "payments/eu" and result.cases[0].outcome == "passed"
    assert parse_junit(xml.replace(b'tests="1"', b'tests="2"'), "surefire", "build:2").partial
    assert parse_junit(b"<testsuite/>", "node", "build:3").partial


@pytest.mark.parametrize(
    "xml",
    [
        b"<summary/>",
        b"<!DOCTYPE testsuite><testsuite/>",
        b"<testsuite>" * 34 + b"</testsuite>" * 34,
        b'<testsuite><testcase name="a" time="-1"/></testsuite>',
    ],
)
def test_unsupported_junit_input(xml):
    with pytest.raises(ValueError):
        parse_junit(xml, "test", "id")


def test_nested_junit_ordinals_follow_document_order():
    xml = b"""<testsuites tests="3">
        <testsuite name="a" tests="2">
          <testsuite name="b"><testcase name="dup"/></testsuite>
          <testcase name="dup"/>
        </testsuite>
        <testsuite name="c"><testcase name="dup"/></testsuite>
    </testsuites>"""
    result = parse_junit(xml, "java", "job-9")
    assert not result.partial
    assert [(c.ordinal, c.suite) for c in result.cases] == [(0, "a/b"), (1, "a"), (2, "c")]
