"""Open file-backed ledgers with owner-only permissions for new databases."""

from __future__ import annotations

import os
import sqlite3
import time
from contextlib import suppress
from pathlib import Path


def connect_private_database(path: Path) -> sqlite3.Connection:
    resolved = path.resolve()
    with suppress(FileExistsError):
        fd = os.open(resolved, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
    # Only the exclusive open above may create a file. Preserve existing modes.
    return sqlite3.connect(f"{resolved.as_uri()}?mode=rw", uri=True, timeout=10)


def enable_wal(db: sqlite3.Connection) -> None:
    """Serialize the initial journal transition even when SQLite skips its busy handler."""
    deadline = time.monotonic() + 10
    for attempt in range(8):
        try:
            mode = db.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        except sqlite3.OperationalError as exc:
            if (getattr(exc, "sqlite_errorcode", 0) & 0xFF) != sqlite3.SQLITE_BUSY:
                raise
            if attempt == 7 or time.monotonic() >= deadline:
                raise
            time.sleep(0.01 * 2**attempt)
        else:
            if mode != "wal":
                raise sqlite3.OperationalError("Ledger requires WAL journal mode")
            return
