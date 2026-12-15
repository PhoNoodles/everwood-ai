"""Short, separately committed usage reservations across processes."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from uuid import UUID

import httpx
from fastapi import HTTPException

from app.repositories.database import Access, Pool, one


class Limited(HTTPException):
    def __init__(self, wait: int, provider: bool = False) -> None:
        self.wait = wait
        super().__init__(
            503 if provider else 429,
            "Provider temporarily limited" if provider else "Tenant limit reached",
            headers={"Retry-After": str(wait)},
        )


@dataclass(frozen=True)
class Scope:
    pool: Pool
    tenant: UUID
    digest: str | None = None
    retry: bool = False
    admin: bool = False


current: ContextVar[Scope | None] = ContextVar("usage_scope", default=None)


@dataclass
class Usage:
    outcome: str = "ok"
    cooldown: int = 0
    inputs: int | None = None
    outputs: int | None = None

    def response(self, r: httpx.Response) -> None:
        if r.status_code == 429:
            self.outcome = "throttled"
            after = r.headers.get("retry-after", "")
            self.cooldown = (
                max(1, min(int(after), 86400))
                if after.isdecimal() and len(after) < 7
                else 60
            )
        elif not r.is_success:
            self.outcome = "failed"
        try:
            data = r.json()
        except ValueError:
            if not self.cooldown:
                self.outcome = "failed"
            return
        if not isinstance(data, dict):
            if not self.cooldown:
                self.outcome = "failed"
            return

        def measured(value: object) -> int | None:
            return value if type(value) is int and 0 <= value < 2**63 else None

        counts = data.get("usage") or data.get("usageMetadata") or data
        if isinstance(counts, dict):
            self.inputs = measured(
                counts.get(
                    "prompt_tokens",
                    counts.get("promptTokenCount", counts.get("prompt_eval_count")),
                )
            )
            self.outputs = measured(
                counts.get(
                    "completion_tokens",
                    counts.get("candidatesTokenCount", counts.get("eval_count")),
                )
            )


@asynccontextmanager
async def track(
    operation: str,
    provider: str | None = None,
    model: str | None = None,
    retry: bool = False,
) -> AsyncIterator[Usage]:
    scope = current.get()
    usage = Usage()
    if scope is None:
        yield usage
        return
    async with scope.pool.connection() as db:
        if scope.digest:
            await db.execute("select set_config('rag.digest',%s,true)", (scope.digest,))
            if (await one(db, "select rag.scope(%s) as tenant", (scope.admin,)))[
                "tenant"
            ] != scope.tenant:
                raise HTTPException(403, "Access denied")
        result = await one(
            db,
            "select * from rag.reserve_usage(%s,%s,%s,%s,%s)",
            (scope.tenant, operation, provider, model, retry or scope.retry),
        )
    if result["wait_seconds"]:
        raise Limited(result["wait_seconds"], result["reason"] == "provider")
    try:
        async with asyncio.timeout(210 if provider is None else 165):
            yield usage
    except TimeoutError:
        usage.outcome = "failed"
        raise HTTPException(504, "Operation timed out") from None
    except BaseException:
        if usage.outcome == "ok":
            usage.outcome = "failed"
        raise
    finally:
        async with scope.pool.connection() as db:
            if scope.digest:
                await db.execute(
                    "select set_config('rag.digest',%s,true)", (scope.digest,)
                )
                if (await one(db, "select rag.scope() as tenant"))[
                    "tenant"
                ] != scope.tenant:
                    raise HTTPException(403, "Access denied")
            await db.execute(
                "select rag.end_usage(%s,%s,%s,%s,%s,%s)",
                (
                    scope.tenant,
                    result["ticket"],
                    usage.outcome,
                    usage.inputs,
                    usage.outputs,
                    usage.cooldown,
                ),
            )


@asynccontextmanager
async def account(scope: Scope, operation: str) -> AsyncIterator[None]:
    token = current.set(scope)
    try:
        async with track(operation):
            yield
    finally:
        current.reset(token)


@asynccontextmanager
async def api_account(
    access: Access, operation: str, *, admin: bool = False
) -> AsyncIterator[None]:
    async with access.transaction(admin=admin) as (_, tenant):
        scope = Scope(access.pool, tenant, access.digest, admin=admin)
    async with account(scope, operation):
        yield
        # The caller can lose admin rights while the model is running.
        # Check after inference settlement so a downgrade preserves token usage.
        if admin:
            async with access.transaction(admin=True) as (_, confirmed):
                if confirmed != tenant:
                    raise HTTPException(403, "Access denied")
