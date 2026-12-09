from __future__ import annotations

import sys

import pytest

from flakydetector.utils.config import Settings
from flakydetector.workers.supervisor import ProcessSupervisor, WorkerFailure


@pytest.mark.asyncio
async def test_worker_output_uses_no_named_response_file():
    worker = ProcessSupervisor(Settings())
    command = [
        sys.executable,
        "-c",
        "from pathlib import Path; print(len(list(Path.cwd().iterdir())))",
    ]

    assert await worker.execute(command, b"") == b"0\n"


@pytest.mark.asyncio
async def test_worker_pipe_enforces_output_limit_and_releases_slot():
    limit = 131072
    worker = ProcessSupervisor(Settings(worker_output_bytes=limit))
    command = [sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"]

    with pytest.raises(WorkerFailure, match="response limit exceeded"):
        await worker.execute(command, b"x" * (limit + 1))
    assert worker.active == 0 and worker.pids == set()
    assert await worker.execute(command, b"x" * limit) == b"x" * limit


@pytest.mark.asyncio
async def test_worker_sends_source_snapshots_only_for_source_enabled_settings():
    payload = {"operation": "analyze", "sources": {"test_sample.py": "def test_sample(): pass"}}

    source_free = await ProcessSupervisor(Settings()).run(payload)
    source_enabled = await ProcessSupervisor(Settings(source_mode="redacted")).run(payload)

    assert source_free["source_snapshots"] == []
    assert source_free["source_digests"] == source_enabled["source_digests"]
    assert source_enabled["source_snapshots"][0]["content"] == payload["sources"]["test_sample.py"]
