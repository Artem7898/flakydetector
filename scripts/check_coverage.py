"""Enforce statement plus branch coverage from pytest-cov's JSON report."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def check(path: Path) -> bool:
    report = json.loads(path.read_text())
    if not report["meta"]["branch_coverage"]:
        raise ValueError("Branch coverage is required")
    targets = [("package", report["totals"], 84.42)]
    for name in ("ast_analyzer.py", "semantics.py"):
        (summary,) = (
            file["summary"]
            for key, file in report["files"].items()
            if key.endswith(f"flakydetector/analyzer/{name}")
        )
        targets.append((name, summary, 85.0))
    passed = True
    for label, summary, minimum in targets:
        total = summary["num_statements"] + summary["num_branches"]
        covered = summary["covered_lines"] + summary["covered_branches"]
        percent = round(covered * 100 / total, 2)
        print(f"{label} {covered}/{total} ({percent:.2f}%, required {minimum:.2f}%)")
        passed &= percent >= minimum
    return passed


if __name__ == "__main__":
    raise SystemExit(0 if check(Path(sys.argv[1])) else 1)
