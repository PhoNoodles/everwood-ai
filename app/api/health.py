"""Unversioned operational endpoints used by container and process supervisors."""

from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.api.errors import ErrorResponse

router = APIRouter(prefix="/health", tags=["health"])


class LivenessResponse(BaseModel):
    status: Literal["alive"] = "alive"


class ReadinessResponse(BaseModel):
    status: Literal["ready"] = "ready"


@router.get("/live", summary="Process is running")
async def live() -> LivenessResponse:
    return LivenessResponse()


@router.get(
    "/ready",
    summary="Application can accept requests",
    responses={503: {"model": ErrorResponse}},
)
async def ready(request: Request) -> ReadinessResponse:
    if not request.app.state.ready:
        raise HTTPException(status_code=503, detail="Application is not ready")
    pool = request.app.state.pool
    if pool:
        async with pool.connection() as db:
            await db.execute("select 1 from rag.jobs limit 0")
    return ReadinessResponse()
