"""Per-application dependencies shared by the API factory and request handlers."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from typing import Any, cast

from fastapi import HTTPException, Request

from flakydetector.security.auth import Credential, Principal
from flakydetector.utils.config import Settings
from flakydetector.workers.supervisor import (
    ProcessSupervisor,
    WorkerBusy,
    WorkerFailure,
    WorkerTimeout,
)


@dataclass(slots=True)
class ApplicationContext:
    settings: Settings
    supervisor: ProcessSupervisor
    credentials: tuple[Credential, ...]
    source_signing_key: bytes = field(default_factory=lambda: secrets.token_bytes(32), repr=False)

    async def analyze(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return await self.supervisor.run({"operation": "analyze", **payload})
        except WorkerBusy as exc:
            raise HTTPException(503, str(exc)) from None
        except WorkerTimeout as exc:
            raise HTTPException(504, str(exc)) from None
        except WorkerFailure:
            raise HTTPException(422, "Analysis worker could not complete this input") from None


def context(request: Request) -> ApplicationContext:
    return cast(ApplicationContext, request.app.state.context)


def require(request: Request, scope: str, workspace: str = "local") -> Principal:
    principal = cast(Principal | None, getattr(request.state, "principal", None))
    if principal is None or not principal.permits(scope, workspace):
        raise HTTPException(403, "Required capability or workspace grant is missing")
    return principal
