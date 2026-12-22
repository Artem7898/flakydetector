"""One killable OS process per analysis; bounded admission, CPU/RAM/wall/output.

This is a resource/process boundary, NOT a hostile multi-tenant filesystem sandbox.
Run each trust domain in a separately restricted container/user and network namespace.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Any

from pydantic import JsonValue, TypeAdapter

from flakydetector.utils.config import Settings

_PACKAGE_ROOT = str(Path(__file__).resolve().parents[2])


class WorkerFailure(RuntimeError):
    pass


class WorkerTimeout(WorkerFailure):
    pass


class WorkerBusy(WorkerFailure):
    pass


async def _read_output(stream: asyncio.StreamReader, limit: int) -> bytes:
    output = bytearray()
    while chunk := await stream.read(min(65536, limit + 1 - len(output))):
        output.extend(chunk)
        if len(output) > limit:
            raise WorkerFailure("Analysis response limit exceeded")
    return bytes(output)


class ProcessSupervisor:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.active = 0
        self.pids: set[int] = set()
        self.closed = False

    async def execute(self, command: list[str], data: bytes) -> bytes:
        if self.closed or self.active >= 2:
            raise WorkerBusy("Analysis capacity exhausted")
        if sys.platform != "linux":
            raise WorkerFailure(
                "Resource-isolated API workers require Linux; use the CLI for trusted local inputs",
            )
        self.active += 1
        process: asyncio.subprocess.Process | None = None
        try:
            with tempfile.TemporaryDirectory(prefix="fd-worker-") as temp:
                # No service token, inherited PYTHONPATH, provider keys or arbitrary environment.
                env = {
                    "PATH": os.defpath,
                    "HOME": temp,
                    "TMPDIR": temp,
                    "LANG": "C.UTF-8",
                    "OPENBLAS_NUM_THREADS": "1",
                    "OMP_NUM_THREADS": "1",
                }
                # Own the read transport so it can close even when a worker
                # stops mid-stream or retains descendants with open descriptors.
                read_fd, write_fd = os.pipe()
                with (
                    os.fdopen(read_fd, "rb", buffering=0) as reader,
                    os.fdopen(write_fd, "wb", buffering=0) as writer,
                ):
                    stdout = asyncio.StreamReader()
                    transport, _ = await asyncio.get_running_loop().connect_read_pipe(
                        lambda: asyncio.StreamReaderProtocol(stdout), reader
                    )
                    try:
                        process = await asyncio.create_subprocess_exec(
                            *command,
                            cwd=temp,
                            env=env,
                            stdin=asyncio.subprocess.PIPE,
                            stdout=writer,
                            stderr=asyncio.subprocess.DEVNULL,
                            start_new_session=True,
                        )
                        writer.close()
                        self.pids.add(process.pid)
                        send_input = asyncio.create_task(process.communicate(data))
                        read_output = asyncio.create_task(
                            _read_output(stdout, self.settings.worker_output_bytes)
                        )
                        try:
                            _, output = await asyncio.wait_for(
                                asyncio.gather(send_input, read_output),
                                timeout=self.settings.timeout_seconds,
                            )
                        except TimeoutError as exc:
                            raise WorkerTimeout(
                                "Analysis exceeded its deadline; worker terminated"
                            ) from exc
                        finally:
                            send_input.cancel()
                            read_output.cancel()
                            await asyncio.gather(send_input, read_output, return_exceptions=True)
                        if process.returncode != 0:
                            raise WorkerFailure("Analysis worker exited without a valid result")
                        return output
                    finally:
                        transport.close()
        finally:
            try:
                if process is not None:
                    # Always kill the entire session, including descendants of a dead leader.
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
                    if process.stdin is not None:
                        process.stdin.close()
                    await process.wait()
            finally:
                if process is not None:
                    self.pids.discard(process.pid)
                self.active -= 1

    async def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        bootstrap = "import sys;sys.path.insert(0,sys.argv[1]);from flakydetector.workers.child import main;main()"
        limits = {
            "cpu": self.settings.worker_cpu_seconds,
            "memory": self.settings.worker_memory_mb * 1024 * 1024,
            "output": self.settings.worker_output_bytes,
        }
        payload = {
            **payload,
            "limits": limits,
            "include_source_snapshots": self.settings.source_mode == "redacted",
            "model_path": str(self.settings.model_path) if self.settings.model_path else None,
            "max_file_bytes": self.settings.max_file_bytes,
            "max_ast_nodes": self.settings.max_ast_nodes,
            "max_archive_bytes": self.settings.max_archive_bytes,
            "max_files": self.settings.max_files,
            "max_unpacked_bytes": self.settings.max_unpacked_bytes,
            "max_entries": self.settings.max_entries,
            "max_compression_ratio": self.settings.max_compression_ratio,
            "max_path_depth": self.settings.max_path_depth,
            "max_path_length": self.settings.max_path_length,
        }
        data = json.dumps(payload, separators=(",", ":")).encode()
        if (
            len(data)
            > self.settings.max_unpacked_bytes * 2 + self.settings.max_archive_bytes * 2 + 1000000
        ):
            raise WorkerFailure("Worker input budget exceeded")
        raw = await self.execute([sys.executable, "-I", "-c", bootstrap, _PACKAGE_ROOT], data)
        try:
            result = TypeAdapter(dict[str, JsonValue]).validate_json(raw, strict=True)
            if result.get("_worker_error"):
                raise WorkerFailure("Worker rejected input")
            return result
        except (ValueError, UnicodeError) as exc:
            raise WorkerFailure("Invalid worker result") from exc

    async def close(self) -> None:
        self.closed = True
        for pid in tuple(self.pids):
            with suppress(ProcessLookupError):
                os.killpg(pid, signal.SIGKILL)
