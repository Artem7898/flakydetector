"""Source-free static reports. JUnit cases represent policy checks, not pytest executions."""

from __future__ import annotations

import re
from html import escape
from xml.etree import ElementTree as ET

from flakydetector.models.domain import AnalysisResponse, StaticFinding
from flakydetector.reporting.baseline import violates_policy

NOTICE = "Static risk checks only. No tests executed. No known risk does not establish stability."


def location(finding: StaticFinding) -> str:
    return f"{finding.location.file_path}:{finding.location.line_start}"


def scope_summary(response: AnalysisResponse) -> str:
    scope = response.scan_scope
    if scope is None:
        return "Original scan scope unknown."
    return (
        f"Scan mode {scope.effective_mode} (requested {scope.requested_mode}). "
        f"Selected {response.files_selected} of {scope.files_available} target files. "
        f"Parsed {response.files_parsed}."
    )


def render_report(response: AnalysisResponse, fmt: str, *, fail_on: str, new_only: bool) -> str:
    if fmt == "junit":
        return junit(response, fail_on=fail_on, new_only=new_only)
    summary = f"Analysis: {response.status}. Static candidates: {response.test_candidates}. Findings: {len(response.findings)}."
    summary += " " + scope_summary(response)
    headings = ("Rule", "Severity", "State", "Location", "Finding")
    rows = [
        (f.rule_id, f.severity.value, f.baseline_state, location(f), f.title)
        for f in response.findings
    ]
    if fmt == "markdown":

        def row(cells: tuple[str, ...]) -> str:
            return (
                "| "
                + " | ".join(
                    escape(v).replace("|", "&#124;").replace("`", "&#96;").replace("[", "&#91;")
                    for v in cells
                )
                + " |"
            )

        return "\n".join(
            [
                "# FlakyDetector",
                "",
                summary,
                "",
                NOTICE,
                "",
                row(headings),
                row(("---",) * len(headings)),
                *(row(r) for r in rows),
            ]
        )
    if fmt != "html":
        raise ValueError("Unknown report format")
    header = "".join(f'<th scope="col">{name}</th>' for name in headings)
    body = "".join("<tr>" + "".join(f"<td>{escape(v)}</td>" for v in r) + "</tr>" for r in rows)
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>FlakyDetector · Static risk checks</title>"
        "<style>body{font:1rem/1.5 system-ui;margin:4vw;color:#112d42}table{border-collapse:collapse;width:100%}"
        "th,td{padding:.6rem;border-bottom:1px solid #b7c7d3;text-align:left;overflow-wrap:anywhere}"
        "th{background:#113950;color:white}div{overflow:auto}</style>"
        f"<h1>FlakyDetector</h1><p>{summary}</p><p>{NOTICE}</p>"
        f"<div><table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div></html>"
    )


def junit(response: AnalysisResponse, *, fail_on: str, new_only: bool) -> str:
    suite = ET.Element("testsuite", name="FlakyDetector static policy")
    properties = ET.SubElement(suite, "properties")
    ET.SubElement(properties, "property", name="scan_scope", value=scope_summary(response))
    errors = int(response.status != "ok")
    failures = 0
    if errors or not response.findings:
        case = ET.SubElement(
            suite, "testcase", name="Static analysis completeness", classname="FlakyDetector"
        )
        if errors:
            ET.SubElement(
                case, "error", message="Incomplete static analysis"
            ).text = response.status
    for f in response.findings:
        label = re.sub(r"[^\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "?", location(f))
        case = ET.SubElement(
            suite, "testcase", classname=f.rule_id, name=f"{label} [{f.finding_id[:12]}]"
        )
        if not errors and violates_policy(f, fail_on=fail_on, new_only=new_only):
            failures += 1
            ET.SubElement(case, "failure", message=f.title, type="StaticRisk").text = NOTICE
        ET.SubElement(case, "system-out").text = f"{f.severity.value} {f.baseline_state}: {f.title}"
    suite.attrib.update(
        tests=str(len(suite.findall("testcase"))), errors=str(errors), failures=str(failures)
    )
    return ET.tostring(suite, encoding="unicode")
