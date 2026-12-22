"""Versioned pytest exports for one workflow job and one pytest session."""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import Field

from flakydetector.ci_integration.registry import Job, Registry
from flakydetector.models.domain import ValueModel
from flakydetector.reporting.findings import digest
from flakydetector.runtime.models import ExecutionEvent
from flakydetector.runtime.monitors import InvocationKey, attempts_from_events, invocation_key
from flakydetector.runtime.store import MAX_EVENT_BYTES, EvidenceStore

MAX_ARCHIVE = 64 * 1024 * 1024
MAX_EVENTS = 50_000


class Export(ValueModel):
    schema_version: Literal["1"] = "1"
    repo: str
    workspace: str
    revision: str
    workflow_run_id: int = Field(gt=0)
    run_attempt: int = Field(gt=0)
    matrix: str
    shard: str
    pytest_run_id: str = Field(min_length=1, max_length=128)
    pytest_exit: int


class Manifest(Export):
    events: int = Field(ge=0, le=MAX_EVENTS)
    sha256: str = Field(pattern="^[a-f0-9]{64}$")


def pack(store: EvidenceStore, export: Export, output: Path) -> Manifest:
    """Write an artifact without source or traceback text. Write the manifest last."""
    output.mkdir(parents=True, exist_ok=True)
    hasher = hashlib.sha256()
    count = 0
    cursor: int | None = 0
    with (output / "events.jsonl").open("wb") as stream:
        while cursor is not None:
            page, cursor = store.page(
                workspace=export.workspace,
                repo=export.repo,
                cursor=cursor,
                run_id=export.pytest_run_id,
            )
            for event in page:
                row = (
                    event.model_copy(update={"traceback": None}).model_dump_json().encode() + b"\n"
                )
                stream.write(row)
                count += 1
                if stream.tell() > MAX_ARCHIVE or count > MAX_EVENTS:
                    raise ValueError("Job exceeds the artifact budget. Split this job into shards.")
                hasher.update(row)
    manifest = Manifest(**export.model_dump(), events=count, sha256=hasher.hexdigest())
    (output / "manifest.json").write_text(manifest.model_dump_json(), encoding="utf-8")
    return manifest


def _validate(event: ExecutionEvent, job: Job, manifest: Manifest) -> ExecutionEvent:
    if (
        event.repo != job.repo
        or event.workspace != job.workspace
        or event.provenance.revision != job.revision
        or event.run_id != manifest.pytest_run_id
        or event.collector != "pytest"
        or event.corroboration_id
        or event.provenance.experiment_id
        or event.provenance.treatment_axis != "none"
        or event.provenance.treatment_value
    ):
        raise ValueError("Unexpected event source or diagnostic experiment")
    # Scope external IDs to the job, keeping the original pytest invocation and attempt.
    return event.model_copy(
        update={
            "event_id": digest([job.run_id, event.event_id]),
            "run_id": job.run_id,
            "traceback": None,
        }
    )


def receive(registry: Registry, job: Job, artifact_id: int, archive: bytes) -> None:
    with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
        if sorted(zipped.namelist()) != ["events.jsonl", "manifest.json"]:
            raise ValueError("Expected exactly one manifest and one event stream")
        if (
            zipped.getinfo("manifest.json").file_size > 16_384
            or zipped.getinfo("events.jsonl").file_size > MAX_ARCHIVE
        ):
            raise ValueError("Oversized artifact")
        manifest = Manifest.model_validate_json(zipped.read("manifest.json"))
        raw = zipped.read("events.jsonl")
    if any(
        getattr(job, name) != getattr(manifest, name)
        for name in (
            "workspace",
            "repo",
            "revision",
            "workflow_run_id",
            "run_attempt",
            "matrix",
            "shard",
        )
    ):
        raise ValueError("Artifact does not belong to the expected job")
    if hashlib.sha256(raw).hexdigest() != manifest.sha256:
        raise ValueError("Event digest mismatch")
    events: list[ExecutionEvent] = []
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "events.jsonl"
        with path.open("w", encoding="utf-8") as stream:
            for line in io.BytesIO(raw):
                if len(events) >= manifest.events or len(line) > MAX_EVENT_BYTES + 2:
                    raise ValueError("Unexpected event count or size")
                event = _validate(ExecutionEvent.model_validate_json(line), job, manifest)
                events.append(event)
                stream.write(event.model_dump_json() + "\n")
        if len({e.event_id for e in events}) != manifest.events:
            raise ValueError("Truncated or duplicated events")
        attempts = attempts_from_events(events)
        numbers: dict[InvocationKey, set[int]] = {}
        for attempt in attempts:
            numbers.setdefault(invocation_key(attempt), set()).add(attempt.attempt)
        complete = (
            manifest.pytest_exit in {0, 1}
            and bool(attempts)
            and all(a.complete for a in attempts)
            and all(max(group) == len(group) for group in numbers.values())
            and all(e.phase != "session" for e in events)
        )
        registry.reserve(
            job, digest(manifest.model_dump()), manifest.events, manifest.pytest_run_id
        )
        registry.store.import_jsonl(path, workspace=job.workspace, repo=job.repo)
        registry.seal(job, artifact_id, "complete" if complete else "partial")
