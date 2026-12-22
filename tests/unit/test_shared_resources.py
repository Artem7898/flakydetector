"""Positive and negative controls for shared resource lifetime rules."""

from textwrap import indent

import pytest

from flakydetector.application import AnalyzeService


def findings(body, scope=None):
    src = "from pathlib import Path\nimport contextlib, asyncio, pytest, sqlite3, redis\n"
    if scope:
        src += (
            f"@pytest.fixture(scope='{scope}')\ndef resource():\n"
            + indent(body, "    ")
            + "\ndef test_x(resource): pass"
        )
    else:
        src += "async def test_x():\n" + indent(body, "    ")
    response = AnalyzeService().analyze({"test_x.py": src})
    assert response.status == "ok"
    return {f.rule_id for f in response.findings}


@pytest.mark.parametrize("scope", ["class", "module", "package", "session", "function"])
def test_shared_lifetime(scope):
    assert ("FD-FIXTURE-001" in findings("yield {}", scope)) == (scope != "function")
    assert (
        "FD-DB-001"
        in findings(
            "db=sqlite3.connect(':memory:'); db.execute('CREATE TABLE t(i)'); yield db", scope
        )
    ) == (scope != "function")


@pytest.mark.parametrize(
    ("stmt", "risk"),
    [
        ("db.execute('   SeLeCt 1')", False),
        ("db.execute('SELECTED')", True),
        ("db.execute(sql)", True),
        ("db.execute('DELETE FROM t')", True),
        ("try: db.execute('DELETE FROM t')\nfinally: db.rollback()", False),
        ("try: db.execute('DELETE FROM t')\nfinally: other.rollback()", True),
    ],
)
def test_sqlite_fixture_reads_and_rollbacks(stmt, risk):
    assert (
        "FD-DB-001" in findings("db=sqlite3.connect(':memory:')\n" + stmt + "\nyield db", "package")
    ) is risk


@pytest.mark.parametrize(
    ("expr", "risk"),
    [
        ("asyncio.create_task(work())", True),
        ("asyncio.ensure_future(work())", True),
        ("await asyncio.create_task(work())", False),
        ("await asyncio.gather(asyncio.create_task(work()))", False),
        ("while False: asyncio.create_task(work())", False),
    ],
)
def test_bare_tasks(expr, risk):
    assert ("FD-ASYNC-003" in findings(expr)) is risk


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("f=Path('a').open()", {"FD-FS-001"}),
        ("with Path('a').open(mode='w'): pass", {"FD-FS-002"}),
        ("with contextlib.closing(Path('a').open()): pass", set()),
        ("with open(file='a',mode='w+'): pass", {"FD-FS-002"}),
        ("with open('a',mode='r'): pass", set()),
        ("with open('a',mode=mode): pass", set()),
        ("with Path(dynamic).open('w'): pass", set()),
        ("r=redis.Redis(); r.set(name='k',value=3)", {"FD-CACHE-001"}),
        ("r=redis.Redis(); r.incr(name=key)", set()),
        ("r=redis.StrictRedis(); r.hset(name='k',key='test',value=3)", {"FD-CACHE-001"}),
    ],
)
def test_literal_file_and_cache_keys(code, expected):
    assert findings(code) == expected
