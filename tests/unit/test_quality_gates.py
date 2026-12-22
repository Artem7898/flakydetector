import json
import runpy
from pathlib import Path

import pytest

from flakydetector.reporting.catalog import RULES

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def test_docs_gate_checks_fragments_and_rule_anchors(tmp_path):
    check = runpy.run_path(str(SCRIPTS / "check_docs_links.py"))["broken_links"]
    (tmp_path / "index.html").write_text(
        '<a href="RULES.html#nonexistent">bad</a><a href="else.html">missing</a>'
    )
    rules = tmp_path / "RULES.html"
    rules.write_text("")
    assert len(check(tmp_path)) == 2 + len(RULES)
    rules.write_text("".join(f'<h3 id="{r.id.lower()}"></h3>' for r in RULES.values()))
    assert check(tmp_path) == ["index.html -> RULES.html#nonexistent", "index.html -> else.html"]
    (tmp_path / "index.html").write_text('<a href="RULES.html#fd-time-003">deadline</a>')
    assert check(tmp_path) == []


@pytest.mark.parametrize(
    ("overall", "one", "expected"), [(8442, 8500, True), (8441, 9000, False), (9000, 8499, False)]
)
def test_branch_coverage_gate(tmp_path, overall, one, expected):
    check = runpy.run_path(str(SCRIPTS / "check_coverage.py"))["check"]

    def summary(covered):
        return {
            "num_statements": 9000,
            "num_branches": 1000,
            "covered_lines": covered - 500,
            "covered_branches": 500,
        }

    report = {
        "meta": {"branch_coverage": True},
        "totals": summary(overall),
        "files": {
            f"src/flakydetector/analyzer/{name}.py": {"summary": summary(value)}
            for name, value in [("ast_analyzer", one), ("semantics", 9500)]
        },
    }
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps(report))
    assert check(path) is expected
    report["meta"]["branch_coverage"] = False
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="Branch"):
        check(path)


def test_language_switch_must_return_to_its_original_page(tmp_path):
    check = runpy.run_path(str(SCRIPTS / "check_docs_links.py"))["translation_errors"]
    assert check(tmp_path) == ["Missing the Russian documentation build"]
    (tmp_path / "ru").mkdir()
    en = tmp_path / "index.html"
    ru = tmp_path / "ru" / "index.html"
    en.write_text('<html lang="en"><a href="ru/index.html" hreflang="ru">Русский</a></html>')
    ru.write_text('<html lang="ru"><a href="../index.html" hreflang="en">English</a></html>')
    assert check(tmp_path) == []
    en.write_text('<html lang="en"><a href="ru/guide.html" hreflang="ru">Русский</a></html>')
    assert check(tmp_path) == ["Broken language switch for ru/index.html"]
    ru.write_text('<html lang="ru"><a href="index.html" hreflang="en">English</a></html>')
    assert check(tmp_path) == ["ru/index.html needs an English counterpart"]
