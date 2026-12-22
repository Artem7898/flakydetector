"""State transitions within a single test, without evaluating its source."""

from textwrap import indent

import pytest

from flakydetector.application import AnalyzeService


def findings(body):
    source = (
        "import os, random, locale, numpy as np\nfrom os import environ\ndef test_state():\n"
        + indent(body, "    ")
    )
    response = AnalyzeService().analyze({"test_state.py": source})
    assert response.status == "ok"
    return [f.rule_id for f in response.findings]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("random.seed(5); assert np.random.rand() > 0", True),
        ("np.random.seed(42); assert random.random() > 0", True),
        ("random.seed(a=5); assert random.random() > 0", False),
        ("np.random.seed(0); assert np.random.randint(10) > 0", False),
        ("random.seed(1); random.seed(); assert random.random() > 0", True),
        ("random.seed(None); assert random.random() > 0", True),
        ("if flag: random.seed(5)\nassert random.random() > 0", True),
        ("v=random.random(); v=0; assert v==0", False),
        ("v=random.random(); random.seed(1); assert v > 0", True),
        ("v=random.random(); w=v; v=0; assert w > 0", True),
    ],
)
def test_random_provenance_survives_only_applicable_writes(body, expected):
    assert ("FD-RANDOM-001" in findings(body)) is expected


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("old=os.environ['X']\ntry: os.environ['Y']='1'\nfinally: os.environ['X']=old", 1),
        ("old=environ['X']\ntry: os.environ['X']='1'\nfinally: environ['X']=old", 0),
        ("old=os.environ['X']\ntry: os.environ['X']='1'; old='2'\nfinally: os.environ['X']=old", 2),
        ("old=os.environ['X']\ntry: os.environ[key]='1'\nfinally: os.environ['X']=old", 1),
        (
            "old=os.environ['X']\ntry: os.environ['X']='1'\nfinally: os.environ['X']=old; os.environ['X']='2'",
            1,
        ),
        (
            "old=os.environ['X']\ntry: os.environ['X']='1'\nfinally:\n    if flag: os.environ['X']=old",
            2,
        ),
    ],
)
def test_restore_only_matches_same_known_environment_key(body, expected):
    assert findings(body).count("FD-ENV-002") == expected


def test_locale_query_is_not_a_mutation():
    assert findings("locale.setlocale(locale.LC_ALL)") == []
    assert findings("locale.setlocale(locale.LC_ALL, None)") == []
    assert findings("locale.setlocale(locale.LC_ALL, 'C')") == ["FD-ENV-003"]
    assert findings("locale.setlocale(locale.LC_ALL, locale='')") == ["FD-ENV-003"]
