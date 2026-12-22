"""Read completed runs on one configured branch. Only named recording jobs count."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date

import httpx
from pydantic import AliasChoices, BaseModel, Field

from flakydetector.ci_integration.artifacts import MAX_ARCHIVE, receive
from flakydetector.ci_integration.registry import Coverage, Job, Registry
from flakydetector.dataset.github_collector import validate_repo

JOB = re.compile(r"fd-history:([A-Za-z0-9_.-]+):([A-Za-z0-9_.-]+)")


class _Record(BaseModel):
    id: int = Field(ge=0)


class _Page[T: _Record](BaseModel):
    total_count: int = Field(ge=0)
    items: list[T] = Field(validation_alias=AliasChoices("workflow_runs", "jobs", "artifacts"))


class _Run(_Record):
    head_sha: str
    run_attempt: int = Field(ge=1)
    workflow_id: int
    conclusion: str | None
    event: str
    head_branch: str


class _Job(_Record):
    name: str
    conclusion: str | None


class _Artifact(_Record):
    name: str
    expired: bool


def _pages[T: _Record](
    client: httpx.Client, url: str, schema: type[_Page[T]], **filters: str
) -> Iterator[T]:
    seen: set[int] = set()
    total: int | None = None
    for page in range(1, 101):
        response = client.get(url, params={**filters, "per_page": "100", "page": str(page)})
        response.raise_for_status()
        batch = schema.model_validate_json(response.content)
        if total is not None and total != batch.total_count:
            raise ValueError("Workflow inventory changed during pagination")
        total = batch.total_count
        for item in batch.items:
            if not item.id or item.id in seen or len(seen) >= total:
                raise ValueError("Repeated or inconsistent GitHub listing")
            seen.add(item.id)
            yield item
        if len(seen) == total:
            return
        if not batch.items:
            break
    raise ValueError("GitHub page limit or incomplete listing. Narrow the source window.")


def _download(client: httpx.Client, url: str) -> bytes:
    # GitHub redirects the download to object storage. httpx strips credentials
    # when following cross-origin redirects. The client is scoped to this import.
    data = bytearray()
    with client.stream("GET", url, follow_redirects=True) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes():
            if len(data) + len(chunk) > MAX_ARCHIVE:
                raise ValueError("Artifact download exceeds budget")
            data.extend(chunk)
    return bytes(data)


def import_actions(
    registry: Registry,
    client: httpx.Client,
    *,
    workflow: str,
    branch: str,
    event: str = "push",
    limit: int = 50,
    created: str = "",
) -> Coverage:
    """Retry by replaying listings and skipping immutable artifact checkpoints."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.ya?ml", workflow) or not branch or limit < 1:
        raise ValueError("Expected a workflow filename, branch and positive job budget")
    if event not in {"push", "workflow_dispatch"}:
        raise ValueError("Select a trusted push or workflow_dispatch source")
    filters: dict[str, str] = {}
    if created:
        start, end = (date.fromisoformat(d) for d in created.split(".."))
        if start > end:
            raise ValueError("Use a chronological YYYY-MM-DD..YYYY-MM-DD window")
        filters["created"] = f"{start.isoformat()}..{end.isoformat()}"
    workspace, repo = registry.scope
    base = f"https://api.github.com/repos/{validate_repo(repo)}/actions"
    scope = f"{workflow}:{branch}:{event}:{created}"
    token = registry.begin(scope)
    # Capture the denominator before downloading. A later timeout or download
    # budget must leave the full job inventory visible to the operator.
    queue: list[tuple[Job, int]] = []
    capped = False
    for run in _pages(
        client,
        f"{base}/workflows/{workflow}/runs",
        _Page[_Run],
        status="completed",
        event=event,
        branch=branch,
        **filters,
    ):
        if run.event != event or run.head_branch != branch:
            raise ValueError("Unexpected workflow trigger or branch")
        if run.conclusion not in {"success", "failure", "cancelled", "timed_out"}:
            continue
        root = f"{base}/runs/{run.id}"
        artifacts: dict[str, int] = {}
        for artifact in _pages(client, f"{root}/artifacts", _Page[_Artifact]):
            if not artifact.expired and artifact.name.startswith("fd-evidence-"):
                if artifact.name in artifacts:
                    raise ValueError("Ambiguous artifact name")
                artifacts[artifact.name] = artifact.id
        for attempt in range(1, run.run_attempt + 1):
            jobs = [
                j
                for j in _pages(client, f"{root}/attempts/{attempt}/jobs", _Page[_Job])
                if JOB.fullmatch(j.name)
            ]
            # A run from before instrumentation still leaves an explicit gap.
            if not jobs:
                jobs = [_Job(id=0, name="unknown", conclusion=run.conclusion)]
            selected: set[str] = set()
            for item in jobs:
                match = JOB.fullmatch(item.name)
                matrix, shard = match.groups() if match else ("unknown", "unknown")
                job = Job(
                    workspace=workspace,
                    repo=repo,
                    workflow=str(run.workflow_id),
                    workflow_run_id=run.id,
                    revision=run.head_sha,
                    branch=branch,
                    event=event,
                    run_attempt=attempt,
                    job_id=item.id,
                    job_name=item.name,
                    matrix=matrix,
                    shard=shard,
                )
                checkpoint = registry.expect(job, item.conclusion == "cancelled")
                name = f"fd-evidence-{attempt}-{matrix}-{shard}"
                if name in selected:
                    raise ValueError("Multiple jobs mapped to one artifact")
                selected.add(name)
                artifact_id = artifacts.get(name)
                if (
                    not item.id
                    or item.conclusion not in {"success", "failure"}
                    or not artifact_id
                    or checkpoint == artifact_id
                ):
                    continue
                if len(queue) == limit:
                    capped = True
                else:
                    queue.append((job, artifact_id))
    for job, artifact_id in queue:
        payload = _download(client, f"{base}/artifacts/{artifact_id}/zip")
        receive(registry, job, artifact_id, payload)
    if not capped:
        registry.finish(scope, token)
    return registry.coverage()
