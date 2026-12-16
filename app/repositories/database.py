import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Literal, LiteralString
from uuid import UUID

from fastapi import HTTPException
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import Settings

type Row = dict[str, Any]
type Connection = AsyncConnection[Row]
type Pool = AsyncConnectionPool[Connection]


@asynccontextmanager
async def database(
    s: Settings, role: Literal["everwood_api", "everwood_worker"] = "everwood_api"
) -> AsyncIterator[Pool | None]:
    if not s.database_url:
        yield None
        return
    pool: Pool = AsyncConnectionPool(
        s.database_url.get_secret_value(),
        open=False,
        min_size=1,
        max_size=8 if role == "everwood_api" else 2,
        timeout=4,
        kwargs={
            "row_factory": dict_row,
            "prepare_threshold": None,
            "options": "-c statement_timeout=10000 -c search_path=public,extensions",
        },
    )
    async with pool:
        async with pool.connection() as db:
            result = await (
                await db.execute(
                    """select current_user as name,session_user as login,
                rolsuper,rolbypassrls,'rag.jobs'::regclass as jobs,
                'rag.usage_events'::regclass as usage_events,
                'rag.retention_events'::regclass as retention_events,
                (select revision from public.knowledge_bases limit 0) as schema_check
                from pg_roles where rolname=current_user"""
                )
            ).fetchone()
            if (
                not result
                or result["name"] != role
                or result["login"] != role
                or result["rolsuper"]
                or result["rolbypassrls"]
            ):
                raise RuntimeError("Expected restricted database role")
        yield pool


async def one(db: Connection, sql: LiteralString, args: tuple[Any, ...] = ()) -> Row:
    row = await (await db.execute(sql, args)).fetchone()
    if not row:
        raise HTTPException(404, "Resource not found")
    return row


class Access:
    def __init__(self, pool: Pool, token: str) -> None:
        self.pool = pool
        self.digest = hashlib.sha256(token.encode()).hexdigest()
        self.bound = False

    @asynccontextmanager
    async def transaction(
        self, *, admin: bool = False
    ) -> AsyncIterator[tuple[Connection, UUID]]:
        async with self.pool.connection() as db:
            await db.execute("select set_config('rag.digest',%s,true)", (self.digest,))
            tenant = (await one(db, "select rag.scope(%s) as tenant", (admin,)))[
                "tenant"
            ]
            if not tenant:
                raise HTTPException(403, "Access denied")
            yield db, tenant
