"""JUnit final outcomes never become pytest phases or first attempts."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal
from xml.etree import ElementTree as ET

from pydantic import Field

from flakydetector.models.domain import ValueModel
from flakydetector.runtime.store import EvidenceStore


class Case(ValueModel):
    ordinal: int
    suite: str
    classname: str
    name: str = Field(min_length=1)
    file: str | None
    seconds: float | None = Field(ge=0, allow_inf_nan=False)
    outcome: Literal["passed", "failed", "error", "skipped"]


class Results(ValueModel):
    schema_version: Literal["junit-final-v1"] = "junit-final-v1"
    provider: str = Field(min_length=1, max_length=100)
    report_id: str = Field(min_length=1, max_length=300)
    cases: tuple[Case, ...]
    partial: bool


def _tag(node: ET.Element) -> str:
    return node.tag.rsplit("}", 1)[-1]


def parse_junit(raw: bytes, provider: str, report_id: str) -> Results:
    text = raw.decode("utf-8-sig")
    if "<!DOCTYPE" in text:
        raise ValueError("Supply plain UTF-8 JUnit without a DTD")
    root = ET.fromstring(text)
    if _tag(root) not in {"testsuite", "testsuites"}:
        raise ValueError("Expected JUnit testsuite or testsuites")
    cases: list[Case] = []
    partial = False
    stack = [(root, "", 0)]
    while stack:
        suite, parent, depth = stack.pop()
        if depth > 32:
            raise ValueError("Excessive suite nesting")
        suite_name = "/".join(x for x in (parent, suite.get("name")) if x)
        for node in suite:
            if _tag(node) in {"testsuite", "testsuites"}:
                stack.append((node, suite_name, depth + 1))
            elif _tag(node) == "testcase":
                statuses = {_tag(child) for child in node}
                outcome = (
                    "error"
                    if "error" in statuses
                    else "failed"
                    if "failure" in statuses
                    else "skipped"
                    if "skipped" in statuses
                    else "passed"
                )
                seconds = node.get("time")
                cases.append(
                    Case(
                        ordinal=len(cases),
                        suite=suite_name,
                        classname=node.get("classname", ""),
                        name=node.get("name", ""),
                        file=node.get("file"),
                        seconds=float(seconds) if seconds else None,
                        outcome=outcome,
                    )
                )
        if "tests" in suite.attrib:
            partial |= int(suite.attrib["tests"]) != sum(
                _tag(n) == "testcase" for n in suite.iter()
            )
    return Results(
        provider=provider, report_id=report_id, cases=tuple(cases), partial=partial or not cases
    )


def import_junit(
    store: EvidenceStore, path: Path, *, workspace: str, repo: str, provider: str, report_id: str
) -> Results:
    with path.open("rb") as stream:
        raw = stream.read(8_000_001)
    if len(raw) > 8_000_000:
        raise ValueError("Split JUnit reports larger than 8 MB")
    report = parse_junit(raw, provider, report_id)
    key = (workspace, repo, provider, report_id)
    checksum = hashlib.sha256(raw).hexdigest()
    with store.connection() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS ci_junit_reports(
            workspace TEXT,repo TEXT,provider TEXT,report_id TEXT,checksum TEXT,payload TEXT,
            PRIMARY KEY(workspace,repo,provider,report_id))""")
        db.execute(
            "INSERT OR IGNORE INTO ci_junit_reports VALUES(?,?,?,?,?,?)",
            (*key, checksum, report.model_dump_json()),
        )
        existing = db.execute(
            "SELECT checksum FROM ci_junit_reports WHERE workspace=? AND repo=? AND provider=? AND report_id=?",
            key,
        ).fetchone()
        if existing[0] != checksum:
            raise ValueError("JUnit report ID reused for different content")
    return report
