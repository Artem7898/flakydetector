"""Explicit pytest plugin for collection in disposable experiment jobs only."""

import json
import os
from pathlib import Path

import pytest


def pytest_collection_finish(session: pytest.Session) -> None:
    Path(os.environ["FD_COLLECTION_FILE"]).write_text(
        json.dumps(
            [
                (
                    item.nodeid,
                    sorted(item.fixturenames) if isinstance(item, pytest.Function) else [],
                )
                for item in session.items
            ]
        ),
        encoding="utf-8",
    )
