"""Open file-backed ledgers with owner-only permissions for new databases."""

from __future__ import annotations

import os
import sqlite3
from contextlib import suppress
from pathlib import Path


def connect_private_database(path: Path) -> sqlite3.Connection:
    resolved = path.resolve()
    with suppress(FileExistsError):
        fd = os.open(resolved, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
    # Only the exclusive open above may create a file. Preserve existing modes.
    return sqlite3.connect(f"{resolved.as_uri()}?mode=rw", uri=True, timeout=10)
